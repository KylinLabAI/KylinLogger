// kylinlogger — thin Swift wrapper over the KylinLogger core C ABI.
//
// Glue only (SSoT kylin-sdk-architecture.md §4): type conversion, handle
// lifecycle, error-code -> Swift error. No business logic lives here.
//
// The C ABI (kylinlogger.h) is exposed to Swift via the `KylinLoggerC` system
// library target (see `Sources/KylinLoggerC/module.modulemap` and
// `Package.swift`). Link the core library built from `core/` (or the pulled
// artifact).

import Foundation
import KylinLoggerC

public struct KylinLoggerError: Error, CustomStringConvertible {
    public let message: String
    public var description: String { "KylinLoggerError: \(message)" }
}

public struct InitOptions {
    public var service: String
    public var level: String?
    public var dest: String?
    public var logDir: String?
    public var testMode: Bool?

    public init(service: String, level: String? = nil, dest: String? = nil,
                logDir: String? = nil, testMode: Bool? = nil) {
        self.service = service
        self.level = level
        self.dest = dest
        self.logDir = logDir
        self.testMode = testMode
    }
}

public final class Logger {
    private var handle: OpaquePointer?

    init(handle: OpaquePointer) {
        self.handle = handle
    }

    public static func `init`(_ options: InitOptions) throws -> Logger {
        var dict: [String: Any] = ["service": options.service]
        if let v = options.level { dict["level"] = v }
        if let v = options.dest { dict["dest"] = v }
        if let v = options.logDir { dict["log_dir"] = v }
        if let v = options.testMode { dict["test_mode"] = v }
        let data = try JSONSerialization.data(withJSONObject: dict)
        let json = String(data: data, encoding: .utf8) ?? "{}"
        guard let h = json.withCString({ kylinlogger_create($0) }) else {
            throw KylinLoggerError(message: Logger.lastError())
        }
        return Logger(handle: h)
    }

    public func log(_ level: String, _ component: String, _ message: String, fields: [String: Any]? = nil) throws {
        let fieldsJson: String? = try fields.map { f in
            let d = try JSONSerialization.data(withJSONObject: f)
            return String(data: d, encoding: .utf8) ?? "{}"
        }
        let rc: Int32 = level.withCString { l in
            component.withCString { c in
                message.withCString { m in
                    if let fj = fieldsJson {
                        return fj.withCString { f in kylinlogger_log(handle, l, c, m, f) }
                    }
                    return kylinlogger_log(handle, l, c, m, nil)
                }
            }
        }
        try Logger.check(rc)
    }

    public func trace(_ c: String, _ m: String, _ f: [String: Any]? = nil) throws { try log("trace", c, m, fields: f) }
    public func debug(_ c: String, _ m: String, _ f: [String: Any]? = nil) throws { try log("debug", c, m, fields: f) }
    public func info(_ c: String, _ m: String, _ f: [String: Any]? = nil) throws { try log("info", c, m, fields: f) }
    public func warn(_ c: String, _ m: String, _ f: [String: Any]? = nil) throws { try log("warn", c, m, fields: f) }
    public func error(_ c: String, _ m: String, _ f: [String: Any]? = nil) throws { try log("error", c, m, fields: f) }
    public func fatal(_ c: String, _ m: String, _ f: [String: Any]? = nil) throws { try log("fatal", c, m, fields: f) }

    public func child(_ component: String) throws -> Logger {
        guard let h = component.withCString({ kylinlogger_child(handle, $0) }) else {
            throw KylinLoggerError(message: Logger.lastError())
        }
        return Logger(handle: h)
    }

    public func setLevel(_ level: String) throws {
        try Logger.check(level.withCString { kylinlogger_set_level(handle, $0) })
    }

    public func flush() throws {
        try Logger.check(kylinlogger_flush(handle))
    }

    public func queueDropped() -> UInt64 {
        kylinlogger_queue_dropped(handle)
    }

    /// Bind a trace context for the duration of `body` (thread-local push/pop).
    public func withTrace<T>(_ traceId: String, _ spanId: String? = nil, _ body: () throws -> T) throws -> T {
        let rc: Int32 = traceId.withCString { t in
            if let s = spanId {
                return s.withCString { kylinlogger_trace_push(t, $0) }
            }
            return kylinlogger_trace_push(t, nil)
        }
        try Logger.check(rc)
        defer { _ = kylinlogger_trace_pop() }
        return try body()
    }

    public func close() {
        if let h = handle {
            kylinlogger_destroy(h)
            handle = nil
        }
    }

    deinit { close() }

    private static func check(_ rc: Int32) throws {
        if rc != 0 {
            throw KylinLoggerError(message: lastError())
        }
    }

    private static func lastError() -> String {
        guard let p = kylinlogger_last_error_message() else {
            return "unknown error"
        }
        defer { kylinlogger_free_string(p) }
        return String(cString: p)
    }

    public static func coreVersion() -> String {
        String(cString: kylinlogger_version())
    }

    public static func propagationHeader() -> String {
        String(cString: kylinlogger_propagation_header())
    }
}
