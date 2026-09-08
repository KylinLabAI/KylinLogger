// level-gate — six-tier severity vocabulary + per-environment gates (ACR-2).

package ai.kylinlab.kylinlogger

object LevelGate {

    /** Canonical six-tier vocabulary (contract §2.1), most-verbose first. */
    val LEVELS: List<String> = listOf("TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL")

    /** Native-level synonyms accepted by [mapNative]. */
    private val SYNONYMS: List<Pair<String, String>> = listOf(
        "TRACE" to "TRACE",
        "DBG" to "DEBUG",
        "VERBOSE" to "DEBUG",
        "NOTICE" to "INFO",
        "ERR" to "ERROR",
        "CRIT" to "FATAL",
    )

    fun rank(level: String): Int {
        val i = LEVELS.indexOfFirst { it.equals(level, ignoreCase = true) }
        return if (i < 0) 2 else i // unknown -> INFO rank
    }

    /** Map a native level string to the nearest six-tier level; never invents a tier. */
    fun mapNative(native: String): String {
        val up = native.uppercase()
        LEVELS.firstOrNull { it == up }?.let { return it }
        for ((syn, std) in SYNONYMS) {
            if (up.contains(syn)) return std
        }
        if (up.contains("DEBUG") || up.contains("VERBOSE")) return "DEBUG"
        if (up.contains("INFO") || up.contains("NOTICE")) return "INFO"
        if (up.contains("WARN")) return "WARN"
        if (up.contains("ERROR") || up.contains("ERR")) return "ERROR"
        if (up.contains("FATAL") || up.contains("CRIT")) return "FATAL"
        return "INFO"
    }

    /** Level gate: does `level` pass the effective gate? */
    fun passes(level: String, effective: String): Boolean = rank(level) >= rank(effective)

    /** Per-environment default gate (dev=TRACE/DEBUG, test=DEBUG, prod=INFO). */
    fun envDefault(env: String?): String = when (env?.lowercase()) {
        "dev", "development" -> "TRACE"
        "test" -> "DEBUG"
        else -> "INFO"
    }

    /** Resolve effective gate: env > explicit > env-derived default. */
    fun resolveEffective(envLevel: String?, explicit: String?): String {
        val e = envLevel?.trim()
        if (!e.isNullOrEmpty()) return mapNative(e)
        val x = explicit?.trim()
        if (!x.isNullOrEmpty()) return mapNative(x)
        return envDefault(System.getenv("KYLIN_ENV"))
    }
}