//! level-gate — six-tier severity vocabulary + per-environment gates (ACR-2).

/// Canonical six-tier vocabulary (contract §2.1), most-verbose first.
pub const LEVELS: [&str; 6] = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"];

/// Native-level synonyms accepted by [`map_native`].
const SYNONYMS: [(&str, &str); 6] = [
    ("TRACE", "TRACE"),
    ("DBG", "DEBUG"),
    ("VERBOSE", "DEBUG"),
    ("NOTICE", "INFO"),
    ("ERR", "ERROR"),
    ("CRIT", "FATAL"),
];

fn rank(level: &str) -> usize {
    LEVELS.iter().position(|l| l.eq_ignore_ascii_case(level)).unwrap_or(2)
}

/// Map a native level string to the nearest six-tier level; never invents a tier.
pub fn map_native(native: &str) -> &'static str {
    let up = native.to_uppercase();
    if LEVELS.iter().any(|l| *l == up) {
        return LEVELS.iter().find(|l| **l == up).unwrap();
    }
    for (syn, std) in SYNONYMS {
        if up.contains(syn) {
            return std;
        }
    }
    if up.contains("DEBUG") || up.contains("VERBOSE") {
        return "DEBUG";
    }
    if up.contains("INFO") || up.contains("NOTICE") {
        return "INFO";
    }
    if up.contains("WARN") {
        return "WARN";
    }
    if up.contains("ERROR") || up.contains("ERR") {
        return "ERROR";
    }
    if up.contains("FATAL") || up.contains("CRIT") {
        return "FATAL";
    }
    "INFO"
}

/// Level gate: does `level` pass the effective gate?
pub fn passes(level: &str, effective: &str) -> bool {
    rank(level) >= rank(effective)
}

/// Per-environment default gate (dev=TRACE/DEBUG, test=DEBUG, prod=INFO).
pub fn env_default(env: Option<&str>) -> &'static str {
    match env.unwrap_or("").to_lowercase().as_str() {
        "dev" | "development" => "TRACE",
        "test" => "DEBUG",
        _ => "INFO",
    }
}

/// Resolve effective gate: env > explicit > env-derived default.
pub fn resolve_effective(env_level: Option<&str>, explicit: Option<&str>) -> &'static str {
    if let Some(v) = env_level {
        let v = v.trim();
        if !v.is_empty() {
            return map_native(v);
        }
    }
    if let Some(v) = explicit {
        let v = v.trim();
        if !v.is_empty() {
            return map_native(v);
        }
    }
    env_default(std::env::var("KYLIN_ENV").ok().as_deref())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_unknown_to_nearest() {
        assert_eq!(map_native("verbose"), "DEBUG");
        assert_eq!(map_native("notice"), "INFO");
        assert_eq!(map_native("crit"), "FATAL");
        assert_eq!(map_native("what?"), "INFO");
    }

    #[test]
    fn gate_ordering() {
        assert!(passes("INFO", "INFO"));
        assert!(passes("ERROR", "INFO"));
        assert!(!passes("DEBUG", "INFO"));
    }
}
