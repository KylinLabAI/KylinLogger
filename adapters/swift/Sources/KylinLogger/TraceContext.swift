// trace-context — trace_id/span_id binding via a thread-local carrier + X-Trace-Id (ACR-3).

import Foundation

/// Current trace context.
public struct TraceCtx {
    public let traceId: String
    public let spanId: String?

    public init(traceId: String, spanId: String?) {
        self.traceId = traceId
        self.spanId = spanId
    }
}

/// Thread-local carrier: `Thread.current.threadDictionary` (per-thread storage
/// available on both Darwin and Linux). Nested calls stack; propagation across
/// async boundaries is the app's responsibility (same default as `tracing` spans).
public enum TraceContext {
    /// The single-sourced propagation header name.
    public static let propagationHeader = "X-Trace-Id"

    private static let stackKey = "kylinlogger.trace.context"

    private static func stack() -> [TraceCtx] {
        Thread.current.threadDictionary[stackKey] as? [TraceCtx] ?? []
    }

    private static func setStack(_ s: [TraceCtx]) {
        Thread.current.threadDictionary[stackKey] = s
    }

    /// Current trace context, or nil when no context is active.
    public static func current() -> TraceCtx? {
        stack().last
    }

    /// Run `body` with trace_id/span_id bound for the duration of the call.
    /// The thread-local carrier is popped on return (RAII via `defer`), so a
    /// throw inside `body` still clears the carrier.
    @discardableResult
    public static func withTrace<T>(_ traceId: String, _ spanId: String?, _ body: () -> T) -> T {
        var s = stack()
        s.append(TraceCtx(traceId: traceId, spanId: spanId))
        setStack(s)
        defer {
            var s2 = stack()
            _ = s2.popLast()
            setStack(s2)
        }
        return body()
    }
}
