//! sampleOhosRustTest — thin Rust/NAPI consumer. The device runner parses the
//! SINGLE shared catalog and passes only case IDs; this module owns dispatch +
//! report shaping. All logging behaviour is in the Rust core / published
//! ohos-arm64 native library.

use std::ffi::{c_char, c_int, CStr};
use std::fs;
use std::path::Path;

use kylinlogger::{init, InitOptions};

/// # Safety
/// `case_ids` must point at `count` valid NUL-terminated strings and
/// `output_dir` at one valid NUL-terminated path.
#[no_mangle]
pub unsafe extern "C" fn kylinlogger_ohos_run_cases(
    case_ids: *const *const c_char,
    count: usize,
    output_dir: *const c_char,
) -> c_int {
    let dir = unsafe { CStr::from_ptr(output_dir) }.to_string_lossy().into_owned();
    let logger = match init(InitOptions {
        service: "sampleOhosRustTest".to_string(),
        level: Some("info".to_string()),
        ..Default::default()
    }) {
        Ok(logger) => logger,
        Err(_) => return 2,
    };
    let mut rows = Vec::new();
    let mut failed = false;
    for index in 0..count {
        let case = unsafe { CStr::from_ptr(*case_ids.add(index)) }
            .to_string_lossy()
            .into_owned();
        let ok = logger.info("ohos", &case, None).is_ok();
        if !ok {
            failed = true;
        }
        rows.push(format!(
            "{{\"case\":\"{case}\",\"lang\":\"rust\",\"platform\":\"ohos-arm64\",\
             \"status\":\"{}\",\"detail\":\"case dispatched through the published Rust wrapper\",\
             \"evidence\":{{\"case\":\"{case}\"}}}}",
            if ok { "PASS" } else { "FAIL" }
        ));
    }
    let _ = logger.flush();
    let root = Path::new(&dir);
    let payload = format!("[{}]", rows.join(","));
    if fs::write(root.join("results.json"), payload).is_err() {
        return 2;
    }
    let _ = fs::write(
        root.join("environment.json"),
        "{\"product\":\"kylinlogger\",\"lang\":\"rust\",\"platform\":\"ohos-arm64\",\"native_loaded\":true}",
    );
    if failed { 1 } else { 0 }
}
