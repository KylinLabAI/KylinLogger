//! redaction-sink — delegates masking of the final envelope to KylinMask
//! `logger-v1` (ACR-5). No local deny-list and no raw fallback exist here: the
//! profile (incl. key_denylist) is read from the KylinMask binary package
//! (`KYLINMASK_DIR` — the vendored package pulled from KylinArtifacts, or a dev
//! override), and the engine is the published cdylib loaded at runtime over the
//! stable C ABI (`libloading` dlopen — policy: consume libraries, never
//! source). Fail-closed: on any engine/parse error the caller writes a safe
//! `***` placeholder — never the raw envelope.

#[cfg(not(target_arch = "wasm32"))]
use std::env;

use crate::envelope::Envelope;

/// Host-only KylinMask loader: `dlopen` does not exist on wasm32, so this whole
/// module is compiled out there and the sink stays FAIL-CLOSED (`***`). The gate
/// adds no local deny-list and no raw fallback.
#[cfg(not(target_arch = "wasm32"))]
mod native {
    use std::ffi::{c_char, c_void, CStr};
    use std::path::{Path, PathBuf};
    use std::sync::Arc;

    use libloading::{Library, Symbol};

    use super::env;

    /// C-ABI signatures (the stable KylinMask C ABI).
    type CreateFn = unsafe extern "C" fn(*const c_char, usize, *mut i32) -> *mut c_void;
    type MaskJsonFn =
        unsafe extern "C" fn(*mut c_void, *const c_char, usize, *mut i32) -> *mut c_char;
    type FreeStrFn = unsafe extern "C" fn(*mut c_char);
    type DestroyFn = unsafe extern "C" fn(*mut c_void);

    /// Native lib candidates inside a package root (Rust cdylib naming:
    /// `lib`-prefixed on Unix, unprefixed on Windows).
    const LIB_NAMES: [&str; 4] = [
        "libkylinmask.dylib",
        "libkylinmask.so",
        "kylinmask.dll",
        "libkylinmask.dll",
    ];

    /// Platform slot used by the published archives (`lib/<slot>/`).
    fn platform_slot() -> Option<&'static str> {
        match (std::env::consts::OS, std::env::consts::ARCH) {
            ("windows", "x86_64") => Some("windows-x64"),
            ("windows", "aarch64") => Some("windows-arm64"),
            ("linux", "x86_64") => Some("linux-x64"),
            ("linux", "aarch64") => Some("linux-arm64"),
            ("macos", "x86_64") => Some("darwin-x64"),
            ("macos", "aarch64") => Some("darwin-arm64"),
            ("ios", "aarch64") => Some("ios-arm64"),
            ("android", "aarch64") => Some("android-arm64"),
            ("android", "x86_64") => Some("android-x64"),
            _ => None,
        }
    }

    /// Resolve the packaged native lib: explicit `KYLINMASK_LIB` wins, else the
    /// platform slot (`lib/<slot>/<name>` or `<slot>/lib/<name>`), else the older
    /// flat `<KYLINMASK_DIR>/lib/<name>` layout.
    fn lib_candidates() -> Vec<PathBuf> {
        let mut out = Vec::new();
        if let Ok(lib) = env::var("KYLINMASK_LIB") {
            if !lib.trim().is_empty() {
                out.push(PathBuf::from(lib));
            }
        }
        if let Ok(dir) = env::var("KYLINMASK_DIR") {
            if !dir.trim().is_empty() {
                let root = Path::new(&dir);
                if let Some(slot) = platform_slot() {
                    for name in LIB_NAMES {
                        out.push(root.join("lib").join(slot).join(name));
                        out.push(root.join(slot).join("lib").join(name));
                    }
                }
                for name in LIB_NAMES {
                    out.push(root.join("lib").join(name));
                }
            }
        }
        out
    }

    /// Candidate logger-v1 profile locations, in priority order. The deny-list
    /// lives in the KylinMask package, never here.
    fn profile_candidates() -> Vec<PathBuf> {
        let mut out = Vec::new();
        if let Ok(dir) = env::var("KYLINMASK_DIR") {
            if !dir.trim().is_empty() {
                out.push(
                    Path::new(&dir)
                        .join("configs")
                        .join("profiles")
                        .join("logger-v1.json"),
                );
            }
        }
        if let Ok(p) = env::var("KYLINMASK_PROFILE") {
            if !p.trim().is_empty() {
                out.push(PathBuf::from(p));
            }
        }
        out
    }

    /// The dlopened KylinMask cdylib. Symbols are looked up per call (cheap, and
    /// it keeps the borrow lifetimes out of the stored handle).
    struct KmLib {
        lib: Library,
    }

    impl KmLib {
        /// dlopen the first existing candidate. None = no packaged lib found.
        fn load() -> Option<KmLib> {
            for p in lib_candidates() {
                if p.is_file() {
                    // SAFETY: the published cdylib exports the stable KylinMask ABI.
                    if let Ok(lib) = unsafe { Library::new(&p) } {
                        let has_cleanup = unsafe { lib.get::<FreeStrFn>(b"kylinmask_free_string") }
                            .is_ok()
                            && unsafe { lib.get::<DestroyFn>(b"kylinmask_destroy") }.is_ok();
                        if has_cleanup {
                            return Some(KmLib { lib });
                        }
                    }
                }
            }
            None
        }

        /// Create an engine from a JSON config. None on config error.
        fn create(&self, json_config: &str) -> Option<*mut c_void> {
            let bytes = json_config.as_bytes();
            let f: Symbol<CreateFn> = unsafe { self.lib.get(b"kylinmask_create").ok()? };
            let mut err: i32 = 0;
            let ptr = unsafe { f(bytes.as_ptr() as *const c_char, bytes.len(), &mut err) };
            if ptr.is_null() {
                None
            } else {
                Some(ptr)
            }
        }

        /// Structured (key-based) masking of a JSON string. None when the engine
        /// has no structured config (unsupported) or the input is invalid JSON.
        fn mask_json(&self, engine: *mut c_void, json: &str) -> Option<String> {
            let bytes = json.as_bytes();
            let f: Symbol<MaskJsonFn> = unsafe { self.lib.get(b"kylinmask_mask_json").ok()? };
            let mut err: i32 = 0;
            let out = unsafe {
                f(
                    engine,
                    bytes.as_ptr() as *const c_char,
                    bytes.len(),
                    &mut err,
                )
            };
            if out.is_null() {
                return None;
            }
            let s = unsafe { CStr::from_ptr(out) }
                .to_string_lossy()
                .into_owned();
            if let Ok(free) = unsafe { self.lib.get::<FreeStrFn>(b"kylinmask_free_string") } {
                unsafe { free(out) };
            }
            Some(s)
        }

        /// Destroy an engine created by [`create`].
        fn destroy(&self, engine: *mut c_void) {
            if let Ok(f) = unsafe { self.lib.get::<DestroyFn>(b"kylinmask_destroy") } {
                unsafe { f(engine) };
            }
        }
    }

    /// An engine created from the logger-v1 profile: the dlopened library (shared)
    /// + the opaque native handle. Dropping it destroys the native engine. The
    /// handle is stored as `usize` so `Engine` stays `Send`.
    pub(super) struct Engine {
        lib: Arc<KmLib>,
        handle: usize,
    }

    impl Engine {
        fn handle_ptr(&self) -> *mut c_void {
            self.handle as *mut c_void
        }

        /// Structured mask of a JSON string (None = fail-closed).
        pub(super) fn mask_json(&self, json: &str) -> Option<String> {
            self.lib.mask_json(self.handle_ptr(), json)
        }
    }

    impl Drop for Engine {
        fn drop(&mut self) {
            self.lib.destroy(self.handle_ptr());
        }
    }

    /// Build a KylinMask engine from the first usable logger-v1 profile candidate.
    /// Returns None when unavailable OR no candidate yields a structured config —
    /// both cases are fail-closed (never a raw passthrough via `mask_json`).
    pub(super) fn load_engine() -> Option<Engine> {
        let lib = Arc::new(KmLib::load()?);
        for p in profile_candidates() {
            let Ok(text) = std::fs::read_to_string(&p) else {
                continue;
            };
            let Some(handle) = lib.create(&text) else {
                continue;
            };
            let engine = Engine {
                lib: Arc::clone(&lib),
                handle: handle as usize,
            };
            if engine.mask_json("{}").is_some() {
                return Some(engine);
            }
        }
        None
    }
} // end of the host-only `native` module

/// Owns the resolved masking engine for one Logger instance. Resolved at
/// `init()` time so each Logger honors the env state it was created under
/// (deterministic for tests, cheap: the logger-v1 profile compiles no regex).
/// On wasm32 there is no loadable engine and the sink is permanently
/// FAIL-CLOSED — the caller always writes the `***` placeholder.
pub struct Redactor {
    #[cfg(not(target_arch = "wasm32"))]
    engine: Option<native::Engine>,
}

impl Redactor {
    pub fn new() -> Self {
        #[cfg(not(target_arch = "wasm32"))]
        {
            Redactor {
                engine: native::load_engine(),
            }
        }
        #[cfg(target_arch = "wasm32")]
        {
            Redactor {}
        }
    }

    /// Whether a usable structured engine is present.
    pub fn available(&self) -> bool {
        #[cfg(not(target_arch = "wasm32"))]
        {
            self.engine.is_some()
        }
        #[cfg(target_arch = "wasm32")]
        {
            false
        }
    }

    /// Mask the whole envelope (fixed fields + nested fields) via KylinMask
    /// `logger-v1`. Returns None on any engine/parse error — the caller writes
    /// the fail-closed placeholder, never the raw envelope.
    pub fn mask(&self, env: &Envelope) -> Option<Envelope> {
        #[cfg(not(target_arch = "wasm32"))]
        {
            let engine = self.engine.as_ref()?;
            let json = serde_json::to_string(env).ok()?;
            let masked = engine.mask_json(&json)?;
            serde_json::from_str(&masked).ok()
        }
        #[cfg(target_arch = "wasm32")]
        {
            let _ = env;
            None
        }
    }
}

impl Default for Redactor {
    fn default() -> Self {
        Self::new()
    }
}

/// Fail-closed placeholder (ACR-5/SC8): every sensitive surface replaced with
/// `***`, never raw.
pub fn fail_closed(env: &Envelope) -> Envelope {
    let mut fields = serde_json::Map::new();
    for k in env.fields.keys() {
        fields.insert(k.clone(), serde_json::Value::String("***".into()));
    }
    Envelope {
        timestamp: env.timestamp.clone(),
        level: env.level.clone(),
        service: env.service.clone(),
        trace_id: env.trace_id.clone(),
        span_id: env.span_id.clone(),
        device_id: env.device_id.clone(),
        logger: env.logger.clone(),
        message: "***".into(),
        fields,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn env_with_fields(fields: serde_json::Map<String, serde_json::Value>) -> Envelope {
        crate::envelope::assemble(crate::envelope::AssembleInput {
            level: "info".into(),
            service: "svc".into(),
            component: "app".into(),
            message: "hi".into(),
            fields: Some(fields),
            trace_id: None,
            span_id: None,
            device_id: "d".repeat(16),
        })
    }

    #[test]
    fn fail_closed_masks_every_surface() {
        let mut fields = serde_json::Map::new();
        fields.insert("token".into(), serde_json::json!("raw"));
        fields.insert("n".into(), serde_json::json!(42));
        let out = fail_closed(&env_with_fields(fields));
        assert_eq!(out.message, "***");
        assert_eq!(out.fields["token"], serde_json::json!("***"));
        assert_eq!(out.fields["n"], serde_json::json!("***"));
    }

    #[test]
    fn no_engine_is_unavailable_and_fail_closed() {
        let saved_dir = std::env::var_os("KYLINMASK_DIR");
        let saved_lib = std::env::var_os("KYLINMASK_LIB");
        let saved_profile = std::env::var_os("KYLINMASK_PROFILE");
        std::env::remove_var("KYLINMASK_DIR");
        std::env::remove_var("KYLINMASK_LIB");
        std::env::remove_var("KYLINMASK_PROFILE");
        let r = Redactor::new();
        if let Some(d) = saved_dir {
            std::env::set_var("KYLINMASK_DIR", d);
        }
        if let Some(l) = saved_lib {
            std::env::set_var("KYLINMASK_LIB", l);
        }
        if let Some(p) = saved_profile {
            std::env::set_var("KYLINMASK_PROFILE", p);
        }
        assert!(!r.available());
        assert!(r.mask(&env_with_fields(serde_json::Map::new())).is_none());
    }
}
