// adapter — public API surface of the KylinLogger Swift adapter.
//
// One-line adoption: `makeLogger` returns a `Logger` whose log statements are
// identical to the wrapped native logger's, so existing app calls keep working
// unchanged (ACR-9). The pipeline is:
//
//   gate -> envelope -> async-queue -> redaction-sink -> destinations
//
// Every failure on the log path is fail-closed: a safe placeholder (`***`) or
// a drop — never raw sensitive data, never a crash.

import Foundation

#if canImport(Darwin)
import Darwin
#elseif canImport(Glibc)
import Glibc
#endif

// ---------------------------------------------------------------------------
// Environment access
//
// `ProcessInfo.processInfo.environment` is a snapshot and may NOT reflect
// `setenv` changes made at runtime (tests/CI flip env vars between runs).
// The adapter reads the live environment through `getenv` so every init call
// honors the env state it was created under (deterministic, like Rust's
// `std::env::var`).
// ---------------------------------------------------------------------------

/// Live environment lookup.
func envVar(_ name: String) -> String? {
    guard let raw = getenv(name) else { return nil }
    return String(cString: raw)
}

/// Detect container environments (contract §11). Env-driven; overridable.
public func detectContainer() -> Bool {
    if let v = envVar("KYLIN_CONTAINER") {
        let t = v.trimmingCharacters(in: .whitespaces).lowercased()
        return t == "1" || t == "true"
    }
    return envVar("KUBERNETES_SERVICE_HOST") != nil || envVar("DOCKER_CONTAINER") != nil
}

/// Bootstrap options (mirror of `adapters/ts/src/index.ts` `InitOptions`).
public struct InitOptions {
    /// Logical service name, cross-process constant (required).
    public var service: String
    /// Severity gate override ('trace'..'fatal'); default resolved from env.
    public var level: String?
    /// KYLIN_LOG_DEST override: 'file' | 'console' | comma-combined.
    public var dest: String?
    /// KYLIN_LOG_DIR override.
    public var logDir: URL?
    /// KYLIN_TEST_MODE override; test runs redirect to temp.
    public var testMode: Bool?

    public init(service: String = "", level: String? = nil, dest: String? = nil,
                logDir: URL? = nil, testMode: Bool? = nil) {
        self.service = service
        self.level = level
        self.dest = dest
        self.logDir = logDir
        self.testMode = testMode
    }
}

/// Shared runtime state for one Logger (and its children).
final class Inner {
    let service: String
    let gateLock = NSLock()
    var gate: String
    let queue: AsyncQueue

    init(service: String, gate: String, queue: AsyncQueue) {
        self.service = service
        self.gate = gate
        self.queue = queue
    }
}

/// The logger handle. Cheap to copy; `child` shares the same pipeline state.
public struct Logger {
    let state: Inner?
    let fixedComponent: String?

    init(state: Inner?, fixedComponent: String?) {
        self.state = state
        self.fixedComponent = fixedComponent
    }
}

func buildInner(_ opts: InitOptions) -> Inner {
    let trimmed = opts.service.trimmingCharacters(in: .whitespaces)
    let service = trimmed.isEmpty ? "unknown" : trimmed
    let testMode = opts.testMode ?? (envVar("KYLIN_TEST_MODE") == "1")
    let containerMode = detectContainer()
    let dest = opts.dest ?? envVar("KYLIN_LOG_DEST") ?? ""
    let logDir: URL?
    if let d = opts.logDir {
        logDir = d
    } else if let d = envVar("KYLIN_LOG_DIR"), !d.trimmingCharacters(in: .whitespaces).isEmpty {
        logDir = URL(fileURLWithPath: d)
    } else {
        logDir = nil
    }

    let destinations = Destinations(cfg: DestConfig(
        dest: dest, service: service, logDir: logDir,
        testMode: testMode, containerMode: containerMode,
        rotation: DEFAULT_ROTATION))

    // Redactor is resolved NOW: env state at init time decides fail-closed
    // behavior deterministically (no global cache -> tests can flip env).
    let redactor = Redactor()
    let queue = AsyncQueue(capacity: DEFAULT_CAPACITY) { env in
        let out = redactor.mask(env) ?? failClosed(env) // never the raw envelope
        destinations.write(out)
    }

    let effective = LevelGate.resolveEffective(
        envLevel: envVar("KYLIN_LOG_LEVEL"), explicit: opts.level)
    // Pre-load device_id + (no-op) trace context so init is cheap and the
    // first log call never blocks on identity resolution (ACR-4).
    _ = DeviceId.current()

    return Inner(service: service, gate: effective, queue: queue)
}

/// One-line bootstrap. Returns a Logger; init failure is non-fatal — the
/// caller gets a degraded Logger that silently drops (fail-closed, never raw,
/// never crashes; ACR-9).
public func makeLogger(_ opts: InitOptions) -> Logger {
    Logger(state: buildInner(opts), fixedComponent: nil)
}

extension Logger {
    private func emit(_ level: String, _ component: String, _ message: String, _ fields: [String: Any]?) {
        guard let state = state else { return } // degraded: silent-drop (fail-closed, never raw)
        let std = LevelGate.mapNative(level)
        state.gateLock.lock()
        let gate = state.gate
        state.gateLock.unlock()
        guard LevelGate.passes(std, gate) else { return } // silent drop below the gate
        let ctx = TraceContext.current()
        let comp = fixedComponent ?? component
        let env = assemble(AssembleInput(
            level: std, service: state.service, component: comp,
            message: message, fields: fields,
            traceId: ctx?.traceId, spanId: ctx?.spanId,
            deviceId: DeviceId.current()))
        state.queue.enqueue(env) // never blocks (ACR-8)
    }

    public func log(_ level: String, _ component: String, _ message: String, _ fields: [String: Any]? = nil) {
        emit(level, component, message, fields)
    }

    public func trace(_ component: String, _ message: String, _ fields: [String: Any]? = nil) {
        emit("trace", component, message, fields)
    }

    public func debug(_ component: String, _ message: String, _ fields: [String: Any]? = nil) {
        emit("debug", component, message, fields)
    }

    public func info(_ component: String, _ message: String, _ fields: [String: Any]? = nil) {
        emit("info", component, message, fields)
    }

    public func warn(_ component: String, _ message: String, _ fields: [String: Any]? = nil) {
        emit("warn", component, message, fields)
    }

    public func error(_ component: String, _ message: String, _ fields: [String: Any]? = nil) {
        emit("error", component, message, fields)
    }

    public func fatal(_ component: String, _ message: String, _ fields: [String: Any]? = nil) {
        emit("fatal", component, message, fields)
    }

    /// Run `body` with trace_id/span_id bound for the duration of the call
    /// (thread-local carrier; ACR-3).
    @discardableResult
    public func withTrace<T>(_ traceId: String, _ spanId: String?, _ body: () -> T) -> T {
        TraceContext.withTrace(traceId, spanId, body)
    }

    /// Child logger with a fixed component name (shares the pipeline state).
    public func child(_ component: String) -> Logger {
        Logger(state: state, fixedComponent: component)
    }

    public func setLevel(_ level: String) {
        guard let state = state else { return }
        let effective = LevelGate.resolveEffective(
            envLevel: envVar("KYLIN_LOG_LEVEL"), explicit: level)
        state.gateLock.lock()
        state.gate = effective
        state.gateLock.unlock()
    }

    /// Flush: wait until the queue is drained and the worker is idle.
    public func flush() {
        state?.queue.flush()
    }

    public func queueStats() -> QueueStats {
        state?.queue.stats() ?? QueueStats(pending: 0, dropped: 0, overflowCount: 0)
    }

    /// Current service name (never nil; defaults to "unknown").
    public var serviceName: String {
        state?.service ?? "unknown"
    }
}
