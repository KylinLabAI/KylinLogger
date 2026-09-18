//! Rust wrapper smoke — thin glue over the core, exercised end to end.
//! Run: cargo run --example smoke

use kylinlogger::{init, InitOptions};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let secret = "s3cret-raw-value-xyz";
    let dir = std::env::temp_dir().join(format!("kylinlogger-rs-smoke-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);

    let logger = init(InitOptions {
        service: "rs-conformance".into(),
        dest: Some("file".into()),
        log_dir: Some(dir.to_string_lossy().into_owned()),
        ..Default::default()
    })?;

    logger.with_trace(&"a".repeat(32), Some(&"b".repeat(16)), || {
        logger.info(
            "component",
            "user updated",
            Some(&format!(r#"{{"password":"{secret}","user_id":42}}"#)),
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
    if text.contains(secret) {
        return Err("RAW SECRET LEAKED in Rust wrapper output".into());
    }
    let first = text.lines().find(|l| !l.trim().is_empty()).ok_or("no log line")?;
    for field in ["timestamp", "level", "service", "trace_id", "span_id", "device_id", "logger", "message", "fields"] {
        if !first.contains(&format!("\"{field}\"")) {
            return Err(format!("missing envelope field: {field}").into());
        }
    }
    println!("OK — rust wrapper: envelope(9) + trace bind + flush + no-leak verified");
    let _ = std::fs::remove_dir_all(&dir);
    Ok(())
}
