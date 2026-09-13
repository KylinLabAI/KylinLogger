// redaction-sink — delegates masking of the final envelope to KylinMask
// `logger-v1` (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no
// raw fallback exist here: the profile (incl. key_denylist) is read from the
// KylinMask binary package (`KYLINMASK_DIR` — the vendored package pulled
// from KylinArtifacts, or a dev override), and the engine is the published
// cdylib dlopened at runtime over the stable C ABI (policy: consume
// libraries, never source). Fail-closed: on any engine/parse error the caller
// writes a safe `***` placeholder — never the raw envelope.

import Foundation

// MARK: - C ABI (core/include/kylinmask.h — the stable cross-language ABI)

/// Opaque native engine handle.
private typealias KmEngineHandle = UnsafeMutableRawPointer

/// `kylinmask_create(const char*) -> KylinMaskEngine*`
private typealias KmCreateFn = @convention(c) (UnsafePointer<CChar>?) -> KmEngineHandle?
/// `kylinmask_mask_json(KylinMaskEngine*, const char*) -> char*`
private typealias KmMaskJsonFn = @convention(c) (KmEngineHandle, UnsafePointer<CChar>) -> UnsafeMutablePointer<CChar>?
/// `kylinmask_free_string(char*) -> void`
private typealias KmFreeStrFn = @convention(c) (UnsafeMutablePointer<CChar>?) -> Void
/// `kylinmask_destroy(KylinMaskEngine*) -> void`
private typealias KmDestroyFn = @convention(c) (KmEngineHandle?) -> Void

/// Native lib candidates inside a package root (Rust cdylib naming:
/// `lib`-prefixed on Unix/macOS, unprefixed on Windows).
private let kmLibNames = ["libkylinmask.dylib", "libkylinmask.so", "kylinmask.dll", "libkylinmask.dll"]

// MARK: - Native library (dlopen)

/// The dlopened KylinMask cdylib plus the C symbols used by the sink. One
/// instance per process is enough; engines are cheap and the logger-v1
/// profile compiles no regex. Kept alive for process lifetime (matches the
/// dlopen semantics of the other language bindings).
private final class KmNative {
    static let shared: KmNative? = KmNative.load()

    let handle: UnsafeMutableRawPointer
    fileprivate let create: KmCreateFn
    fileprivate let maskJson: KmMaskJsonFn
    fileprivate let freeStr: KmFreeStrFn
    fileprivate let destroy: KmDestroyFn

    fileprivate init?(handle: UnsafeMutableRawPointer,
                  create: KmCreateFn,
                  maskJson: KmMaskJsonFn,
                  freeStr: KmFreeStrFn,
                  destroy: KmDestroyFn) {
        self.handle = handle
        self.create = create
        self.maskJson = maskJson
        self.freeStr = freeStr
        self.destroy = destroy
    }

    /// Resolve the packaged native lib: explicit `KYLINMASK_LIB` wins, else
    /// `<KYLINMASK_DIR>/lib/<name>`. Returns nil when no package is present —
    /// the sink then stays fail-closed (never a raw passthrough).
    private static func resolveLibPath() -> String? {
        if let lib = envVar("KYLINMASK_LIB"), !lib.trimmingCharacters(in: .whitespaces).isEmpty,
           FileManager.default.fileExists(atPath: lib) {
            return lib
        }
        guard let dir = envVar("KYLINMASK_DIR"), !dir.trimmingCharacters(in: .whitespaces).isEmpty else {
            return nil
        }
        for name in kmLibNames {
            let candidate = URL(fileURLWithPath: dir).appendingPathComponent("lib").appendingPathComponent(name).path
            if FileManager.default.fileExists(atPath: candidate) {
                return candidate
            }
        }
        return nil
    }

    private static func load() -> KmNative? {
        guard let path = resolveLibPath() else { return nil }
        // RTLD_LOCAL keeps the cdylib's symbols out of the global namespace.
        guard let handle = dlopen(path, RTLD_LOCAL | RTLD_NOW) else { return nil }
        func sym<T>(_ name: String, _ type: T.Type) -> T? {
            guard let raw = dlsym(handle, name) else { return nil }
            return unsafeBitCast(raw, to: type)
        }
        guard let create = sym("kylinmask_create", KmCreateFn.self),
              let maskJson = sym("kylinmask_mask_json", KmMaskJsonFn.self),
              let freeStr = sym("kylinmask_free_string", KmFreeStrFn.self),
              let destroy = sym("kylinmask_destroy", KmDestroyFn.self) else {
            dlclose(handle)
            return nil
        }
        return KmNative(handle: handle, create: create, maskJson: maskJson,
                        freeStr: freeStr, destroy: destroy)
    }

    func createEngine(jsonConfig: String) -> KmEngineHandle? {
        jsonConfig.withCString { create($0) }
    }

    /// Structured (key-based) masking of a JSON string. Nil when the engine
    /// has no structured config (unsupported) or the input is invalid JSON.
    func maskJSON(handle: KmEngineHandle, json: String) -> String? {
        guard let out = json.withCString({ maskJson(handle, $0) }) else { return nil }
        defer { freeStr(out) }
        return String(cString: out)
    }

    deinit {
        // Destroying every engine happens via Engine.deinit; the library stays
        // mapped for process lifetime. Do not dlclose — Swift's runtime has
        // already handed out @convention(c) trampolines into it.
    }
}

// MARK: - Engine

/// A KylinMask engine created from the logger-v1 profile. Owns the opaque
/// native handle and destroys it on release.
final class Engine {
    private let handle: KmEngineHandle
    private let native: KmNative

    fileprivate init?(jsonConfig: String) {
        guard let native = KmNative.shared, let handle = native.createEngine(jsonConfig: jsonConfig) else {
            return nil
        }
        self.native = native
        self.handle = handle
        // Structured config required (mirrors the Rust `has_structured` gate):
        // `kylinmask_mask_json` returns nil when the engine has no structured
        // config. Discard engines that cannot serve the logger-v1 contract.
        if native.maskJSON(handle: handle, json: "{}") == nil {
            native.destroy(handle)
            return nil
        }
    }

    func maskJSON(_ json: String) throws -> String {
        guard let out = native.maskJSON(handle: handle, json: json) else {
            throw NSError(domain: "KylinMask", code: 1,
                          userInfo: [NSLocalizedDescriptionKey: "mask_json unsupported or invalid JSON"])
        }
        return out
    }

    deinit {
        native.destroy(handle)
    }
}

// MARK: - Profile + redactor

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
        if let engine = Engine(jsonConfig: text) {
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
