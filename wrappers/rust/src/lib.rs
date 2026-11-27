//! # kylinlogger — thin Rust wrapper
//!
//! Glue only (SSoT `kylin-sdk-architecture.md` §4 rule 4): this crate declares
//! FFI to the KylinLogger core C ABI and does "Rust type ↔ C ABI type"
//! conversion, handle lifecycle (`Drop`), and error-code → `Result` mapping.
//! It embeds no core source and re-implements no logic.
//!
//! The core binary is loaded at runtime via `libloading`:
//! `$KYLINLOGGER_LIB` (the library file) → `$KYLINLOGGER_DIR/lib/<name>` → the OS
//! loader. Both are exported by `scripts/build.py build` / `... test`; the repo
//! has a single artifact root (`build/`), so no in-tree path is hard-coded.

use std::ffi::{c_char, c_void, CStr, CString};
use std::path::PathBuf;
use std::sync::{Arc, OnceLock};

use libloading::Library;

type CreateFn = unsafe extern "C" fn(*const c_char) -> *mut c_void;
type DestroyFn = unsafe extern "C" fn(*mut c_void);
type LogFn = unsafe extern "C" fn(
    *mut c_void,
    *const c_char,
    *const c_char,
    *const c_char,
    *const c_char,
) -> i32;
type ChildFn = unsafe extern "C" fn(*mut c_void, *const c_char) -> *mut c_void;
type SetLevelFn = unsafe extern "C" fn(*mut c_void, *const c_char) -> i32;
type FlushFn = unsafe extern "C" fn(*mut c_void) -> i32;
type QueueDroppedFn = unsafe extern "C" fn(*mut c_void) -> u64;
type TracePushFn = unsafe extern "C" fn(*const c_char, *const c_char) -> i32;
type TracePopFn = unsafe extern "C" fn() -> i32;
type LastErrFn = unsafe extern "C" fn() -> *mut c_char;
type FreeStrFn = unsafe extern "C" fn(*mut c_char);
type VersionFn = unsafe extern "C" fn() -> *const c_char;
type PropHeaderFn = unsafe extern "C" fn() -> *const c_char;

/// Wrapper error (maps the core's `i32` codes).
#[derive(Debug)]
pub struct Error {
    pub message: String,
    pub code: i32,
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "kylinlogger: {} (code {})", self.message, self.code)
    }
}

impl std::error::Error for Error {}

const OK: i32 = 0;

fn lib_names() -> &'static [&'static str] {
    if cfg!(windows) {
        &["kylinlogger.dll"]
    } else if cfg!(target_os = "macos") {
        &["libkylinlogger.dylib"]
    } else {
        &["libkylinlogger.so"]
    }
}

fn candidate_paths() -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Ok(lib) = std::env::var("KYLINLOGGER_LIB") {
        if !lib.trim().is_empty() {
            out.push(PathBuf::from(lib));
        }
    }
    if let Ok(dir) = std::env::var("KYLINLOGGER_DIR") {
        if !dir.trim().is_empty() {
            for n in lib_names() {
                out.push(PathBuf::from(&dir).join("lib").join(n));
                out.push(PathBuf::from(&dir).join(n));
            }
        }
    }
    // No in-tree fallback path: the repo has a single artifact root
    // (`build/<platform>/<config>/lib`) whose name depends on the host, so the
    // library is located through KYLINLOGGER_LIB / KYLINLOGGER_DIR — both exported
    // by `scripts/build.py build` and `scripts/build.py test`.
    out
}

/// The loaded core library + resolved ABI symbols.
struct Core {
    create: CreateFn,
    destroy: DestroyFn,
    log: LogFn,
    child: ChildFn,
    set_level: SetLevelFn,
    flush: FlushFn,
    queue_dropped: QueueDroppedFn,
    trace_push: TracePushFn,
    trace_pop: TracePopFn,
    last_err: LastErrFn,
    free_str: FreeStrFn,
    version: VersionFn,
    prop_header: PropHeaderFn,
    _lib: Library,
}

// SAFETY: the core C ABI is thread-safe (per include/kylinlogger.h); all
// symbols are plain function pointers.
unsafe impl Send for Core {}
unsafe impl Sync for Core {}

impl Core {
    fn load() -> Result<Core, Error> {
        let mut tried = Vec::new();
        for p in candidate_paths() {
            tried.push(p.display().to_string());
            if p.is_file() {
                if let Ok(lib) = unsafe { Library::new(&p) } {
                    return unsafe { Core::from_lib(lib) };
                }
            }
        }
        for name in lib_names() {
            tried.push((*name).to_string());
            if let Ok(lib) = unsafe { Library::new(name) } {
                return unsafe { Core::from_lib(lib) };
            }
        }
        Err(Error {
            code: -4,
            message: format!("core library not found; tried: {tried:?}"),
        })
    }

    unsafe fn from_lib(lib: Library) -> Result<Core, Error> {
        // Look up each symbol with its concrete type.
        let create = *lib.get::<CreateFn>(b"kylinlogger_create").map_err(miss)?;
        let destroy = *lib.get::<DestroyFn>(b"kylinlogger_destroy").map_err(miss)?;
        let log = *lib.get::<LogFn>(b"kylinlogger_log").map_err(miss)?;
        let child = *lib.get::<ChildFn>(b"kylinlogger_child").map_err(miss)?;
        let set_level = *lib
            .get::<SetLevelFn>(b"kylinlogger_set_level")
            .map_err(miss)?;
        let flush = *lib.get::<FlushFn>(b"kylinlogger_flush").map_err(miss)?;
        let queue_dropped = *lib
            .get::<QueueDroppedFn>(b"kylinlogger_queue_dropped")
            .map_err(miss)?;
        let trace_push = *lib
            .get::<TracePushFn>(b"kylinlogger_trace_push")
            .map_err(miss)?;
        let trace_pop = *lib
            .get::<TracePopFn>(b"kylinlogger_trace_pop")
            .map_err(miss)?;
        let last_err = *lib
            .get::<LastErrFn>(b"kylinlogger_last_error_message")
            .map_err(miss)?;
        let free_str = *lib
            .get::<FreeStrFn>(b"kylinlogger_free_string")
            .map_err(miss)?;
        let version = *lib.get::<VersionFn>(b"kylinlogger_version").map_err(miss)?;
        let prop_header = *lib
            .get::<PropHeaderFn>(b"kylinlogger_propagation_header")
            .map_err(miss)?;
        Ok(Core {
            create,
            destroy,
            log,
            child,
            set_level,
            flush,
            queue_dropped,
            trace_push,
            trace_pop,
            last_err,
            free_str,
            version,
            prop_header,
            _lib: lib,
        })
    }

    fn last_error(&self) -> String {
        let ptr = unsafe { (self.last_err)() };
        if ptr.is_null() {
            return "unknown error".into();
        }
        let s = unsafe { CStr::from_ptr(ptr) }
            .to_string_lossy()
            .into_owned();
        unsafe { (self.free_str)(ptr) };
        s
    }
}

fn miss(e: libloading::Error) -> Error {
    Error {
        code: -4,
        message: format!("missing core symbol: {e}"),
    }
}

fn core() -> Result<Arc<Core>, Error> {
    static CORE: OnceLock<Result<Arc<Core>, String>> = OnceLock::new();
    CORE.get_or_init(|| Core::load().map(Arc::new).map_err(|e| e.message))
        .as_ref()
        .map(Arc::clone)
        .map_err(|m| Error {
            code: -4,
            message: m.clone(),
        })
}

fn cstring(s: &str) -> CString {
    CString::new(s.replace('\0', " ")).unwrap_or_default()
}

/// Bootstrap options (mirror `InitOptions` in the core).
#[derive(Debug, Clone, Default)]
pub struct InitOptions {
    pub service: String,
    pub level: Option<String>,
    pub dest: Option<String>,
    pub log_dir: Option<String>,
    pub test_mode: Option<bool>,
}

/// The thin wrapper handle. `Drop` destroys the core handle.
pub struct Logger {
    core: Arc<Core>,
    handle: usize,
}

impl Logger {
    fn from_handle(core: Arc<Core>, handle: *mut c_void) -> Result<Logger, Error> {
        if handle.is_null() {
            return Err(Error {
                code: -1,
                message: core.last_error(),
            });
        }
        Ok(Logger {
            core,
            handle: handle as usize,
        })
    }

    fn h(&self) -> *mut c_void {
        self.handle as *mut c_void
    }

    fn emit(
        &self,
        level: &str,
        component: &str,
        message: &str,
        fields_json: Option<&str>,
    ) -> Result<(), Error> {
        let (l, c, m) = (cstring(level), cstring(component), cstring(message));
        let f = fields_json.map(cstring);
        let f_ptr = f.as_ref().map_or(std::ptr::null(), |s| s.as_ptr());
        let rc = unsafe { (self.core.log)(self.h(), l.as_ptr(), c.as_ptr(), m.as_ptr(), f_ptr) };
        check(self.core.as_ref(), rc)
    }

    pub fn log(
        &self,
        level: &str,
        component: &str,
        message: &str,
        fields_json: Option<&str>,
    ) -> Result<(), Error> {
        self.emit(level, component, message, fields_json)
    }
    pub fn trace(
        &self,
        component: &str,
        message: &str,
        fields_json: Option<&str>,
    ) -> Result<(), Error> {
        self.emit("trace", component, message, fields_json)
    }
    pub fn debug(
        &self,
        component: &str,
        message: &str,
        fields_json: Option<&str>,
    ) -> Result<(), Error> {
        self.emit("debug", component, message, fields_json)
    }
    pub fn info(
        &self,
        component: &str,
        message: &str,
        fields_json: Option<&str>,
    ) -> Result<(), Error> {
        self.emit("info", component, message, fields_json)
    }
    pub fn warn(
        &self,
        component: &str,
        message: &str,
        fields_json: Option<&str>,
    ) -> Result<(), Error> {
        self.emit("warn", component, message, fields_json)
    }
    pub fn error(
        &self,
        component: &str,
        message: &str,
        fields_json: Option<&str>,
    ) -> Result<(), Error> {
        self.emit("error", component, message, fields_json)
    }
    pub fn fatal(
        &self,
        component: &str,
        message: &str,
        fields_json: Option<&str>,
    ) -> Result<(), Error> {
        self.emit("fatal", component, message, fields_json)
    }

    pub fn child(&self, component: &str) -> Result<Logger, Error> {
        let c = cstring(component);
        let handle = unsafe { (self.core.child)(self.h(), c.as_ptr()) };
        Logger::from_handle(Arc::clone(&self.core), handle)
    }

    /// Bind a trace context for the duration of the closure (thread-local).
    /// The context is popped on scope exit — including on unwind — via an RAII
    /// guard, and only when the push actually succeeded.
    pub fn with_trace<T>(
        &self,
        trace_id: &str,
        span_id: Option<&str>,
        f: impl FnOnce() -> T,
    ) -> Result<T, Error> {
        let t = cstring(trace_id);
        let s = span_id.map(cstring);
        let s_ptr = s.as_ref().map_or(std::ptr::null(), |x| x.as_ptr());
        let rc = unsafe { (self.core.trace_push)(t.as_ptr(), s_ptr) };
        check(self.core.as_ref(), rc)?; // only pop when the push succeeded

        struct Guard(Arc<Core>);
        impl Drop for Guard {
            fn drop(&mut self) {
                unsafe { (self.0.trace_pop)() };
            }
        }
        let _guard = Guard(Arc::clone(&self.core));
        Ok(f())
    }

    pub fn set_level(&self, level: &str) -> Result<(), Error> {
        let l = cstring(level);
        check(self.core.as_ref(), unsafe {
            (self.core.set_level)(self.h(), l.as_ptr())
        })
    }

    pub fn flush(&self) -> Result<(), Error> {
        check(self.core.as_ref(), unsafe { (self.core.flush)(self.h()) })
    }

    pub fn queue_dropped(&self) -> u64 {
        unsafe { (self.core.queue_dropped)(self.h()) }
    }
}

impl Drop for Logger {
    fn drop(&mut self) {
        if self.handle != 0 {
            unsafe { (self.core.destroy)(self.handle as *mut c_void) };
            self.handle = 0;
        }
    }
}

fn check(core: &Core, rc: i32) -> Result<(), Error> {
    if rc == OK {
        Ok(())
    } else {
        Err(Error {
            code: rc,
            message: core.last_error(),
        })
    }
}

/// Core version string (mirror of `kylinlogger_version`; static, do not free).
pub fn core_version() -> Result<String, Error> {
    let core = core()?;
    static_text(unsafe { (core.version)() })
}

/// Propagated trace header name (mirror of `kylinlogger_propagation_header`).
pub fn propagation_header() -> Result<String, Error> {
    let core = core()?;
    static_text(unsafe { (core.prop_header)() })
}

fn static_text(ptr: *const c_char) -> Result<String, Error> {
    if ptr.is_null() {
        return Err(Error {
            code: -1,
            message: "null string from core".into(),
        });
    }
    Ok(unsafe { CStr::from_ptr(ptr) }
        .to_string_lossy()
        .into_owned())
}

/// Bootstrap a logger. Glue over `kylinlogger_create`.
pub fn init(opts: InitOptions) -> Result<Logger, Error> {
    let core = core()?;
    let mut obj = serde_json::Map::new();
    obj.insert("service".into(), serde_json::Value::String(opts.service));
    if let Some(v) = opts.level {
        obj.insert("level".into(), serde_json::Value::String(v));
    }
    if let Some(v) = opts.dest {
        obj.insert("dest".into(), serde_json::Value::String(v));
    }
    if let Some(v) = opts.log_dir {
        obj.insert("log_dir".into(), serde_json::Value::String(v));
    }
    if let Some(v) = opts.test_mode {
        obj.insert("test_mode".into(), serde_json::Value::Bool(v));
    }
    let json = serde_json::to_string(&serde_json::Value::Object(obj)).map_err(|e| Error {
        code: -1,
        message: e.to_string(),
    })?;
    let c = cstring(&json);
    let handle = unsafe { (core.create)(c.as_ptr()) };
    Logger::from_handle(core, handle)
}
