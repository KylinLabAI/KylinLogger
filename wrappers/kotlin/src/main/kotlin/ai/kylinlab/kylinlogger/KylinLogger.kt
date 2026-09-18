package ai.kylinlab.kylinlogger

/**
 * Thin Kotlin/JVM wrapper.
 *
 * Glue only (SSoT kylin-sdk-architecture.md §4). On the JVM the C ABI is reached
 * through the Java wrapper (java.lang.foreign), which this class merely
 * re-exposes with idiomatic Kotlin defaults — zero business logic.
 */
class Logger internal constructor(private val delegate: ai.kylinlab.kylinlogger.KylinLogger) : AutoCloseable {

    fun log(level: String, component: String, message: String, fields: Map<String, Any?>? = null) =
        delegate.log(level, component, message, cast(fields))

    fun trace(component: String, message: String, fields: Map<String, Any?>? = null) =
        delegate.log("trace", component, message, cast(fields))

    fun debug(component: String, message: String, fields: Map<String, Any?>? = null) =
        delegate.log("debug", component, message, cast(fields))

    fun info(component: String, message: String, fields: Map<String, Any?>? = null) =
        delegate.log("info", component, message, cast(fields))

    fun warn(component: String, message: String, fields: Map<String, Any?>? = null) =
        delegate.log("warn", component, message, cast(fields))

    fun error(component: String, message: String, fields: Map<String, Any?>? = null) =
        delegate.log("error", component, message, cast(fields))

    fun fatal(component: String, message: String, fields: Map<String, Any?>? = null) =
        delegate.log("fatal", component, message, cast(fields))

    fun child(component: String): Logger = Logger(delegate.child(component))

    fun setLevel(level: String) = delegate.setLevel(level)
    fun flush() = delegate.flush()
    fun queueDropped(): Long = delegate.queueDropped()

    /** Bind a trace context for the duration of [fn] (thread-local push/pop). */
    fun <T> withTrace(traceId: String, spanId: String?, fn: () -> T): T =
        delegate.withTrace(traceId, spanId, java.util.function.Supplier { fn() })

    override fun close() = delegate.close()

    @Suppress("UNCHECKED_CAST")
    private fun cast(fields: Map<String, Any?>?): Map<String, Any>? = fields as Map<String, Any>?
}

/** Options for [init]. */
data class InitOptions(
    val service: String,
    val level: String? = null,
    val dest: String? = null,
    val logDir: String? = null,
    val testMode: Boolean? = null,
)

/** Bootstrap the logger. Glue over the core `kylinlogger_create`. */
fun init(options: InitOptions): Logger {
    val map = HashMap<String, Any>()
    map["service"] = options.service
    options.level?.let { map["level"] = it }
    options.dest?.let { map["dest"] = it }
    options.logDir?.let { map["log_dir"] = it }
    options.testMode?.let { map["test_mode"] = it }
    return Logger(ai.kylinlab.kylinlogger.KylinLogger.init(map))
}

fun coreVersion(): String = ai.kylinlab.kylinlogger.KylinLogger.coreVersion()

fun propagationHeader(): String = ai.kylinlab.kylinlogger.KylinLogger.propagationHeader()
