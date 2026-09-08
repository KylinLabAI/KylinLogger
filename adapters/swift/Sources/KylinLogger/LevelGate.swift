// level-gate — six-tier severity vocabulary + per-environment gates (ACR-2).

/// Canonical six-tier vocabulary (contract §2.1), most-verbose first.
public enum LevelGate {
    public static let levels: [String] = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"]

    /// Native-level synonyms accepted by `mapNative`.
    private static let synonyms: [(String, String)] = [
        ("TRACE", "TRACE"),
        ("DBG", "DEBUG"),
        ("VERBOSE", "DEBUG"),
        ("NOTICE", "INFO"),
        ("ERR", "ERROR"),
        ("CRIT", "FATAL"),
    ]

    private static func rank(_ level: String) -> Int {
        levels.firstIndex { $0.caseInsensitiveCompare(level) == .orderedSame } ?? 2
    }

    /// Map a native level string to the nearest six-tier level; never invents a tier.
    public static func mapNative(_ native: String) -> String {
        let up = native.uppercased()
        if let exact = levels.first(where: { $0 == up }) {
            return exact
        }
        for (syn, std) in synonyms where up.contains(syn) {
            return std
        }
        if up.contains("DEBUG") || up.contains("VERBOSE") {
            return "DEBUG"
        }
        if up.contains("INFO") || up.contains("NOTICE") {
            return "INFO"
        }
        if up.contains("WARN") {
            return "WARN"
        }
        if up.contains("ERROR") || up.contains("ERR") {
            return "ERROR"
        }
        if up.contains("FATAL") || up.contains("CRIT") {
            return "FATAL"
        }
        return "INFO"
    }

    /// Level gate: does `level` pass the effective gate?
    public static func passes(_ level: String, _ effective: String) -> Bool {
        rank(level) >= rank(effective)
    }

    /// Per-environment default gate (dev=TRACE/DEBUG, test=DEBUG, prod=INFO).
    public static func envDefault(_ env: String?) -> String {
        switch env?.lowercased() {
        case "dev", "development": return "TRACE"
        case "test": return "DEBUG"
        default: return "INFO"
        }
    }

    /// Resolve effective gate: env > explicit > env-derived default.
    public static func resolveEffective(envLevel: String?, explicit: String?) -> String {
        if let v = envLevel {
            let t = v.trimmingCharacters(in: .whitespaces)
            if !t.isEmpty {
                return mapNative(t)
            }
        }
        if let v = explicit {
            let t = v.trimmingCharacters(in: .whitespaces)
            if !t.isEmpty {
                return mapNative(t)
            }
        }
        return envDefault(envVar("KYLIN_ENV"))
    }
}
