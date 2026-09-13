//! redaction-sink — delegates masking of the final envelope to KylinMask
//! `logger-v1` (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no
//! raw fallback exist here: the profile (incl. key_denylist) is read from the
//! KylinMask binary package (`KYLINMASK_DIR` — the vendored package pulled
//! from KylinArtifacts, or a dev override), and the engine is the published
//! cdylib loaded at runtime over the stable C ABI (`libloading` dlopen —
//! policy: consume libraries, never source). Fail-closed: on any engine/parse
//! error the caller writes a safe `***` placeholder — never the raw envelope.

use std::env;
use std::ffi::{c_char, c_void, CStr, CString};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use libloading::{Library, Symbol};

use crate::envelope::Envelope;

/// C-ABI signatures (core/include/kylinmask.h — the stable cross-language ABI).
type CreateFn = unsafe extern "C" fn(*const c_char) -> *mut c_void;
type MaskJsonFn = unsafe extern "C" fn(*mut c_void, *const c_char) -> *mut c_char;
type FreeStrFn = unsafe extern "C" fn(*mut c_char);
type DestroyFn = unsafe extern "C" fn(*mut c_void);

/// Native lib candidates inside a package root (Rust cdylib naming:
/// `lib`-prefixed on Unix, unprefixed on Windows).
const LIB_NAMES: [&str; 4] =
    ["libkylinmask.dylib", "libkylinmask.so", "kylinmask.dll", "libkylinmask.dll"];

/// Resolve the packaged native lib: explicit `KYLINMASK_LIB` wins, else
/// `<KYLINMASK_DIR>/lib/<name>`.
fn lib_candidates() -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Ok(lib) = env::var("KYLINMASK_LIB") {
        if !lib.trim().is_empty() {
            out.push(PathBuf::from(lib));
        }
    }
    if let Ok(dir) = env::var("KYLINMASK_DIR") {
        if !dir.trim().is_empty() {
            for name in LIB_NAMES {
                out.push(Path::new(&dir).join("lib").join(name));
            }
        }
    }
    out
}

/// Candidate logger-v1 profile locations, in priority order. The deny-list
/// lives in the KylinMask package, never here (AGENTS.md core-module rule).
fn profile_candidates() -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Ok(dir) = env::var("KYLINMASK_DIR") {
        if !dir.trim().is_empty() {
            out.push(Path::new(&dir).join("configs").join("profiles").join("logger-v1.json"));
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
                // SAFETY: the published cdylib exports the stable kylinmask.h
                // ABI; RTLD_LOCAL keeps its symbols out of the global namespace.
                if let Ok(lib) = unsafe { Library::new(&p) } {
                    // Reject a lib missing the ABI's cleanup symbols up front —
                    // a per-call lookup failure below would otherwise silently
                    // leak the native string/handle instead of failing loud.
                    let has_cleanup = unsafe { lib.get::<FreeStrFn>(b"kylinmask_free_string") }.is_ok()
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
        let cfg = CString::new(json_config).ok()?;
        let f: Symbol<CreateFn> = unsafe { self.lib.get(b"kylinmask_create").ok()? };
        let ptr = unsafe { f(cfg.as_ptr()) };
        if ptr.is_null() { None } else { Some(ptr) }
    }

    /// Structured (key-based) masking of a JSON string. None when the engine
    /// has no structured config (unsupported) or the input is invalid JSON.
    fn mask_json(&self, engine: *mut c_void, json: &str) -> Option<String> {
        let input = CString::new(json).ok()?;
        let f: Symbol<MaskJsonFn> = unsafe { self.lib.get(b"kylinmask_mask_json").ok()? };
        let out = unsafe { f(engine, input.as_ptr()) };
        if out.is_null() {
            return None;
        }
        let s = unsafe { CStr::from_ptr(out) }.to_string_lossy().into_owned();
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
/// handle is stored as `usize` so `Engine` stays `Send` (the async queue moves
/// the redactor into its worker thread).
struct Engine {
    lib: Arc<KmLib>,
    handle: usize,
}

impl Engine {
    fn handle_ptr(&self) -> *mut c_void {
        self.handle as *mut c_void
    }

    /// Structured mask of a JSON string (None = fail-closed).
    fn mask_json(&self, json: &str) -> Option<String> {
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
fn load_engine() -> Option<Engine> {
    let lib = Arc::new(KmLib::load()?);
    // Try each candidate in priority order; a candidate only wins when it
    // creates a structured engine (probe `{}`). KYLINMASK_PROFILE therefore
    // stays reachable even when the packaged profile is present but unusable.
    for p in profile_candidates() {
        let Ok(text) = std::fs::read_to_string(&p) else { continue };
        let Some(handle) = lib.create(&text) else { continue };
        // Structured config required (mirrors the old `has_structured` gate):
        // `kylinmask_mask_json` returns NULL when the engine has no structured
        // config. Dropping a non-structured engine destroys the native handle.
        let engine = Engine { lib: Arc::clone(&lib), handle: handle as usize };
        if engine.mask_json("{}").is_some() {
            return Some(engine);
        } // Engine::drop destroys this non-structured handle; try the next profile
    }
    None
}

/// Owns the resolved masking engine for one Logger instance. Resolved at
/// `init()` time so each Logger honors the env state it was created under
/// (deterministic for tests, cheap: the logger-v1 profile compiles no regex).
pub struct Redactor {
    engine: Option<Engine>,
}

impl Redactor {
    pub fn new() -> Self {
        Redactor { engine: load_engine() }
    }

    /// Whether a usable structured engine is present.
    pub fn available(&self) -> bool {
        self.engine.is_some()
    }

    /// Mask the whole envelope (fixed fields + nested fields) via KylinMask
    /// `logger-v1`. Returns None on any engine/parse error — the caller writes
    /// the fail-closed placeholder, never the raw envelope.
    pub fn mask(&self, env: &Envelope) -> Option<Envelope> {
        let engine = self.engine.as_ref()?;
        let json = serde_json::to_string(env).ok()?;
        let masked = engine.mask_json(&json)?;
        serde_json::from_str(&masked).ok()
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
        // Without KYLINMASK_DIR/KYLINMASK_LIB/KYLINMASK_PROFILE there is no
        // engine (no packaged lib to dlopen).
        let saved_dir = env::var_os("KYLINMASK_DIR");
        let saved_lib = env::var_os("KYLINMASK_LIB");
        let saved_profile = env::var_os("KYLINMASK_PROFILE");
        env::remove_var("KYLINMASK_DIR");
        env::remove_var("KYLINMASK_LIB");
        env::remove_var("KYLINMASK_PROFILE");
        let r = Redactor::new();
        if let Some(d) = saved_dir {
            env::set_var("KYLINMASK_DIR", d);
        }
        if let Some(l) = saved_lib {
            env::set_var("KYLINMASK_LIB", l);
        }
        if let Some(p) = saved_profile {
            env::set_var("KYLINMASK_PROFILE", p);
        }
        assert!(!r.available());
        assert!(r.mask(&env_with_fields(serde_json::Map::new())).is_none());
    }
}
