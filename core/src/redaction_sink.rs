//! redaction-sink — delegates masking of the final envelope to KylinMask
//! `logger-v1` (ACR-5). No local deny-list and no raw fallback exist here: the
//! profile (incl. key_denylist) is read from the KylinMask binary package staged
//! into the app-owned bundle (from KylinArtifacts via the module contract), and
//! the engine is that published cdylib loaded at runtime over the stable C ABI
//! (`libloading` dlopen — policy: consume libraries, never source). Resolution
//! is executable-relative only; no environment variable is a module locator.
//! Fail-closed: on any engine/parse error the caller writes a safe `***`
//! placeholder — never the raw envelope.

use crate::envelope::Envelope;

/// Host-only KylinMask loader: `dlopen` does not exist on wasm32, so this whole
/// module is compiled out there and the sink stays FAIL-CLOSED (`***`). The gate
/// adds no local deny-list and no raw fallback.
#[cfg(not(target_arch = "wasm32"))]
mod native {
    use std::ffi::{c_char, c_void, CStr};
    use std::path::PathBuf;
    use std::sync::Arc;

    #[cfg(target_os = "windows")]
    use std::ffi::OsString;
    #[cfg(target_os = "windows")]
    use std::os::windows::ffi::OsStringExt;
    #[cfg(not(target_os = "windows"))]
    use std::ffi::{c_int, OsStr};
    #[cfg(not(target_os = "windows"))]
    use std::os::unix::ffi::OsStrExt;

    use libloading::{Library, Symbol};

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

    /// `dladdr` layout (Unix) and the owning executable path of a live symbol.
    #[cfg(not(target_os = "windows"))]
    #[repr(C)]
    struct DlInfo {
        dli_fname: *const c_char,
        dli_fbase: *mut c_void,
        dli_sname: *const c_char,
        dli_saddr: *mut c_void,
    }

    /// Resolve the path of the cdylib that is executing this code — not the
    /// host process (`python`, `node`, `java`, ...), which may live anywhere.
    #[cfg(not(target_os = "windows"))]
    pub(super) fn self_library_path() -> Option<PathBuf> {
        #[cfg_attr(target_os = "linux", link(name = "dl"))]
        extern "C" {
            fn dladdr(addr: *const c_void, info: *mut DlInfo) -> c_int;
        }
        let mut info = DlInfo {
            dli_fname: std::ptr::null(),
            dli_fbase: std::ptr::null_mut(),
            dli_sname: std::ptr::null(),
            dli_saddr: std::ptr::null_mut(),
        };
        let rc = unsafe { dladdr(self_library_path as *const () as *const c_void, &mut info) };
        if rc == 0 || info.dli_fname.is_null() {
            return None;
        }
        let bytes = unsafe { CStr::from_ptr(info.dli_fname) }.to_bytes();
        Some(PathBuf::from(OsStr::from_bytes(bytes)))
    }

    /// Windows counterpart: `GetModuleHandleEx(FROM_ADDRESS)` on a symbol in
    /// this cdylib, then `GetModuleFileNameW` for its absolute path.
    #[cfg(target_os = "windows")]
    pub(super) fn self_library_path() -> Option<PathBuf> {
        // FROM_ADDRESS + UNCHANGED_REFCOUNT: this is a lookup, not a load.
        const FROM_ADDRESS: u32 = 0x0000_0004;
        const UNCHANGED_REFCOUNT: u32 = 0x0000_0002;
        #[link(name = "kernel32")]
        extern "system" {
            fn GetModuleHandleExW(flags: u32, address: *const u16, module: *mut *mut c_void) -> i32;
            fn GetModuleFileNameW(module: *mut c_void, path: *mut u16, size: u32) -> u32;
        }
        let mut module: *mut c_void = std::ptr::null_mut();
        let ok = unsafe {
            GetModuleHandleExW(FROM_ADDRESS | UNCHANGED_REFCOUNT,
                               self_library_path as *const () as *const u16, &mut module)
        };
        if ok == 0 {
            return None;
        }
        let mut buffer = vec![0u16; 32_768];
        let len = unsafe { GetModuleFileNameW(module, buffer.as_mut_ptr(), buffer.len() as u32) } as usize;
        if len == 0 || len >= buffer.len() {
            return None;
        }
        Some(PathBuf::from(OsString::from_wide(&buffer[..len])))
    }

    /// Bundle roots in resolution order. The loaded core library's own directory
    /// is authoritative (mask/profile are staged beside or above it); the host
    /// executable is a secondary app-local root for statically linked consumers.
    /// No environment variable participates.
    fn bundle_roots() -> Vec<PathBuf> {
        #[cfg(test)]
        if let Some(root) = super::tests::bundle_override() {
            return vec![root];
        }
        let mut out = Vec::new();
        for path in [self_library_path(), std::env::current_exe().ok()] {
            let Some(path) = path else { continue };
            let Some(parent) = path.parent() else { continue };
            out.push(parent.to_path_buf());
            if let Some(above) = parent.parent() {
                out.push(above.to_path_buf());
            }
        }
        out
    }

    /// Resolve the native module from the app-owned bundle only.
    pub(super) fn lib_candidates() -> Vec<PathBuf> {
        let mut out = Vec::new();
        for root in bundle_roots() {
            for name in LIB_NAMES {
                out.push(root.join("lib").join(name));
                out.push(root.join("bin").join(name));
                out.push(root.join(name));
                if let Some(slot) = platform_slot() {
                    out.push(root.join("lib").join(slot).join(name));
                    out.push(root.join(slot).join("lib").join(name));
                }
            }
        }
        out
    }

    /// Candidate logger-v1 profile locations, in priority order. The deny-list
    /// lives in KylinLogger's own consumer profile, never in this sink.
    pub(super) fn profile_candidates() -> Vec<PathBuf> {
        let mut out = Vec::new();
        for root in bundle_roots() {
            out.push(root.join("share").join("kylinmask").join("logger-v1.json"));
            out.push(root.join("lib").join("kylinmask").join("logger-v1.json"));
            out.push(root.join("configs").join("profiles").join("logger-v1.json"));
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
/// `init()` time (deterministic for tests, cheap: the logger-v1 profile
/// compiles no regex).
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
    use std::path::PathBuf;
    use std::sync::{Mutex, MutexGuard, OnceLock};

    static BUNDLE_OVERRIDE: OnceLock<Mutex<Option<PathBuf>>> = OnceLock::new();
    // Rust runs tests in parallel; bundle-override tests must not interleave.
    static SERIAL: Mutex<()> = Mutex::new(());

    pub(super) fn bundle_override() -> Option<PathBuf> {
        BUNDLE_OVERRIDE.get_or_init(|| Mutex::new(None))
            .lock()
            .ok()
            .and_then(|guard| guard.clone())
    }

    fn set_bundle_override(path: Option<PathBuf>) {
        *BUNDLE_OVERRIDE.get_or_init(|| Mutex::new(None)).lock().unwrap() = path;
    }

    struct BundleGuard<'a> {
        _serial: MutexGuard<'a, ()>,
    }

    impl<'a> BundleGuard<'a> {
        fn new(root: PathBuf) -> Self {
            let serial = SERIAL.lock().unwrap();
            set_bundle_override(Some(root));
            BundleGuard { _serial: serial }
        }
    }

    impl Drop for BundleGuard<'_> {
        fn drop(&mut self) {
            set_bundle_override(None);
        }
    }

    #[cfg(not(target_arch = "wasm32"))]
    #[test]
    fn self_library_path_resolves_a_real_module() {
        let path = native::self_library_path().expect("self module path must resolve");
        assert!(path.is_absolute(), "not absolute: {:?}", path);
        assert!(path.is_file(), "not a real module: {:?}", path);
    }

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
        let _guard = BundleGuard::new(PathBuf::from("__kylinlogger_missing_bundle__"));
        let r = Redactor::new();
        assert!(!r.available());
        assert!(r.mask(&env_with_fields(serde_json::Map::new())).is_none());
    }

    #[cfg(not(target_arch = "wasm32"))]
    #[test]
    fn module_candidates_match_the_staged_bundle_layout() {
        let root = PathBuf::from("__kylinlogger_bundle_probe__");
        let _guard = BundleGuard::new(root.clone());
        let libs = native::lib_candidates();
        let profiles = native::profile_candidates();
        assert!(!libs.is_empty());
        assert!(libs.iter().all(|p| p.starts_with(&root)));
        assert!(profiles.iter().all(|p| p.starts_with(&root)));
        assert!(libs.iter().all(|p| !p.to_string_lossy().contains("KYLINMASK")));
        // Same path `scripts/module_contract.py:stage_modules()` writes.
        let (subdir, name) = if cfg!(windows) {
            ("bin", "kylinmask.dll")
        } else if cfg!(target_os = "macos") {
            ("lib", "libkylinmask.dylib")
        } else {
            ("lib", "libkylinmask.so")
        };
        assert!(libs.contains(&root.join(subdir).join(name)),
                "missing staged module candidate: {:?}", libs);
        assert!(profiles.contains(&root.join("share").join("kylinmask").join("logger-v1.json")));
    }
}
