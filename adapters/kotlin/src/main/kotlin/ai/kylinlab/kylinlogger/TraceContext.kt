// trace-context — trace_id/span_id binding via thread-local carrier + X-Trace-Id (ACR-3).

package ai.kylinlab.kylinlogger

object TraceContext {

    /** The single-sourced propagation header name. */
    const val PROPAGATION_HEADER: String = "X-Trace-Id"

    data class TraceCtx(val traceId: String, val spanId: String?)

    private val CTX: ThreadLocal<MutableList<TraceCtx>> =
        ThreadLocal.withInitial { mutableListOf() }

    /** Run `f` with trace_id/span_id bound for the duration of the call.
     *  Thread-local carrier: nested calls stack (same default as `tracing` spans). */
    fun <T> withTrace(traceId: String, spanId: String?, f: () -> T): T {
        CTX.get().add(TraceCtx(traceId, spanId))
        try {
            return f()
        } finally {
            CTX.get().removeAt(CTX.get().size - 1)
        }
    }

    /** Current trace context, or null when no context is active. */
    fun current(): TraceCtx? = CTX.get().lastOrNull()

    /** The single-sourced propagation header name. */
    fun propagationHeader(): String = PROPAGATION_HEADER
}