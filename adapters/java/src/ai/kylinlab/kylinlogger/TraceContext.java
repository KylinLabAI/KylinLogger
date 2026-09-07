package ai.kylinlab.kylinlogger;

import java.util.ArrayDeque;

/**
 * trace-context — trace_id/span_id binding via thread-local carrier +
 * X-Trace-Id (ACR-3). Port of the Rust adapter's {@code trace_context.rs}.
 */
public final class TraceContext {

    /** The single-sourced propagation header name. */
    public static final String PROPAGATION_HEADER = "X-Trace-Id";

    private static final ThreadLocal<ArrayDeque<TraceCtx>> CTX =
            ThreadLocal.withInitial(ArrayDeque::new);

    private TraceContext() {
    }

    /** Current trace context. */
    public static final class TraceCtx {
        public final String traceId;
        /** Nullable. */
        public final String spanId;

        TraceCtx(String traceId, String spanId) {
            this.traceId = traceId;
            this.spanId = spanId;
        }
    }

    /**
     * Run {@code f} with trace_id/span_id bound for the duration of the call.
     * Thread-local carrier: nested calls stack; propagation across async
     * boundaries is the app's responsibility (same default as tracing spans).
     */
    public static void withTrace(String traceId, String spanId, Runnable f) {
        ArrayDeque<TraceCtx> stack = CTX.get();
        stack.push(new TraceCtx(traceId, spanId));
        try {
            f.run();
        } finally {
            stack.pop();
            if (stack.isEmpty()) {
                CTX.remove();
            }
        }
    }

    /** Current trace context, or null when no context is active. */
    public static TraceCtx current() {
        return CTX.get().peek();
    }

    /** The single-sourced propagation header name. */
    public static String propagationHeader() {
        return PROPAGATION_HEADER;
    }
}
