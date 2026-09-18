//! ffi — the stable C ABI (SSoT `kylin-sdk-architecture.md` §2.2).
//!
//! Handle pattern (`create → use → destroy`), `i32` error codes, POD/UTF-8
//! strings with explicit length-free NUL termination at the boundary only.
//! **Every language wrapper depends only on `include/kylinlogger.h`** and
//! contains zero business logic — all behavior is implemented once, here.
//!
//! Panics never cross the boundary: each entry point is wrapped in
//! `catch_unwind` and failures are surfaced via [`kylinlogger_last_error_message`].

use std::cell::RefCell;
use std::ffi::{c_char, CStr, CString};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::PathBuf;
use std::sync::OnceLock;

use serde::Deserialize;

use crate::adapter::{init, InitOptions, Logger};
use crate::trace_context;

/// Success.
pub const KYLOGGER_OK: i32 = 0;
/// Bad argument (unparseable JSON, empty required string, …).
pub const KYLOGGER_ERR_INVALID_ARG: i32 = -1;
/// Null handle passed to a call that requires one.
pub const KYLOGGER_ERR_NULL_HANDLE: i32 = -2;
/// Internal error (a panic was caught at the boundary).
pub const KYLOGGER_ERR_INTERNAL: i32 = -3;

thread_local! {
    static LAST_ERROR: RefCell<Option<CString>> = const { RefCell::new(None) };
}

fn set_last_error(msg: &str) {
    let cleaned = msg.replace('\0', " ");
    let c = CString::new(cleaned).unwrap_or_default();
    LAST_ERROR.with(|e| *e.borrow_mut() = Some(c));
}

fn clear_last_error() {
    LAST_ERROR.with(|e| *e.borrow_mut() = None);
}

/// `create` options decoded from the `options_json` argument.
#[derive(Deserialize, Default)]
struct OptionsJson {
    #[serde(default)]
    service: String,
    #[serde(default)]
    level: Option<String>,
    #[serde(default)]
    dest: Option<String>,
    #[serde(default)]
    log_dir: Option<String>,
    #[serde(default)]
    test_mode: Option<bool>,
}

/// # Safety
/// `p` must be NUL-terminated UTF-8 or null.
unsafe fn read_cstr(p: *const c_char) -> String {
    if p.is_null() {
        return String::new();
    }
    CStr::from_ptr(p).to_string_lossy().into_owned()
}

/// # Safety
/// `p` must be NUL-terminated UTF-8 or null.
unsafe fn read_cstr_opt(p: *const c_char) -> Option<String> {
    if p.is_null() {
        None
    } else {
        Some(CStr::from_ptr(p).to_string_lossy().into_owned())
    }
}

/// Static NUL-terminated version string (do not free).
#[no_mangle]
pub extern "C" fn kylinlogger_version() -> *const c_char {
    concat!(env!("CARGO_PKG_VERSION"), "\0").as_ptr() as *const c_char
}

/// Static NUL-terminated propagation header name (do not free). Single-sourced
/// from [`trace_context::PROPAGATION_HEADER`].
#[no_mangle]
pub extern "C" fn kylinlogger_propagation_header() -> *const c_char {
    static HEADER: OnceLock<CString> = OnceLock::new();
    let c = HEADER.get_or_init(|| CString::new(trace_context::PROPAGATION_HEADER).unwrap_or_default());
    c.as_ptr() as *const c_char
}

/// Create a logger from an `options_json` object:
/// `{ "service": "...", "level": "...", "dest": "...", "log_dir": "...", "test_mode": false }`.
/// Returns an opaque handle, or null on failure (see
/// [`kylinlogger_last_error_message`]).
///
/// # Safety
/// `options_json` must be NUL-terminated UTF-8 or null.
#[no_mangle]
pub extern "C" fn kylinlogger_create(options_json: *const c_char) -> *mut Logger {
    clear_last_error();
    let raw = unsafe { read_cstr(options_json) };
    let res = catch_unwind(AssertUnwindSafe(|| -> Result<Logger, String> {
        let opts: OptionsJson = if raw.trim().is_empty() {
            OptionsJson::default()
        } else {
            serde_json::from_str(&raw).map_err(|e| format!("invalid options JSON: {e}"))?
        };
        let init_opts = InitOptions {
            service: opts.service,
            level: opts.level,
            dest: opts.dest,
            log_dir: opts
                .log_dir
                .filter(|s| !s.trim().is_empty())
                .map(PathBuf::from),
            test_mode: opts.test_mode,
        };
        Ok(init(init_opts))
    }));
    match res {
        Ok(Ok(logger)) => Box::into_raw(Box::new(logger)),
        Ok(Err(e)) => {
            set_last_error(&e);
            std::ptr::null_mut()
        }
        Err(_) => {
            set_last_error("panic in kylinlogger_create");
            std::ptr::null_mut()
        }
    }
}

/// Destroy a logger handle created by [`kylinlogger_create`] or
/// [`kylinlogger_child`]. Null is a no-op.
///
/// # Safety
/// `h` must be a handle returned by this library and not already destroyed.
#[no_mangle]
pub extern "C" fn kylinlogger_destroy(h: *mut Logger) {
    if h.is_null() {
        return;
    }
    let _ = catch_unwind(AssertUnwindSafe(|| unsafe {
        drop(Box::from_raw(h));
    }));
}

/// Log one record. `fields_json` is an optional JSON object (null/empty = none).
///
/// # Safety
/// All pointers must be NUL-terminated UTF-8 (or null) and `h` a live handle.
#[no_mangle]
pub extern "C" fn kylinlogger_log(
    h: *mut Logger,
    level: *const c_char,
    component: *const c_char,
    message: *const c_char,
    fields_json: *const c_char,
) -> i32 {
    if h.is_null() {
        set_last_error("null handle");
        return KYLOGGER_ERR_NULL_HANDLE;
    }
    let logger = unsafe { &*h };
    let r = catch_unwind(AssertUnwindSafe(|| -> Result<(), String> {
        let level_raw = unsafe { read_cstr(level) };
        let component = unsafe { read_cstr(component) };
        let message = unsafe { read_cstr(message) };
        let fields = match unsafe { read_cstr_opt(fields_json) } {
            Some(s) if !s.trim().is_empty() => {
                Some(serde_json::from_str::<serde_json::Map<String, serde_json::Value>>(&s)
                    .map_err(|e| format!("invalid fields JSON: {e}"))?)
            }
            _ => None,
        };
        let level = if level_raw.trim().is_empty() {
            "info".to_string()
        } else {
            level_raw
        };
        logger.log(&level, &component, &message, fields);
        Ok(())
    }));
    match r {
        Ok(Ok(())) => {
            clear_last_error();
            KYLOGGER_OK
        }
        Ok(Err(e)) => {
            set_last_error(&e);
            KYLOGGER_ERR_INVALID_ARG
        }
        Err(_) => {
            set_last_error("panic in kylinlogger_log");
            KYLOGGER_ERR_INTERNAL
        }
    }
}

/// Create a child logger with a fixed component name (shares the pipeline).
/// Caller owns the returned handle and must [`kylinlogger_destroy`] it.
///
/// # Safety
/// `h` must be a live handle; `component` NUL-terminated UTF-8 or null.
#[no_mangle]
pub extern "C" fn kylinlogger_child(h: *mut Logger, component: *const c_char) -> *mut Logger {
    if h.is_null() {
        set_last_error("null handle");
        return std::ptr::null_mut();
    }
    let logger = unsafe { &*h };
    let r = catch_unwind(AssertUnwindSafe(|| {
        let component = unsafe { read_cstr(component) };
        logger.child(&component)
    }));
    match r {
        Ok(child) => {
            clear_last_error();
            Box::into_raw(Box::new(child))
        }
        Err(_) => {
            set_last_error("panic in kylinlogger_child");
            std::ptr::null_mut()
        }
    }
}

/// Adjust the runtime severity gate.
///
/// # Safety
/// `h` must be a live handle; `level` NUL-terminated UTF-8.
#[no_mangle]
pub extern "C" fn kylinlogger_set_level(h: *mut Logger, level: *const c_char) -> i32 {
    if h.is_null() {
        set_last_error("null handle");
        return KYLOGGER_ERR_NULL_HANDLE;
    }
    let logger = unsafe { &*h };
    let r = catch_unwind(AssertUnwindSafe(|| {
        let level = unsafe { read_cstr(level) };
        logger.set_level(&level);
    }));
    if r.is_err() {
        set_last_error("panic in kylinlogger_set_level");
        return KYLOGGER_ERR_INTERNAL;
    }
    clear_last_error();
    KYLOGGER_OK
}

/// Drain the async queue (blocks until empty + idle).
///
/// # Safety
/// `h` must be a live handle.
#[no_mangle]
pub extern "C" fn kylinlogger_flush(h: *mut Logger) -> i32 {
    if h.is_null() {
        set_last_error("null handle");
        return KYLOGGER_ERR_NULL_HANDLE;
    }
    let logger = unsafe { &*h };
    let r = catch_unwind(AssertUnwindSafe(|| logger.flush()));
    if r.is_err() {
        set_last_error("panic in kylinlogger_flush");
        return KYLOGGER_ERR_INTERNAL;
    }
    clear_last_error();
    KYLOGGER_OK
}

/// Number of records dropped by the bounded queue (overflow counter, ACR-8).
///
/// # Safety
/// `h` must be a live handle.
#[no_mangle]
pub extern "C" fn kylinlogger_queue_dropped(h: *mut Logger) -> u64 {
    if h.is_null() {
        return 0;
    }
    let logger = unsafe { &*h };
    catch_unwind(AssertUnwindSafe(|| logger.queue_stats().dropped)).unwrap_or(0)
}

/// Bind a trace context on the current thread (FFI form of `with_trace`).
///
/// # Safety
/// `trace_id`/`span_id` must be NUL-terminated UTF-8 (span_id may be null).
#[no_mangle]
pub extern "C" fn kylinlogger_trace_push(
    trace_id: *const c_char,
    span_id: *const c_char,
) -> i32 {
    let r = catch_unwind(AssertUnwindSafe(|| -> Result<(), String> {
        let trace_id = unsafe { read_cstr(trace_id) };
        if trace_id.trim().is_empty() {
            return Err("empty trace_id".into());
        }
        let span_id = unsafe { read_cstr_opt(span_id) }.filter(|s| !s.trim().is_empty());
        trace_context::push(&trace_id, span_id.as_deref());
        Ok(())
    }));
    match r {
        Ok(Ok(())) => {
            clear_last_error();
            KYLOGGER_OK
        }
        Ok(Err(e)) => {
            set_last_error(&e);
            KYLOGGER_ERR_INVALID_ARG
        }
        Err(_) => {
            set_last_error("panic in kylinlogger_trace_push");
            KYLOGGER_ERR_INTERNAL
        }
    }
}

/// Unbind the most recent trace context on the current thread.
#[no_mangle]
pub extern "C" fn kylinlogger_trace_pop() -> i32 {
    if catch_unwind(AssertUnwindSafe(trace_context::pop)).is_err() {
        set_last_error("panic in kylinlogger_trace_pop");
        return KYLOGGER_ERR_INTERNAL;
    }
    clear_last_error();
    KYLOGGER_OK
}

/// Last error message set by this thread; caller must free with
/// [`kylinlogger_free_string`]. Null when no error was recorded.
#[no_mangle]
pub extern "C" fn kylinlogger_last_error_message() -> *mut c_char {
    catch_unwind(AssertUnwindSafe(|| {
        LAST_ERROR.with(|e| {
            let owned = e.borrow().as_ref().map(|c| c.to_string_lossy().into_owned());
            match owned {
                Some(m) => CString::new(m).unwrap_or_default().into_raw(),
                None => std::ptr::null_mut(),
            }
        })
    }))
    .unwrap_or(std::ptr::null_mut())
}

/// Free a string returned by this library (e.g. `last_error_message`).
///
/// # Safety
/// `p` must be null or a pointer returned by this library and not freed twice.
#[no_mangle]
pub extern "C" fn kylinlogger_free_string(p: *mut c_char) {
    if p.is_null() {
        return;
    }
    let _ = catch_unwind(AssertUnwindSafe(|| unsafe {
        drop(CString::from_raw(p));
    }));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn version_is_nonempty() {
        let v = kylinlogger_version();
        let s = unsafe { CStr::from_ptr(v) }.to_str().unwrap();
        assert!(!s.is_empty());
    }

    #[test]
    fn create_log_flush_roundtrip() {
        // test_mode keeps device_id + file sinks out of the real dirs (SC5).
        let opts = CString::new(r#"{"service":"ffi-test","test_mode":true}"#).unwrap();
        let h = kylinlogger_create(opts.as_ptr());
        assert!(!h.is_null());
        let level = CString::new("info").unwrap();
        let comp = CString::new("core").unwrap();
        let msg = CString::new("hello").unwrap();
        let fields = CString::new(r#"{"k":"v"}"#).unwrap();
        let rc = kylinlogger_log(h, level.as_ptr(), comp.as_ptr(), msg.as_ptr(), fields.as_ptr());
        assert_eq!(rc, KYLOGGER_OK);
        assert_eq!(kylinlogger_flush(h), KYLOGGER_OK);
        kylinlogger_destroy(h);
    }

    #[test]
    fn invalid_options_reports_error() {
        let opts = CString::new("{ not json").unwrap();
        let h = kylinlogger_create(opts.as_ptr());
        assert!(h.is_null());
        let err = kylinlogger_last_error_message();
        assert!(!err.is_null());
        kylinlogger_free_string(err);
    }
}
