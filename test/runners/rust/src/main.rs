//! Rust conformance suite — every E2E-* case from ta_plan.md, run against the
//! BUILT adapter crate with the real KylinMask engine (SC8). Mirrors
//! `test/runners/ts/conformance.test.mjs` and reads the SAME shared fixtures
//! (`test/fixtures/conformance.json`). Stage I -> J gate: all cases green.
//!
//! Run: `cargo run --manifest-path test/runners/rust/Cargo.toml`

use std::env;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use kylinlogger::{init, InitOptions};
use serde_json::Value;

const SERVICE: &str = "conformance-svc";
const ENVELOPE_FIELDS: [&str; 9] = [
    "timestamp", "level", "service", "trace_id", "span_id",
    "device_id", "logger", "message", "fields",
];
// defaultKMDir: the gitignored vendor cache (<repoRoot>/vendor/kylinmask),
// resolved at compile time relative to this crate. Env KYLINMASK_DIR (exported
// by tools/build.py) always wins; this only covers direct `cargo run` calls.
const DEFAULT_KM_DIR: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../../vendor/kylinmask");

// ---------------------------------------------------------------------------
// Fixtures + tiny helpers
// ---------------------------------------------------------------------------

fn fixtures() -> Value {
    let p = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../fixtures/conformance.json");
    let text = std::fs::read_to_string(&p).expect("read conformance fixtures");
    serde_json::from_str(&text).expect("parse conformance fixtures")
}

fn case<'a>(f: &'a Value, group: &str, idx: usize) -> &'a Value {
    &f["cases"][group][idx]
}

fn matches_timestamp(s: &str) -> bool {
    // ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$
    let b = s.as_bytes();
    b.len() == 24
        && b[..4].iter().all(|c| c.is_ascii_digit())
        && b[4] == b'-'
        && b[5..7].iter().all(|c| c.is_ascii_digit())
        && b[7] == b'-'
        && b[8..10].iter().all(|c| c.is_ascii_digit())
        && b[10] == b'T'
        && b[11..13].iter().all(|c| c.is_ascii_digit())
        && b[13] == b':'
        && b[14..16].iter().all(|c| c.is_ascii_digit())
        && b[16] == b':'
        && b[17..19].iter().all(|c| c.is_ascii_digit())
        && b[19] == b'.'
        && b[20..23].iter().all(|c| c.is_ascii_digit())
        && b[23] == b'Z'
}

fn matches_device_id(s: &str) -> bool {
    s.len() == 16 && s.chars().all(|c| c.is_ascii_hexdigit())
}

fn is_log_file(name: &str) -> bool {
    if name.ends_with(".log") {
        return true;
    }
    if let Some(idx) = name.rfind(".log.") {
        return name[idx + 5..].chars().all(|c| c.is_ascii_digit());
    }
    false
}

/// Recursively read all JSON envelope lines from every rotating log file under
/// `dir` (never config records such as device_id.json), oldest first.
fn read_all_lines(dir: &Path) -> Vec<Value> {
    let mut lines = Vec::new();
    if !dir.exists() {
        return lines;
    }
    fn walk(d: &Path, lines: &mut Vec<Value>) {
        let Ok(rd) = std::fs::read_dir(d) else { return };
        for e in rd.flatten() {
            let p = e.path();
            if p.is_dir() {
                walk(&p, lines);
                continue;
            }
            let name = e.file_name().to_string_lossy().into_owned();
            if !is_log_file(&name) {
                continue;
            }
            let Ok(text) = std::fs::read_to_string(&p) else { continue };
            for raw in text.lines() {
                let t = raw.trim();
                if t.is_empty() {
                    continue;
                }
                if let Ok(v) = serde_json::from_str::<Value>(t) {
                    lines.push(v);
                }
            }
        }
    }
    walk(dir, &mut lines);
    lines.sort_by(|a, b| a["timestamp"].as_str().cmp(&b["timestamp"].as_str()));
    lines
}

fn assert_envelope(actual: &Value, expected: &Value) -> Result<(), String> {
    let actual = actual.as_object().ok_or("actual line is not an object")?;
    let expected = expected.as_object().ok_or("expected envelope is not an object")?;
    for (k, ev) in expected {
        let av = actual.get(k).ok_or_else(|| format!("missing envelope field {k}"))?;
        if k == "timestamp" && ev.as_str() == Some("<TS>") {
            let s = av.as_str().ok_or("timestamp not a string")?;
            if !matches_timestamp(s) {
                return Err(format!("timestamp format: {s}"));
            }
            continue;
        }
        if k == "device_id" && ev.as_str() == Some("<DEVICE_ID>") {
            let s = av.as_str().ok_or("device_id not a string")?;
            if !matches_device_id(s) {
                return Err(format!("device_id pattern: {s}"));
            }
            continue;
        }
        if av != ev {
            return Err(format!("envelope field {k}: got {av}, want {ev}"));
        }
    }
    let mut keys: Vec<&String> = actual.keys().collect();
    keys.sort();
    let mut want: Vec<&str> = ENVELOPE_FIELDS.to_vec();
    want.sort();
    if keys.len() != want.len() {
        return Err(format!("envelope has {} fields, want {}", keys.len(), want.len()));
    }
    for (a, w) in keys.iter().zip(want.iter()) {
        if a.as_str() != *w {
            return Err(format!("unexpected envelope key {a}"));
        }
    }
    Ok(())
}

fn no_raw(text: &str, values: &[&str], label: &str) -> Result<(), String> {
    for v in values {
        if text.contains(v) {
            let head: String = v.chars().take(32).collect();
            return Err(format!("{label}: raw value leaked -> {head}"));
        }
    }
    Ok(())
}

fn assert_eq<T: PartialEq + std::fmt::Debug>(a: T, b: T, what: impl Into<String>) -> Result<(), String> {
    if a == b {
        Ok(())
    } else {
        Err(format!("{}: {:?} != {:?}", what.into(), a, b))
    }
}

fn assert_true(cond: bool, what: impl Into<String>) -> Result<(), String> {
    if cond {
        Ok(())
    } else {
        Err(what.into())
    }
}

// ---------------------------------------------------------------------------
// Run workspace + env handling
// ---------------------------------------------------------------------------

static RUN_COUNTER: AtomicUsize = AtomicUsize::new(0);

/// Fresh run-scoped workspace; sets KYLIN_CONFIG_DIR + KYLIN_TEST_MODE=0.
fn workspace() -> PathBuf {
    let n = RUN_COUNTER.fetch_add(1, Ordering::Relaxed);
    let ms = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_millis();
    let run_id = format!("run-{ms}-{}-{n}", std::process::id());
    let root = env::temp_dir().join("kylinlogger").join(run_id);
    std::fs::create_dir_all(&root).unwrap();
    env::set_var("KYLIN_CONFIG_DIR", root.join("config"));
    env::set_var("KYLIN_TEST_MODE", "0");
    root
}

/// Set/restore env vars around `f` (sequential runner; guards restore always).
fn with_env<K: FnOnce() -> Result<(), String>>(
    pairs: &[(&str, Option<&str>)],
    f: K,
) -> Result<(), String> {
    let saved: Vec<(String, Option<String>)> = pairs
        .iter()
        .map(|(k, _)| (k.to_string(), env::var(k).ok()))
        .collect();
    for (k, v) in pairs {
        match v {
            Some(val) => env::set_var(k, val),
            None => env::remove_var(k),
        }
    }
    let r = f();
    for (k, v) in saved {
        match v {
            Some(val) => env::set_var(k, val),
            None => env::remove_var(k),
        }
    }
    r
}

// ---------------------------------------------------------------------------
// Child-mode entry points (cross-process checks: device stability, container
// stdout capture — the Rust runner cannot redirect its own stdout in-process).
// ---------------------------------------------------------------------------

fn child_main(mode: &str) {
    match mode {
        "device_probe" => {
            println!("DEVICE:{}", kylinlogger::device_id::current());
        }
        "ctn_console" => {
            let ws = PathBuf::from(env::var("KYLIN_CTN_DIR").unwrap_or_default());
            let logger = init(InitOptions {
                service: SERVICE.to_string(),
                dest: Some("file".to_string()),
                log_dir: Some(ws),
                test_mode: Some(false),
                ..Default::default()
            });
            logger.info("app", "container line", None);
            logger.flush();
        }
        "ctn_fallback" => {
            let ws = PathBuf::from(env::var("KYLIN_CTN_DIR").unwrap_or_default());
            let logger = init(InitOptions {
                service: SERVICE.to_string(),
                dest: Some("file".to_string()),
                log_dir: Some(ws),
                test_mode: Some(false),
                ..Default::default()
            });
            logger.info("app", "fallback line", None);
            logger.flush();
        }
        _ => std::process::exit(2),
    }
}

fn spawn_child(mode: &str, extra: &[(&str, Option<&str>)]) -> Result<std::process::Output, String> {
    let exe = std::env::current_exe().map_err(|e| format!("current_exe: {e}"))?;
    let mut cmd = std::process::Command::new(exe);
    cmd.env("KYLIN_CONFORM_CHILD", mode)
        .env("KYLIN_TEST_MODE", "0");
    for (k, v) in extra {
        match v {
            Some(val) => {
                cmd.env(k, val);
            }
            None => {
                cmd.env_remove(k);
            }
        }
    }
    cmd.output().map_err(|e| format!("spawn {mode}: {e}"))
}

// ---------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------

fn check(failures: &mut Vec<String>, name: &str, f: impl FnOnce() -> Result<(), String>) {
    match f() {
        Ok(()) => println!("  PASS {name}"),
        Err(e) => {
            println!("  FAIL {name}: {e}");
            failures.push(format!("{name}: {e}"));
        }
    }
}

// ---------------------------------------------------------------------------
// The suite
// ---------------------------------------------------------------------------

fn run_suite() -> i32 {
    let f = fixtures();
    let mut failures: Vec<String> = Vec::new();

    // The whole suite runs against the real KylinMask engine (SC8).
    let km_dir = env::var("KYLINMASK_DIR").unwrap_or_else(|_| DEFAULT_KM_DIR.to_string());
    env::set_var("KYLINMASK_DIR", &km_dir);

    // ----------------------------------------------------------------- E1
    check(&mut failures, "E2E-ENV-1 [core]", || {
        let c = case(&f, "envelope", 0);
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        logger.info(c["component"].as_str().unwrap(), c["message"].as_str().unwrap(), None);
        logger.flush();
        let lines = read_all_lines(&ws);
        assert_eq(lines.len(), 1, "one envelope line")?;
        assert_envelope(&lines[0], &c["expected"])
    });

    check(&mut failures, "E2E-ENV-2 [full]", || {
        let c = case(&f, "envelope", 1);
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        let fields = c["fields"].as_object().cloned().unwrap_or_default();
        logger.warn(c["component"].as_str().unwrap(), c["message"].as_str().unwrap(), Some(fields));
        logger.flush();
        let lines = read_all_lines(&ws);
        assert_eq(lines.len(), 1, "one envelope line")?;
        assert_envelope(&lines[0], &c["expected"])?;
        assert_eq(
            lines[0]["fields"]["nested"].clone(),
            serde_json::json!({"region": "cn-east", "attempts": 3}),
            "nested fields preserved",
        )?;
        assert_true(
            matches_timestamp(lines[0]["timestamp"].as_str().unwrap_or("")),
            "timestamp pattern",
        )
    });

    // ----------------------------------------------------------------- E2
    check(&mut failures, "E2E-LVL-1 [core]", || {
        let c = case(&f, "level-gate", 0);
        let ws = workspace();
        with_env(&[("KYLIN_LOG_LEVEL", Some("info"))], || {
            let logger = init(InitOptions {
                service: SERVICE.to_string(),
                dest: Some("file".to_string()),
                log_dir: Some(ws.clone()),
                test_mode: Some(false),
                ..Default::default()
            });
            for call in c["calls"].as_array().unwrap() {
                logger.log(
                    call["level"].as_str().unwrap(),
                    call["component"].as_str().unwrap(),
                    call["message"].as_str().unwrap(),
                    None,
                );
            }
            logger.flush();
            let lines = read_all_lines(&ws);
            for call in c["calls"].as_array().unwrap() {
                let msg = call["message"].as_str().unwrap();
                let present = lines.iter().any(|l| l["message"].as_str() == Some(msg));
                let emitted = call["emitted"].as_bool().unwrap();
                assert_eq(present, emitted, format!("{msg} emitted={emitted}"))?;
            }
            Ok(())
        })
    });

    check(&mut failures, "E2E-LVL-2 [full]", || {
        let c = case(&f, "level-gate", 1);
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            level: Some("warn".to_string()),
        });
        let calls = c["calls"].as_array().unwrap();
        logger.debug(calls[0]["component"].as_str().unwrap(), calls[0]["message"].as_str().unwrap(), None);
        logger.flush();
        assert_eq(read_all_lines(&ws).len(), 0, "debug dropped under warn gate")?;
        logger.set_level("debug");
        logger.debug(calls[0]["component"].as_str().unwrap(), calls[0]["message"].as_str().unwrap(), None);
        logger.trace(calls[1]["component"].as_str().unwrap(), calls[1]["message"].as_str().unwrap(), None);
        logger.flush();
        let lines = read_all_lines(&ws);
        let m0 = calls[0]["message"].as_str().unwrap();
        let m1 = calls[1]["message"].as_str().unwrap();
        assert_true(lines.iter().any(|l| l["message"].as_str() == Some(m0)), "debug emitted after set_level")?;
        assert_true(!lines.iter().any(|l| l["message"].as_str() == Some(m1)), "trace still dropped")
    });

    check(&mut failures, "E2E-LVL-3 [full]", || {
        let c = case(&f, "level-gate", 2);
        let mapped = kylinlogger::level_gate::map_native(c["unknown_level"].as_str().unwrap());
        assert_eq(mapped, c["expect_maps_to"].as_str().unwrap(), "map_native")?;
        assert_true(
            f["envelope_levels"].as_array().unwrap().iter().any(|l| l.as_str() == Some(mapped)),
            "no invented level",
        )
    });

    // ----------------------------------------------------------------- E3
    check(&mut failures, "E2E-TRC-1 [core]", || {
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        let tid = "a".repeat(32);
        logger.with_trace(&tid, None, || logger.info("app", "inside", None));
        logger.info("app", "outside", None);
        logger.flush();
        let lines = read_all_lines(&ws);
        let inside = lines.iter().find(|l| l["message"] == "inside").ok_or("inside line present")?;
        let outside = lines.iter().find(|l| l["message"] == "outside").ok_or("outside line present")?;
        assert_eq(inside["trace_id"].clone(), Value::String(tid.clone()), "inside trace_id")?;
        assert_eq(inside["span_id"].clone(), Value::Null, "inside span_id")?;
        assert_eq(outside["trace_id"].clone(), Value::Null, "outside trace_id")?;
        assert_eq(outside["span_id"].clone(), Value::Null, "outside span_id")
    });

    check(&mut failures, "E2E-TRC-2 [full]", || {
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        assert_eq(
            kylinlogger::trace_context::propagation_header(),
            "X-Trace-Id",
            "single-sourced header name",
        )?;
        let tid = "b".repeat(32);
        let span = "c".repeat(16);
        logger.with_trace(&tid, Some(&span), || logger.info("server", "handled request", None));
        logger.flush();
        let line = read_all_lines(&ws)
            .iter()
            .find(|l| l["message"] == "handled request")
            .ok_or("server line present")?
            .clone();
        assert_eq(line["trace_id"].clone(), Value::String(tid), "server trace_id")?;
        assert_eq(line["span_id"].clone(), Value::String(span), "server span_id")
    });

    check(&mut failures, "E2E-TRC-3 [full]", || {
        let c = case(&f, "trace-context", 1);
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        let tid = "d".repeat(32);
        let child_span = c["child_span_id"].as_str().unwrap();
        logger.with_trace(&tid, None, || {
            logger.with_trace(&tid, Some(child_span), || logger.info("app", "nested", None));
        });
        logger.flush();
        let line = read_all_lines(&ws)
            .iter()
            .find(|l| l["message"] == "nested")
            .ok_or("nested line present")?
            .clone();
        assert_eq(line["trace_id"].clone(), Value::String(tid), "nested trace_id")?;
        assert_eq(line["span_id"].clone(), Value::String(child_span.to_string()), "nested span_id")
    });

    // ----------------------------------------------------------------- E4
    check(&mut failures, "E2E-DEV-1 [core]", || {
        let ws = workspace();
        let config_dir = ws.join("config");
        let probe = |_n: usize| -> Result<String, String> {
            let out = spawn_child("device_probe", &[("KYLIN_CONFIG_DIR", Some(config_dir.to_str().unwrap()))])?;
            let stdout = String::from_utf8_lossy(&out.stdout).into_owned();
            let re = "DEVICE:";
            let idx = stdout.find(re).ok_or("device probe output")?;
            Ok(stdout[idx + re.len()..].trim().to_string())
        };
        let id1 = probe(1)?;
        let id2 = probe(2)?;
        assert_true(matches_device_id(&id1), "device_id pattern")?;
        assert_eq(id2, id1, "same persisted device_id across processes")
    });

    check(&mut failures, "E2E-DEV-2 [full]", || {
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        logger.info("app", "hello", None);
        logger.flush();
        let line = read_all_lines(&ws).into_iter().next().ok_or("line present")?;
        assert_true(
            matches_device_id(line["device_id"].as_str().unwrap_or("")),
            "device_id pattern",
        )?;
        let host = env::var("COMPUTERNAME")
            .or_else(|_| env::var("HOSTNAME"))
            .unwrap_or_default();
        // HOSTNAME is a *shell* variable that is not exported on macOS and on
        // most non-bash shells, so this resolves to "" and every string
        // contains "" — an unguarded check reports a false leak. Assert only
        // when the machine name is actually known.
        if host.is_empty() {
            return Ok(());
        }
        no_raw(&line.to_string(), &[host.as_str()], "device-id")
    });

    // ----------------------------------------------------------------- E5
    check(&mut failures, "E2E-RED-1 [core]", || {
        let c = case(&f, "redaction", 0);
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        let fields = c["fields"].as_object().cloned().unwrap_or_default();
        logger.info(c["component"].as_str().unwrap(), c["message"].as_str().unwrap(), Some(fields));
        logger.flush();
        let lines = read_all_lines(&ws);
        assert_eq(lines.len(), 1, "one line")?;
        assert_envelope(&lines[0], &c["expected"])?;
        let forbidden: Vec<&str> = c["forbidden_raw_values"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap())
            .collect();
        no_raw(&lines[0].to_string(), &forbidden, "redaction")
    });

    check(&mut failures, "E2E-RED-2 [core]", || {
        let c = case(&f, "redaction", 1);
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        let fields = c["fields"].as_object().cloned().unwrap_or_default();
        logger.error(c["component"].as_str().unwrap(), c["message"].as_str().unwrap(), Some(fields));
        logger.flush();
        let text: Vec<String> = read_all_lines(&ws).iter().map(|l| l.to_string()).collect();
        let joined = text.join("\n");
        let forbidden: Vec<&str> = c["forbidden_raw_values"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap())
            .collect();
        no_raw(&joined, &forbidden, "no-leak")
    });

    check(&mut failures, "E2E-RED-3 [full]", || {
        let c = case(&f, "redaction", 2);
        let ws = workspace();
        with_env(
            &[("KYLINMASK_DIR", None), ("KYLINMASK_PROFILE", None)],
            || {
                let logger = init(InitOptions {
                    service: SERVICE.to_string(),
                    dest: Some("file".to_string()),
                    log_dir: Some(ws.clone()),
                    test_mode: Some(false),
                    ..Default::default()
                });
                let fields = c["fields"].as_object().cloned().unwrap_or_default();
                logger.info(c["component"].as_str().unwrap(), c["message"].as_str().unwrap(), Some(fields));
                logger.flush();
                let lines = read_all_lines(&ws);
                let text: Vec<String> = lines.iter().map(|l| l.to_string()).collect();
                no_raw(&text.join("\n"), &["raw-secret-xyz"], "fail-closed")?;
                for l in &lines {
                    if let Some(tok) = l["fields"]["token"].as_str() {
                        assert_eq(tok, "***", "fail-closed placeholder")?;
                    }
                }
                Ok(())
            },
        )
    });

    // ----------------------------------------------------------------- E10
    check(&mut failures, "E2E-QUE-1 [core]", || {
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        let burst = 200;
        let t0 = SystemTime::now();
        for i in 0..burst {
            logger.info("app", &format!("burst-{i}"), None);
        }
        let elapsed_ms = t0.elapsed().unwrap_or_default().as_millis();
        assert_true(elapsed_ms < 2000, "enqueue never blocks")?;
        logger.flush();
        let stats = logger.queue_stats();
        let lines = read_all_lines(&ws);
        assert_eq(
            lines.len(),
            burst - stats.dropped as usize,
            "oldest dropped counted",
        )?;
        assert_eq(stats.dropped, stats.overflow_count, "dropped == overflow_count")
    });

    check(&mut failures, "E2E-QUE-2 [full]", || {
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        for i in 0..25 {
            logger.info("app", &format!("flush-{i}"), None);
        }
        logger.flush();
        assert_eq(read_all_lines(&ws).len(), 25, "all flushed lines reached destination")
    });

    // ----------------------------------------------------------------- E6
    check(&mut failures, "E2E-ROT-1 [core]", || {
        let c = case(&f, "destinations-rotation", 0);
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some(c["dest"].as_str().unwrap().to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        for i in 0..20 {
            logger.info("app", &format!("rot-{i}"), None);
        }
        logger.flush();
        let keep = c["keep"].as_u64().unwrap() as usize;
        let files: Vec<String> = std::fs::read_dir(&ws)
            .map(|rd| {
                rd.flatten()
                    .map(|e| e.file_name().to_string_lossy().into_owned())
                    .filter(|n| is_log_file(n))
                    .collect()
            })
            .unwrap_or_default();
        assert_true(!files.is_empty(), "daily log file created")?;
        assert_true(files.len() <= keep, format!("keep <= {keep}"))?;
        assert_true(read_all_lines(&ws).len() >= 20, "all 20 lines landed")
    });

    check(&mut failures, "E2E-ROT-2 [full]", || {
        let ws = workspace();
        let custom = ws.join("custom-logs");
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(custom.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        logger.info("app", "custom dir", None);
        logger.flush();
        let today = kylinlogger::envelope::iso_date(SystemTime::now());
        assert_true(
            custom.join(format!("{SERVICE}-{today}.log")).exists(),
            "override dir used",
        )
    });

    // ----------------------------------------------------------------- E7
    check(&mut failures, "E2E-CTN-1 [core]", || {
        let ws = workspace();
        let out = spawn_child(
            "ctn_console",
            &[("KYLIN_CONTAINER", Some("1")), ("KYLIN_CTN_DIR", Some(ws.to_str().unwrap()))],
        )?;
        let stdout = String::from_utf8_lossy(&out.stdout).into_owned();
        let envelope: Vec<Value> = stdout
            .lines()
            .filter_map(|l| serde_json::from_str::<Value>(l).ok())
            .filter(|v| v["message"] == "container line")
            .collect();
        assert_true(!envelope.is_empty(), "envelope line on stdout")?;
        let has_log = std::fs::read_dir(&ws)
            .map(|rd| rd.flatten().any(|e| is_log_file(&e.file_name().to_string_lossy())))
            .unwrap_or(false);
        assert_true(!has_log, "no log file created in container")
    });

    check(&mut failures, "E2E-CTN-2 [full]", || {
        let ws = workspace();
        let out = spawn_child(
            "ctn_fallback",
            &[
                ("KYLIN_CONTAINER", Some("1")),
                ("KYLIN_LOG_DEST", Some("file")),
                ("KYLIN_CTN_DIR", Some(ws.to_str().unwrap())),
            ],
        )?;
        let stdout = String::from_utf8_lossy(&out.stdout).into_owned();
        let envelope: Vec<Value> = stdout
            .lines()
            .filter_map(|l| serde_json::from_str::<Value>(l).ok())
            .filter(|v| v["message"] == "fallback line")
            .collect();
        assert_true(!envelope.is_empty(), "record not lost — console fallback")
    });

    // ----------------------------------------------------------------- E8
    check(&mut failures, "E2E-TST-1 [core]", || {
        let ws = workspace();
        let run_id = format!("tst-{}", std::process::id());
        let real_dir = ws.join("real-dir");
        let run_root = env::temp_dir().join("kylinlogger").join(&run_id);
        let _ = std::fs::remove_dir_all(&run_root);
        with_env(
            &[
                ("KYLIN_TEST_MODE", Some("1")),
                ("KYLIN_TEST_RUN_ID", Some(&run_id)),
            ],
            || {
                let logger = init(InitOptions {
                    service: SERVICE.to_string(),
                    dest: Some("file".to_string()),
                    log_dir: Some(real_dir.clone()),
                    test_mode: Some(true),
                    ..Default::default()
                });
                logger.info("app", "test mode line", None);
                logger.flush();
                Ok(())
            },
        )?;
        assert_true(!real_dir.exists(), "real log dir untouched")?;
        assert_true(run_root.exists(), "temp run dir exists under {temp}/kylinlogger/")
    });

    check(&mut failures, "E2E-TST-2 [full]", || {
        let c = case(&f, "test-mode", 1);
        let run_id = format!("tst-{}", std::process::id());
        let run_root = env::temp_dir().join("kylinlogger").join(&run_id);
        let _ = std::fs::remove_dir_all(&run_root);
        with_env(
            &[
                ("KYLIN_TEST_MODE", Some("1")),
                ("KYLIN_TEST_RUN_ID", Some(&run_id)),
            ],
            || {
                let logger = init(InitOptions {
                    service: SERVICE.to_string(),
                    dest: Some("file".to_string()),
                    test_mode: Some(true),
                    ..Default::default()
                });
                let fields = c["fields"].as_object().cloned().unwrap_or_default();
                logger.info("app", "masked in test", Some(fields));
                logger.flush();
                Ok(())
            },
        )?;
        let text: Vec<String> = read_all_lines(&run_root).iter().map(|l| l.to_string()).collect();
        no_raw(&text.join("\n"), &["test-secret-1", "13800000000"], "test-mode redaction")
    });

    // ----------------------------------------------------------------- E11
    check(&mut failures, "E2E-BST-1 [core]", || {
        let ws = workspace();
        let logger = init(InitOptions {
            service: SERVICE.to_string(),
            dest: Some("file".to_string()),
            log_dir: Some(ws.clone()),
            test_mode: Some(false),
            ..Default::default()
        });
        // exactly the app's pre-existing statements — only init changed (ACR-9)
        logger.info("app", "user updated", None);
        let mut fields = serde_json::Map::new();
        fields.insert("code".to_string(), serde_json::json!(500));
        logger.error("app", "boom", Some(fields));
        logger.flush();
        let lines = read_all_lines(&ws);
        assert_eq(lines.len(), 2, "two lines")?;
        assert_eq(lines[0]["message"].clone(), Value::String("user updated".into()), "line 0 message")?;
        assert_eq(lines[1]["message"].clone(), Value::String("boom".into()), "line 1 message")?;
        assert_eq(lines[1]["fields"]["code"].clone(), serde_json::json!(500), "fields.code")?;
        for l in &lines {
            for field in ENVELOPE_FIELDS {
                assert_true(l.get(field).is_some(), format!("line has field {field}"))?;
            }
        }
        Ok(())
    });

    check(&mut failures, "E2E-BST-2 [full]", || {
        let run_id = format!("tst-{}", std::process::id());
        let run_root = env::temp_dir().join("kylinlogger").join(&run_id);
        let _ = std::fs::remove_dir_all(&run_root);
        with_env(
            &[
                ("KYLIN_TEST_MODE", Some("1")),
                ("KYLIN_TEST_RUN_ID", Some(&run_id)),
                ("KYLIN_LOG_LEVEL", None),
                ("KYLIN_LOG_DEST", None),
            ],
            || {
                let logger = init(InitOptions {
                    service: SERVICE.to_string(),
                    ..Default::default()
                });
                logger.info("app", "defaults work", None);
                logger.debug("app", "dropped at info gate", None);
                logger.flush();
                Ok(())
            },
        )?;
        let lines = read_all_lines(&run_root);
        let hit = lines
            .iter()
            .find(|l| l["message"] == "defaults work")
            .ok_or("default init logs via env-derived dest")?;
        assert_eq(hit["level"].clone(), Value::String("INFO".into()), "default level = info")?;
        assert_true(
            !lines.iter().any(|l| l["message"] == "dropped at info gate"),
            "info gate default",
        )
    });

    check(&mut failures, "E2E-BST-3 [full]", || {
        // one-way dependency: KylinLogger imports KylinMask; no reverse import.
        let km_root = env::var("KYLINMASK_DIR").map_err(|_| "KYLINMASK_DIR unset".to_string())?;
        let root = PathBuf::from(km_root);
        let skip = ["target", "node_modules", ".git"];
        let mut scanned = 0usize;
        let mut stack = vec![root];
        while let Some(d) = stack.pop() {
            if scanned > 300 {
                break;
            }
            let Ok(rd) = std::fs::read_dir(&d) else { continue };
            for e in rd.flatten() {
                let p = e.path();
                let name = e.file_name().to_string_lossy().into_owned();
                if p.is_dir() {
                    if skip.contains(&name.as_str()) {
                        continue;
                    }
                    stack.push(p);
                } else if name.ends_with(".rs")
                    || name.ends_with(".toml")
                    || name.ends_with(".go")
                    || name.ends_with(".py")
                    || name.ends_with(".ts")
                    || name.ends_with(".js")
                    || name.ends_with(".json")
                {
                    if let Ok(text) = std::fs::read_to_string(&p) {
                        if text.to_lowercase().contains("kylinlogger") {
                            return Err(format!("reverse import in {p:?}"));
                        }
                        scanned += 1;
                    }
                }
            }
        }
        assert_true(scanned > 0, "KylinMask sources scanned")
    });

    // -----------------------------------------------------------------
    println!();
    if failures.is_empty() {
        println!("RUST CONFORMANCE: ALL GREEN");
        0
    } else {
        println!("RUST CONFORMANCE: {} FAILED", failures.len());
        for f in &failures {
            println!("  - {f}");
        }
        1
    }
}

fn main() {
    if let Ok(mode) = env::var("KYLIN_CONFORM_CHILD") {
        child_main(&mode);
        return;
    }
    let code = run_suite();
    std::process::exit(code);
}
