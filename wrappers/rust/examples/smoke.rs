//! Rust wrapper smoke — thin glue over the core. Assertions are driven by the
//! shared conformance fixture (KYLIN_CONF_*, injected by `scripts/build.py test`).
//! Run: cargo run --example smoke

use kylinlogger::{init, InitOptions};

const FALLBACK_FIELDS: [&str; 9] = [
    "timestamp",
    "level",
    "service",
    "trace_id",
    "span_id",
    "device_id",
    "logger",
    "message",
    "fields",
];

fn conf() -> (String, Vec<String>, String, String, String) {
    let env = |k: &str, d: &str| std::env::var(k).unwrap_or_else(|_| d.to_string());
    let service = env("KYLIN_CONF_SERVICE", "rs-conformance");
    let fields = match std::env::var("KYLIN_CONF_FIELDS") {
        Ok(s) => s
            .split(',')
            .filter(|x| !x.is_empty())
            .map(String::from)
            .collect(),
        Err(_) => FALLBACK_FIELDS.iter().map(|s| s.to_string()).collect(),
    };
    let secret = env("KYLIN_CONF_SECRET", "s3cret-raw-value-xyz");
    let deny_key = env("KYLIN_CONF_DENY_KEY", "password");
    let mask = env("KYLIN_CONF_MASK", "***");
    (service, fields, secret, deny_key, mask)
}

fn has_hex16(line: &str, key: &str) -> bool {
    let needle = format!("\"{key}\":\"");
    if let Some(i) = line.find(&needle) {
        let start = i + needle.len(); // byte offset (consistent with as_bytes)
        let bytes = line.as_bytes();
        if start + 16 > bytes.len() {
            return false;
        }
        return bytes[start..start + 16]
            .iter()
            .all(|b| b.is_ascii_hexdigit());
    }
    false
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let (service, fields, secret, deny_key, mask) = conf();
    let dir = std::env::temp_dir().join(format!("kylinlogger-rs-smoke-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);

    let logger = init(InitOptions {
        service: service.clone(),
        dest: Some("file".into()),
        log_dir: Some(dir.to_string_lossy().into_owned()),
        ..Default::default()
    })?;

    logger.with_trace(&"a".repeat(32), Some(&"b".repeat(16)), || {
        logger.info(
            "component",
            "user updated",
            Some(&format!(r#"{{"{deny_key}":"{secret}","user_id":42}}"#)),
        )
    })??;
    let child = logger.child("scoped")?;
    child.warn("scoped", "from child", None)?;
    logger.flush()?;
    drop(child);

    let mut text = String::new();
    for entry in std::fs::read_dir(&dir)? {
        let p = entry?.path();
        if p.is_file() {
            text.push_str(&std::fs::read_to_string(&p)?);
        }
    }
    if text.contains(&secret) {
        return Err("RAW SECRET LEAKED in Rust wrapper output".into());
    }
    let first = text
        .lines()
        .find(|l| !l.trim().is_empty())
        .ok_or("no log line")?;
    for field in &fields {
        if !first.contains(&format!("\"{field}\"")) {
            return Err(format!("missing envelope field: {field}").into());
        }
    }
    if !first.contains(&format!("\"service\":\"{service}\"")) {
        return Err("service mismatch".into());
    }
    if !first.contains(&format!("\"trace_id\":\"{}\"", "a".repeat(32))) {
        return Err("trace_id not bound".into());
    }
    if !first.contains(&format!("\"span_id\":\"{}\"", "b".repeat(16))) {
        return Err("span_id not bound".into());
    }
    if !has_hex16(first, "device_id") {
        return Err("device_id not 16-hex".into());
    }
    if !first.contains(&format!("\"{deny_key}\":\"{mask}\"")) {
        return Err("deny-listed field not masked".into());
    }
    println!("OK — rust wrapper: envelope(9) + trace bind + flush + no-leak verified");
    let _ = std::fs::remove_dir_all(&dir);
    Ok(())
}
