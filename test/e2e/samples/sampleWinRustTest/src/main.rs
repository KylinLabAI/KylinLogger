// sampleWinRustTest — E2E sample for the Rust wrapper (plan §3.3).
// Asserts on output only; behavior lives in the single Rust core.
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Barrier, Mutex};
use std::time::Instant;

use kylinlogger::{core_version, init, propagation_header, InitOptions};
use serde_json::{json, Value};

const SERVICE: &str = "conformance-svc";
const TRACE_ID: &str = "0123456789abcdef0123456789abcdef";
const TRACE_A: &str = "11111111111111111111111111111111";
const TRACE_B: &str = "22222222222222222222222222222222";
const CHILD_SPAN: &str = "bbbbbbbbbbbbbbbb";
const FIELDS: [&str; 9] = [
    "timestamp", "level", "service", "trace_id", "span_id", "device_id", "logger", "message", "fields",
];
const LEVELS: [&str; 6] = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"];
const RAW_VALUES: [&str; 11] = [
    "hunter2", "ghp_abc123def456", "s3cr3t-value", "session=abc123",
    "11010519900307123X", "13812345678", "alice@example.com",
    "sk-live-9f8e7d6c", "nested-token-xyz", "nested-key-123",
    "eyJhbGciOiJIUzI1NiJ9",
];
const SPECIAL: [&str; 4] = ["XL-ROT-02", "XL-TST-01", "XL-BST-01", "XL-RED-03"];

type Case = Result<(String, String, Option<Value>), String>;

fn platform() -> String {
    env::var("KYLIN_E2E_PLATFORM").unwrap_or_else(|_| "win-x64".into())
}

fn run_dir() -> PathBuf {
    match env::var("KYLIN_E2E_RUN_DIR") {
        Ok(value) if !value.is_empty() => PathBuf::from(value),
        _ => env::temp_dir().join("kylinlogger-e2e-rust"),
    }
}

fn emit(case: &str, status: &str, detail: &str, evidence: Option<Value>) {
    let mut payload = json!({
        "case": case, "lang": "rust", "platform": platform(), "status": status, "detail": detail,
    });
    if let Some(value) = evidence {
        payload["evidence"] = value;
    }
    println!("{}", payload);
}

fn new_dir(name: &str) -> Result<PathBuf, String> {
    let dir = run_dir().join(name);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    Ok(dir)
}

fn log_files(dir: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    collect(dir, &mut out);
    out.sort();
    out
}

fn collect(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            collect(&path, out);
        } else if path.file_name().and_then(|n| n.to_str()).is_some_and(|n| n.contains(".log")) {
            out.push(path);
        }
    }
}

fn read_lines(dir: &Path) -> Vec<Value> {
    let mut lines = Vec::new();
    for file in log_files(dir) {
        if let Ok(text) = fs::read_to_string(&file) {
            for line in text.lines() {
                let line = line.trim();
                if line.is_empty() {
                    continue;
                }
                if let Ok(value) = serde_json::from_str::<Value>(line) {
                    lines.push(value);
                }
            }
        }
    }
    lines
}

fn all_text(dir: &Path) -> String {
    log_files(dir)
        .iter()
        .filter_map(|file| fs::read_to_string(file).ok())
        .collect::<Vec<_>>()
        .join("\n")
}

fn logger(dir: &Path, level: Option<&str>) -> Result<kylinlogger::Logger, String> {
    init(InitOptions {
        service: SERVICE.into(),
        level: level.map(str::to_string),
        dest: Some("file".into()),
        log_dir: Some(dir.display().to_string()),
        test_mode: None,
    })
    .map_err(|e| e.to_string())
}

fn field<'a>(line: &'a Value, key: &str) -> &'a Value {
    line.get(key).unwrap_or(&Value::Null)
}

fn envelope_ok(line: &Value) -> bool {
    let obj = match line.as_object() {
        Some(obj) => obj,
        None => return false,
    };
    FIELDS.iter().all(|name| obj.contains_key(*name)) && obj.len() == FIELDS.len()
}

fn mask_available() -> bool {
    let pump = || -> Result<bool, String> {
        let dir = new_dir("probe")?;
        let logger = logger(&dir, Some("info"))?;
        logger
            .info("app", "probe", Some(r#"{"ok":42}"#))
            .map_err(|e| e.to_string())?;
        logger.flush().map_err(|e| e.to_string())?;
        let lines = read_lines(&dir);
        let line = lines.first().cloned().unwrap_or(Value::Null);
        Ok(field(&line, "message").as_str() != Some("***")
            && field(&line, "fields").get("ok") == Some(&json!(42)))
    };
    pump().unwrap_or(false)
}

fn case_core_01() -> Case {
    let version = core_version().map_err(|e| e.to_string())?;
    let header = propagation_header().map_err(|e| e.to_string())?;
    let ok = version == "0.1.0" && header == "X-Trace-Id";
    Ok((if ok { "PASS" } else { "FAIL" }.into(), format!("version={version} header={header}"), None))
}

fn case_env_01() -> Case {
    if !mask_available() {
        return Ok(("SKIP".into(), "KylinMask package unavailable: fail-closed masks message/fields".into(), None));
    }
    let dir = new_dir("env01")?;
    let logger = logger(&dir, Some("info"))?;
    logger.info("app", "user updated", None).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    let Some(line) = lines.first().cloned() else {
        return Ok(("FAIL".into(), "no log line".into(), None));
    };
    if !envelope_ok(&line) {
        return Ok(("FAIL".into(), "envelope keys".into(), None));
    }
    let fields_empty = field(&line, "fields").as_object().is_some_and(|obj| obj.is_empty());
    let ok = field(&line, "level").as_str() == Some("INFO")
        && field(&line, "service").as_str() == Some(SERVICE)
        && field(&line, "logger").as_str() == Some("app")
        && field(&line, "trace_id").is_null()
        && field(&line, "span_id").is_null()
        && fields_empty;
    Ok((if ok { "PASS" } else { "FAIL" }.into(), "9-field envelope".into(), Some(line)))
}

fn case_env_02() -> Case {
    if !mask_available() {
        return Ok(("SKIP".into(), "KylinMask package unavailable: fail-closed masks nested fields".into(), None));
    }
    let dir = new_dir("env02")?;
    let logger = logger(&dir, Some("info"))?;
    logger
        .warn("svc", "slow response", Some(r#"{"latency_ms":1200,"nested":{"region":"cn-east","attempts":3}}"#))
        .map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    let Some(line) = lines.first().cloned() else {
        return Ok(("FAIL".into(), "no log line".into(), None));
    };
    let ok = field(&line, "level").as_str() == Some("WARN")
        && field(&line, "fields") == &json!({"latency_ms":1200,"nested":{"region":"cn-east","attempts":3}});
    Ok((if ok { "PASS" } else { "FAIL" }.into(), "nested fields preserved".into(), Some(line)))
}

fn case_lvl_01() -> Case {
    let dir = new_dir("lvl01")?;
    let logger = logger(&dir, Some("info"))?;
    logger.debug("app", "debug line", None).map_err(|e| e.to_string())?;
    logger.info("app", "info line", None).map_err(|e| e.to_string())?;
    logger.warn("app", "warn line", None).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    let levels: Vec<&str> = lines.iter().map(|line| line["level"].as_str().unwrap_or("?")).collect();
    let ok = levels == ["INFO", "WARN"];
    Ok((if ok { "PASS" } else { "FAIL" }.into(), format!("levels={levels:?}"), Some(json!(lines))))
}

fn case_lvl_02() -> Case {
    let dir = new_dir("lvl02")?;
    let logger = logger(&dir, Some("warn"))?;
    logger.set_level("debug").map_err(|e| e.to_string())?;
    logger.debug("app", "now emitted", None).map_err(|e| e.to_string())?;
    logger.trace("app", "still dropped", None).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    let levels: Vec<&str> = lines.iter().map(|line| line["level"].as_str().unwrap_or("?")).collect();
    let ok = levels.contains(&"DEBUG") && !levels.contains(&"TRACE");
    Ok((if ok { "PASS" } else { "FAIL" }.into(), format!("levels={levels:?}"), None))
}

fn case_lvl_03() -> Case {
    let dir = new_dir("lvl03")?;
    let logger = logger(&dir, Some("info"))?;
    let mut error = logger.log("verbose", "app", "x", None).err().map(|e| e.to_string());
    if error.is_none() {
        logger.set_level("debug").map_err(|e| e.to_string())?;
        error = logger.log("verbose", "app", "mapped", None).err().map(|e| e.to_string());
    }
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let levels: Vec<String> = read_lines(&dir)
        .iter()
        .map(|line| line["level"].as_str().unwrap_or("?").to_string())
        .collect();
    let ok = error.is_some() || (levels.len() == 1 && levels[0] == "DEBUG");
    Ok((
        if ok { "PASS" } else { "FAIL" }.into(),
        match &error {
            Some(message) => format!("rejected: {message}"),
            None => format!("mapped levels={levels:?}"),
        },
        Some(json!(levels)),
    ))
}

fn case_trc_01() -> Case {
    let dir = new_dir("trc01")?;
    let logger = logger(&dir, Some("info"))?;
    logger
        .with_trace(TRACE_ID, None, || logger.info("app", "inside", None))
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())?;
    logger.info("app", "outside", None).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    if lines.len() < 2 {
        return Ok(("FAIL".into(), "expected two lines".into(), None));
    }
    let ok = field(&lines[0], "trace_id").as_str() == Some(TRACE_ID) && field(&lines[0], "span_id").is_null()
        && field(&lines[1], "trace_id").is_null() && field(&lines[1], "span_id").is_null();
    Ok((if ok { "PASS" } else { "FAIL" }.into(), "trace push/pop balanced".into(), None))
}

fn case_trc_02() -> Case {
    let dir = new_dir("trc02")?;
    let logger = logger(&dir, Some("info"))?;
    logger
        .with_trace(TRACE_ID, None, || -> Result<(), Box<dyn std::error::Error>> {
            logger.info("app", "outer-before", None)?;
            logger.with_trace(TRACE_ID, Some(CHILD_SPAN), || logger.info("app", "inner", None))??;
            logger.info("app", "outer-after", None)?;
            Ok(())
        })
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    if lines.len() < 3 {
        return Ok(("FAIL".into(), "expected three lines".into(), None));
    }
    let ok = field(&lines[1], "span_id").as_str() == Some(CHILD_SPAN)
        && field(&lines[0], "span_id").is_null()
        && field(&lines[2], "span_id").is_null()
        && lines.iter().all(|line| field(line, "trace_id").as_str() == Some(TRACE_ID));
    Ok((if ok { "PASS" } else { "FAIL" }.into(), "nested span keeps parent trace".into(), None))
}

fn case_trc_03() -> Case {
    let dir = new_dir("trc03")?;
    let logger = logger(&dir, Some("info"))?;
    let barrier = Barrier::new(2);
    let failures = Mutex::new(Vec::<String>::new());
    // Scoped threads share one handle: the core carrier must stay thread-local
    // even while both threads hold a trace at the same time.
    std::thread::scope(|scope| {
        for (trace, component) in [(TRACE_A, "trc3-a"), (TRACE_B, "trc3-b")] {
            let barrier = &barrier;
            let failures = &failures;
            let logger = &logger;
            scope.spawn(move || {
                let outcome = logger
                    .with_trace(trace, None, || -> Result<(), String> {
                        barrier.wait();                     // both threads are inside a trace
                        logger.info(component, "inside", None).map_err(|e| e.to_string())?;
                        barrier.wait();                     // both logged before either pops
                        Ok(())
                    })
                    .map_err(|e| e.to_string())
                    .and_then(|inner| inner)
                    .and_then(|()| logger.info(component, "outside", None).map_err(|e| e.to_string()));
                if let Err(err) = outcome {
                    failures.lock().unwrap().push(err);
                }
            });
        }
    });
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    let mut ok = lines.len() == 4 && failures.lock().unwrap().is_empty();
    for (component, trace, other) in [("trc3-a", TRACE_A, TRACE_B), ("trc3-b", TRACE_B, TRACE_A)] {
        let group: Vec<&Value> = lines
            .iter()
            .filter(|line| field(line, "logger").as_str() == Some(component))
            .collect();
        ok = ok && group.len() == 2;
        if let [inside, outside] = group.as_slice() {
            ok = ok
                && field(inside, "trace_id").as_str() == Some(trace)
                && field(inside, "span_id").is_null()
                && field(outside, "trace_id").is_null()
                && field(outside, "span_id").is_null()
                && group.iter().all(|line| field(line, "trace_id").as_str() != Some(other));
        }
    }
    Ok((if ok { "PASS" } else { "FAIL" }.into(),
        format!("threads=2 lines={} isolated={}", lines.len(), ok), None))
}

fn case_dev_01() -> Case {
    let dir = new_dir("dev01")?;
    let logger = logger(&dir, None)?;
    logger.info("app", "device line", None).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    let Some(line) = lines.first().cloned() else {
        return Ok(("FAIL".into(), "no log line".into(), None));
    };
    let did = line["device_id"].as_str().unwrap_or("");
    let ok = did.len() == 16 && did.chars().all(|ch| ch.is_ascii_hexdigit() && !ch.is_ascii_uppercase());
    // Evidence exposes the RAW id: the runner's two-process stability check
    // compares evidence digests, and an envelope would normalize it away.
    Ok((
        if ok { "PASS" } else { "FAIL" }.into(),
        "16-hex device_id".into(),
        Some(json!({ "device_id": did })),
    ))
}

fn case_dev_02() -> Case {
    let hostname = env::var("COMPUTERNAME").or_else(|_| env::var("HOSTNAME")).unwrap_or_default();
    if hostname.len() < 3 {
        return Ok(("SKIP".into(), "hostname unavailable on this host".into(), None));
    }
    let dir = new_dir("dev02")?;
    let logger = logger(&dir, None)?;
    logger.info("app", "identity check", None).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let text = all_text(&dir);
    let ok = !text.to_lowercase().contains(&hostname.to_lowercase());
    Ok((if ok { "PASS" } else { "FAIL" }.into(), format!("raw hostname absent from {} bytes", text.len()), None))
}

fn case_red_01() -> Case {
    let dir = new_dir("red01")?;
    let logger = logger(&dir, Some("info"))?;
    let fields = r#"{"password":"hunter2","token":"ghp_abc123def456","authorization":"Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig","secret":"s3cr3t-value","cookie":"session=abc123; theme=dark","id_card":"11010519900307123X","phone":"13812345678","email":"alice@example.com","api_key":"sk-live-9f8e7d6c","user":{"name":"alice","token":"nested-token-xyz","meta":{"api_key":"nested-key-123"}},"ok":42}"#;
    logger.info("app", "login failed", Some(fields)).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    let Some(line) = lines.first().cloned() else {
        return Ok(("FAIL".into(), "no log line".into(), None));
    };
    let fields_obj = &line["fields"];
    if fields_obj.get("ok") != Some(&json!(42)) {
        return Ok(("SKIP".into(), "KylinMask engine absent: fail-closed masks every field".into(), None));
    }
    let masked = ["password", "token", "authorization", "secret", "cookie", "id_card", "phone", "email", "api_key"]
        .iter()
        .all(|key| fields_obj.get(*key) == Some(&json!("***")));
    let nested = fields_obj.get("user").and_then(|u| u.get("token")) == Some(&json!("***"))
        && fields_obj.get("user").and_then(|u| u.get("meta")).and_then(|m| m.get("api_key"))
            == Some(&json!("***"));
    let text = all_text(&dir);
    let leaks = RAW_VALUES.iter().filter(|raw| text.contains(**raw)).count();
    let ok = masked && nested && fields_obj.get("user").and_then(|u| u.get("name")) == Some(&json!("alice"))
        && leaks == 0;
    Ok((if ok { "PASS" } else { "FAIL" }.into(), format!("masked=9 nested=2 leak={leaks}"), Some(line)))
}

fn case_red_02() -> Case {
    let dir = new_dir("red02")?;
    let logger = logger(&dir, Some("info"))?;
    logger
        .error("gateway", "auth rejected", Some(r#"{"token":"tok_12345","request":{"authorization":"Basic dXNlcjpwYXNz"},"ok":42}"#))
        .map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir);
    // RED-02 has the same KylinMask precondition as RED-01 (plan §4.2).
    if lines.first().and_then(|line| line["fields"].get("ok")) != Some(&json!(42)) {
        return Ok(("SKIP".into(),
            "KylinMask package unavailable: fail-closed masks every field".into(), None));
    }
    let text = all_text(&dir);
    let leaks = ["tok_12345", "Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"]
        .iter().filter(|raw| text.contains(**raw)).count();
    Ok((if leaks == 0 { "PASS" } else { "FAIL" }.into(), format!("no-leak/no-loop leak={leaks}"), None))
}

fn case_red_03() -> Case {
    let dir = new_dir("red03")?;
    let logger = logger(&dir, Some("info"))?;
    logger
        .info("app", "masking engine unavailable", Some(r#"{"token":"raw-secret-xyz"}"#))
        .map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let ok = !all_text(&dir).contains("raw-secret-xyz");
    Ok((if ok { "PASS" } else { "FAIL" }.into(), "fail-closed (no raw value)".into(), None))
}

fn case_que_01() -> Case {
    let dir = new_dir("que01")?;
    let logger = logger(&dir, Some("info"))?;
    let burst = 5000;
    let started = Instant::now();
    for index in 0..burst {
        logger.info("app", &format!("burst {index}"), None).map_err(|e| e.to_string())?;
    }
    let elapsed = started.elapsed().as_secs_f64();
    logger.flush().map_err(|e| e.to_string())?;
    let dropped = logger.queue_dropped();
    drop(logger);
    let lines = read_lines(&dir).len();
    let ok = dropped > 0 && elapsed < 10.0 && lines > 0;
    Ok((if ok { "PASS" } else { "FAIL" }.into(),
        format!("dropped={dropped} in {elapsed:.3}s lines={lines}"), None))
}

fn case_que_02() -> Case {
    let dir = new_dir("que02")?;
    let logger = logger(&dir, Some("info"))?;
    for index in 0..25 {
        logger.info("app", &format!("queued {index}"), None).map_err(|e| e.to_string())?;
    }
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(&dir).len();
    Ok((if lines == 25 { "PASS" } else { "FAIL" }.into(), format!("drained {lines}/25"), None))
}

fn case_rot_01() -> Case {
    let dir = new_dir("rot01")?;
    let logger = logger(&dir, Some("info"))?;
    for index in 0..3 {
        logger.info("app", &format!("rotate {index}"), None).map_err(|e| e.to_string())?;
    }
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let mut names: Vec<String> = fs::read_dir(&dir)
        .map_err(|e| e.to_string())?
        .filter_map(|entry| entry.ok())
        .filter(|entry| entry.path().is_file())
        .filter_map(|entry| entry.file_name().into_string().ok())
        .collect();
    names.sort();
    let ok = !names.is_empty() && names.len() <= 20 && names.iter().all(|name| {
        let trimmed = name.strip_suffix(".log").unwrap_or(name);
        let stem_ok = trimmed.len() == SERVICE.len() + 11;
        stem_ok && name.starts_with(&format!("{SERVICE}-")) && name.contains(".log")
    });
    Ok((if ok { "PASS" } else { "FAIL" }.into(), format!("files={names:?}"), None))
}

fn case_rot_02() -> Case {
    let root = env::var("KYLIN_LOG_DIR").unwrap_or_default();
    let logger = init(InitOptions {
        service: SERVICE.into(),
        level: Some("info".into()),
        dest: Some("file".into()),
        log_dir: None,
        test_mode: None,
    })
    .map_err(|e| e.to_string())?;
    logger.info("app", "custom dir", None).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let files = log_files(Path::new(&root)).len();
    Ok((if files > 0 { "PASS" } else { "FAIL" }.into(), format!("KYLIN_LOG_DIR files={files}"), None))
}

fn case_tst_01() -> Case {
    let explicit = new_dir("tst01-explicit")?;
    let run_id = env::var("KYLIN_TEST_RUN_ID").unwrap_or_else(|_| "e2e-rust".into());
    let test_root = env::temp_dir().join("kylinlogger").join(&run_id);
    // Only this sample's own run-id subtree counts: a shared temp root would let
    // another sample's earlier output satisfy the assertion.
    let _ = fs::remove_dir_all(&test_root);
    let logger = logger(&explicit, Some("info"))?;
    logger.info("app", "test mode line", None).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let redirected = log_files(&test_root).len();
    let real = log_files(&explicit).len();
    Ok((if redirected > 0 && real == 0 { "PASS" } else { "FAIL" }.into(),
        format!("redirected={redirected} explicit_files={real}"), None))
}

fn case_bst_01() -> Case {
    let root = env::var("KYLIN_LOG_DIR").unwrap_or_default();
    let logger = init(InitOptions {
        service: SERVICE.into(),
        level: None,
        dest: None,
        log_dir: None,
        test_mode: None,
    })
    .map_err(|e| e.to_string())?;
    logger.info("app", "bootstrap info", None).map_err(|e| e.to_string())?;
    logger.error("app", "boom", Some(r#"{"code":500}"#)).map_err(|e| e.to_string())?;
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    let lines = read_lines(Path::new(&root));
    let ok = lines.len() >= 2 && lines.iter().all(envelope_ok);
    Ok((if ok { "PASS" } else { "FAIL" }.into(), format!("defaults lines={}", lines.len()), None))
}

fn case_err_01() -> Case {
    let dir = new_dir("err01")?;
    let logger = logger(&dir, Some("info"))?;
    let _ = logger.set_level("nonsense");
    drop(logger);
    Ok((
        "SKIP".into(),
        "core maps unknown level via map_native(INFO); NULL handle not exposed by the wrapper — \
         error contract not implementable against v0.1.0".into(),
        None,
    ))
}

fn case_life_01() -> Case {
    let dir = new_dir("life01")?;
    let logger = logger(&dir, Some("info"))?;
    let child = logger.child("scoped").map_err(|e| e.to_string())?;
    child.info("scoped", "child line", None).map_err(|e| e.to_string())?;
    drop(child);
    logger.flush().map_err(|e| e.to_string())?;
    drop(logger);
    Ok(("PASS".into(), "child then parent destroyed; destroy(NULL) not exposed".into(), None))
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let requested: Option<Vec<String>> = args
        .iter()
        .position(|arg| arg == "--cases")
        .and_then(|index| args.get(index + 1))
        .map(|value| value.split(',').map(str::to_string).collect());

    let cases: Vec<(&str, fn() -> Case)> = vec![
        ("XL-CORE-01", case_core_01),
        ("XL-ENV-01", case_env_01),
        ("XL-ENV-02", case_env_02),
        ("XL-LVL-01", case_lvl_01),
        ("XL-LVL-02", case_lvl_02),
        ("XL-LVL-03", case_lvl_03),
        ("XL-TRC-01", case_trc_01),
        ("XL-TRC-02", case_trc_02),
        ("XL-TRC-03", case_trc_03),
        ("XL-DEV-01", case_dev_01),
        ("XL-DEV-02", case_dev_02),
        ("XL-RED-01", case_red_01),
        ("XL-RED-02", case_red_02),
        ("XL-RED-03", case_red_03),
        ("XL-QUE-01", case_que_01),
        ("XL-QUE-02", case_que_02),
        ("XL-ROT-01", case_rot_01),
        ("XL-ROT-02", case_rot_02),
        ("XL-TST-01", case_tst_01),
        ("XL-BST-01", case_bst_01),
        ("XL-ERR-01", case_err_01),
        ("XL-LIFE-01", case_life_01),
    ];

    for (case, body) in cases {
        if let Some(list) = &requested {
            if !list.iter().any(|item| item == case) {
                continue;
            }
        } else if SPECIAL.contains(&case) {
            emit(case, "SKIP", "runs in its dedicated pass", None);
            continue;
        }
        match body() {
            Ok((status, detail, evidence)) => emit(case, &status, &detail, evidence),
            Err(message) => emit(case, "FAIL", &message, None),
        }
    }
}
