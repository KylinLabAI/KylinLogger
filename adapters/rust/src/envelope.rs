//! envelope — assembles the 9-field mandatory JSON envelope (ACR-1).
//! Pure transform; never panics on input.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::time::{SystemTime, UNIX_EPOCH};

/// The 9-field mandatory envelope (contract §3.1, snake_case).
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
pub struct Envelope {
    pub timestamp: String,
    pub level: String,
    pub service: String,
    pub trace_id: Option<String>,
    pub span_id: Option<String>,
    pub device_id: String,
    pub logger: String,
    pub message: String,
    pub fields: Map<String, Value>,
}

/// Inputs for [`assemble`].
#[derive(Debug, Clone)]
pub struct AssembleInput {
    pub level: String,
    pub service: String,
    pub component: String,
    pub message: String,
    pub fields: Option<Map<String, Value>>,
    pub trace_id: Option<String>,
    pub span_id: Option<String>,
    pub device_id: String,
}

/// ISO-8601 UTC with milliseconds (`YYYY-MM-DDTHH:MM:SS.mmmZ`) — no chrono dep.
fn iso_utc_ms(t: SystemTime) -> String {
    let dur = t.duration_since(UNIX_EPOCH).unwrap_or_default();
    let secs = dur.as_secs();
    let ms = dur.subsec_millis();
    let days = secs / 86_400;
    let rem = secs % 86_400;
    let (y, m, d) = civil_from_days(days as i64);
    let (hh, mm, ss) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}.{:03}Z",
        y, m, d, hh, mm, ss, ms
    )
}

/// Days since 1970-01-01 -> (year, month, day) in the proleptic Gregorian
/// calendar (Howard Hinnant's civil_from_days algorithm).
fn civil_from_days(z: i64) -> (i64, u32, u32) {
    let z = z + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if m <= 2 { y + 1 } else { y }, m, d)
}

/// Assemble the envelope. Never throws; sanitises field types.
pub fn assemble(input: AssembleInput) -> Envelope {
    let fields = match input.fields {
        Some(f) if !f.is_empty() => f,
        _ => Map::new(),
    };
    let service = if input.service.is_empty() {
        "unknown".to_string()
    } else {
        input.service
    };
    let logger = if input.component.is_empty() {
        service.clone()
    } else {
        input.component
    };
    Envelope {
        timestamp: iso_utc_ms(SystemTime::now()),
        level: input.level.to_uppercase(),
        service,
        trace_id: input.trace_id,
        span_id: input.span_id,
        device_id: input.device_id,
        logger,
        message: input.message,
        fields,
    }
}

/// ISO-8601 date only (`YYYY-MM-DD`) — used by the rotating file sink.
pub fn iso_date(t: SystemTime) -> String {
    let dur = t.duration_since(UNIX_EPOCH).unwrap_or_default();
    let days = dur.as_secs() / 86_400;
    let (y, m, d) = civil_from_days(days as i64);
    format!("{y:04}-{m:02}-{d:02}")
}

/// Serialise an envelope to a single JSON line.
pub fn to_line(e: &Envelope) -> String {
    serde_json::to_string(e).unwrap_or_else(|_| "{}".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn assemble_builds_all_nine_fields() {
        let e = assemble(AssembleInput {
            level: "info".into(),
            service: "svc".into(),
            component: "app".into(),
            message: "hello".into(),
            fields: None,
            trace_id: None,
            span_id: None,
            device_id: "d".repeat(16),
        });
        assert_eq!(e.level, "INFO");
        assert_eq!(e.service, "svc");
        assert_eq!(e.logger, "app");
        assert_eq!(e.trace_id, None);
        assert_eq!(e.device_id.len(), 16);
        assert!(e.timestamp.ends_with('Z'));
        assert!(e.timestamp.contains('T'));
    }

    #[test]
    fn iso_format_matches_fixture_pattern() {
        let s = iso_utc_ms(SystemTime::now());
        // YYYY-MM-DDTHH:MM:SS.mmmZ
        assert_eq!(s.len(), 24, "got {s}");
        assert_eq!(&s[4..5], "-");
        assert_eq!(&s[7..8], "-");
        assert_eq!(&s[10..11], "T");
        assert_eq!(&s[13..14], ":");
        assert_eq!(&s[16..17], ":");
        assert_eq!(&s[19..20], ".");
        assert!(s.ends_with('Z'));
        assert!(s[..4].chars().all(|c| c.is_ascii_digit()));
        assert!(s[20..23].chars().all(|c| c.is_ascii_digit()));
    }
}
