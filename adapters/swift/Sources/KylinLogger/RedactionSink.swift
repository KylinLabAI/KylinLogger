// redaction-sink — delegates masking of the final envelope to KylinMask
// `logger-v1` (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no
// raw fallback exist here: the profile (incl. key_denylist) is read from the
// KylinMask checkout (`KYLINMASK_DIR`), and the engine is KylinMask's own Swift
// wrapper (`KylinMask.Engine`, a thin glue over the C-FFI core). Fail-closed:
// on any engine/parse error the caller writes a safe `***` placeholder — never
// the raw envelope.

import Foundation
import KylinMask

/// Candidate logger-v1 profile locations, in priority order. The deny-list
/// lives in the KylinMask package, never here (AGENTS.md core-module rule).
func profileCandidates() -> [URL] {
    var out: [URL] = []
    if let dir = envVar("KYLINMASK_DIR"), !dir.trimmingCharacters(in: .whitespaces).isEmpty {
        out.append(URL(fileURLWithPath: dir)
            .appendingPathComponent("configs").appendingPathComponent("profiles")
            .appendingPathComponent("logger-v1.json"))
    }
    if let p = envVar("KYLINMASK_PROFILE"), !p.trimmingCharacters(in: .whitespaces).isEmpty {
        out.append(URL(fileURLWithPath: p))
    }
    return out
}

/// Build a KylinMask engine from the first readable logger-v1 profile.
/// Returns nil when unavailable OR the profile lacks a structured config —
/// both cases are fail-closed (never a raw passthrough via `maskJSON`).
func loadEngine() -> Engine? {
    for p in profileCandidates() {
        guard let text = try? String(contentsOf: p, encoding: .utf8) else { continue }
        guard let engine = try? Engine(configJSON: text) else { continue }
        // Structured config required (mirrors the Rust `has_structured` gate):
        // `maskJSON` throws when the engine has no structured config, so a
        // probe mask of a minimal JSON object decides usability.
        if (try? engine.maskJSON("{}")) != nil {
            return engine
        }
    }
    return nil
}

/// Owns the resolved masking engine for one Logger instance. Resolved at
/// init time so each Logger honors the env state it was created under
/// (deterministic for tests, cheap: the logger-v1 profile compiles no regex).
public final class Redactor {
    private let engine: Engine?

    public init() {
        self.engine = loadEngine()
    }

    /// Whether a usable structured engine is present.
    public var available: Bool { engine != nil }

    /// Mask the whole envelope (fixed fields + nested fields) via KylinMask
    /// `logger-v1`. Returns nil on any engine/parse error — the caller writes
    /// the fail-closed placeholder, never the raw envelope.
    public func mask(_ env: Envelope) -> Envelope? {
        guard let engine = engine else { return nil }
        guard let data = try? JSONSerialization.data(
                withJSONObject: envelopeToJSONObject(env), options: [.sortedKeys]),
              let json = String(data: data, encoding: .utf8) else { return nil }
        guard let masked = try? engine.maskJSON(json) else { return nil }
        return parseEnvelope(from: masked)
    }
}

/// Fail-closed placeholder (ACR-5/SC8): every sensitive surface replaced with
/// `***`, never raw.
public func failClosed(_ env: Envelope) -> Envelope {
    var fields: [String: Any] = [:]
    for k in env.fields.keys {
        fields[k] = "***"
    }
    return Envelope(
        timestamp: env.timestamp, level: env.level, service: env.service,
        traceId: env.traceId, spanId: env.spanId, deviceId: env.deviceId,
        logger: env.logger, message: "***", fields: fields)
}
