// adapter — public API surface of the KylinLogger Kotlin/JVM adapter.
//
// One-line adoption (ui_design §5.1): `init()` returns a `Logger` whose log
// statements are identical to the wrapped native logger's, so existing app
// calls keep working unchanged (ACR-9). The pipeline is:
//
//   gate -> envelope -> async-queue -> redaction-sink -> destinations
//
// (tech_design §4.1). Every failure on the log path is fail-closed: a safe
// placeholder (`***`) or a drop — never raw sensitive data, never a crash.

package ai.kylinlab.kylinlogger

import java.util.concurrent.atomic.AtomicReference

/** Bootstrap options (mirror of `adapters/ts/src/index.ts` `InitOptions`). */
data class InitOptions(
    /** Logical service name, cross-process constant (required). */
    val service: String,
    /** Severity gate override ('trace'..'fatal'); default resolved from env. */
    val level: String? = null,
    /** KYLIN_LOG_DEST override: 'file' | 'console' | comma-combined. */
    val dest: String? = null,
    /** KYLIN_LOG_DIR override. */
    val logDir: String? = null,
    /** KYLIN_TEST_MODE override; test runs redirect to temp. */
    val testMode: Boolean? = null,
)

/** Detect container environments (contract §11). Env-driven; overridable. */
fun detectContainer(): Boolean {
    val forced = System.getenv("KYLIN_CONTAINER")
    if (forced != null) {
        val v = forced.trim().lowercase()
        return v == "1" || v == "true"
    }
    return System.getenv("KUBERNETES_SERVICE_HOST") != null ||
        System.getenv("DOCKER_CONTAINER") != null
}

/** Shared runtime state for one Logger (and its children). */
internal class LoggerState(
    val service: String,
    val gate: AtomicReference<String>,
    val queue: AsyncQueue,
)

private fun buildInner(opts: InitOptions): LoggerState {
    val service = if (opts.service.trim().isEmpty()) "unknown" else opts.service.trim()
    val testMode = opts.testMode ?: (System.getenv("KYLIN_TEST_MODE") == "1")
    val containerMode = detectContainer()
    val dest = opts.dest ?: System.getenv("KYLIN_LOG_DEST") ?: ""
    val logDir = opts.logDir?.takeIf { it.isNotBlank() }
        ?: System.getenv("KYLIN_LOG_DIR")?.takeIf { it.isNotBlank() }

    val destinations = Destinations(
        DestConfig(
            dest = dest,
            service = service,
            logDir = logDir,
            testMode = testMode,
            containerMode = containerMode,
            rotation = DEFAULT_ROTATION,
        )
    )

    // Redactor is resolved NOW: env state at init time decides fail-closed
    // behavior deterministically (no global cache -> tests can flip env).
    val redactor = Redactor()
    val queue = AsyncQueue({ env ->
        val out = redactor.mask(env) ?: RedactionSink.failClosed(env)
        destinations.write(out)
    }, DEFAULT_CAPACITY)

    val effective = LevelGate.resolveEffective(
        System.getenv("KYLIN_LOG_LEVEL"),
        opts.level,
    )
    // Pre-load device_id so init is cheap and the first log call never blocks
    // on identity resolution (ACR-4).
    DeviceId.current()

    return LoggerState(service, AtomicReference(effective), queue)
}

/**
 * The logger handle. Cheap to share; `child` shares the same pipeline state.
 */
class Logger internal constructor(
    private val state: LoggerState?,
    private val fixedComponent: String?,
) {

    private fun emit(level: String, component: String, message: String, fields: Map<String, Any?>?) {
        val st = state ?: return // degraded: silent-drop (fail-closed, never raw)
        val std = LevelGate.mapNative(level)
        if (!LevelGate.passes(std, st.gate.get())) return // silent drop below the gate
        val ctx = TraceContext.current()
        val comp = fixedComponent ?: component
        val env = assemble(
            AssembleInput(
                level = std,
                service = st.service,
                component = comp,
                message = message,
                fields = fields,
                traceId = ctx?.traceId,
                spanId = ctx?.spanId,
                deviceId = DeviceId.current(),
            )
        )
        st.queue.enqueue(env) // never blocks (ACR-8)
    }

    fun log(level: String, component: String, message: String, fields: Map<String, Any?>? = null) {
        emit(level, component, message, fields)
    }

    fun trace(component: String, message: String, fields: Map<String, Any?>? = null) =
        emit("trace", component, message, fields)

    fun debug(component: String, message: String, fields: Map<String, Any?>? = null) =
        emit("debug", component, message, fields)

    fun info(component: String, message: String, fields: Map<String, Any?>? = null) =
        emit("info", component, message, fields)

    fun warn(component: String, message: String, fields: Map<String, Any?>? = null) =
        emit("warn", component, message, fields)

    fun error(component: String, message: String, fields: Map<String, Any?>? = null) =
        emit("error", component, message, fields)

    fun fatal(component: String, message: String, fields: Map<String, Any?>? = null) =
        emit("fatal", component, message, fields)

    /** Run `f` with trace_id/span_id bound for the duration of the call
     *  (thread-local carrier; ACR-3). */
    fun <T> withTrace(traceId: String, spanId: String?, f: () -> T): T =
        TraceContext.withTrace(traceId, spanId, f)

    /** Child logger with a fixed component name (shares the pipeline state). */
    fun child(component: String): Logger = Logger(state, component)

    fun setLevel(level: String) {
        state?.let {
            val effective = LevelGate.resolveEffective(
                System.getenv("KYLIN_LOG_LEVEL"),
                level,
            )
            it.gate.set(effective)
        }
    }

    /** Flush: wait until the queue is drained and the worker is idle. */
    fun flush() {
        state?.queue?.flush()
    }

    fun queueStats(): QueueStats =
        state?.queue?.stats() ?: QueueStats()

    /** Current service name (never null; defaults to "unknown"). */
    fun service(): String = state?.service ?: "unknown"
}

/**
 * One-line bootstrap. Returns a Logger; init failure is non-fatal — the
 * caller gets a degraded Logger that silently drops (fail-closed, never raw,
 * never crashes; ACR-9).
 */
fun init(opts: InitOptions): Logger {
    val state = try {
        buildInner(opts)
    } catch (t: Throwable) {
        null
    }
    return Logger(state, null)
}