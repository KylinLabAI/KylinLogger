// path-resolver — unified per-OS log/config dir resolution (contract §12).
// No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR override.

package ai.kylinlab.kylinlogger

import java.io.File

object PathResolver {

    private val OS_NAME: String = System.getProperty("os.name", "").lowercase()

    fun isWindows(): Boolean = OS_NAME.contains("win")
    fun isMac(): Boolean = OS_NAME.contains("mac")

    /** Current JVM pid (via java.lang.management — no Java 9+ dependency). */
    fun pid(): Long {
        return try {
            val name = java.lang.management.ManagementFactory.getRuntimeMXBean().name
            name.substringBefore('@').toLong()
        } catch (t: Throwable) {
            0L
        }
    }

    /** Deterministic per-process run id for test-mode redirects. */
    private val testModeRunId: String by lazy {
        System.getenv("KYLIN_TEST_RUN_ID")
            ?: "run-${System.currentTimeMillis()}-${pid()}"
    }

    fun testModeRunId(): String = testModeRunId

    /** Best-effort home directory. */
    fun homeDir(): String = System.getenv("USERPROFILE")
        ?: System.getenv("HOME")
        ?: "."

    /** Root directory for all kylinlogger log output. */
    fun defaultLogRoot(): File {
        // Test-mode redirect has the highest priority (contract §6.7): all
        // writes go to a run-scoped temp dir, never a real log dir.
        if (System.getenv("KYLIN_TEST_MODE") == "1") {
            return File(tempDir(), "kylinlogger").resolve(testModeRunId())
        }
        val dir = System.getenv("KYLIN_LOG_DIR")
        if (dir != null && dir.trim().isNotEmpty()) return File(dir)
        return when {
            isWindows() -> File(System.getenv("LOCALAPPDATA") ?: homeDir(), "kylinlogger").resolve("logs")
            isMac() -> File(File(homeDir(), "Library"), "Logs").resolve("kylinlogger")
            else -> File(File(homeDir(), ".kylinlogger"), "logs")
        }
    }

    /** Per-service log directory. */
    fun logDir(service: String): File = File(defaultLogRoot(), service)

    /** Config directory (device_id persistence, etc.). */
    fun configDir(): File {
        val dir = System.getenv("KYLIN_CONFIG_DIR")
        if (dir != null && dir.trim().isNotEmpty()) return File(dir)
        return if (isWindows()) {
            File(System.getenv("LOCALAPPDATA") ?: homeDir(), "kylinlogger").resolve("config")
        } else {
            File(homeDir(), ".kylinlogger")
        }
    }

    /** System temp dir (java.io.tmpdir — same source as the runner's temp root). */
    fun tempDir(): File = File(System.getProperty("java.io.tmpdir", "."))

    /** Ensure a directory exists (best-effort; never throws to the caller). */
    fun ensureDir(dir: File) {
        try {
            dir.mkdirs()
        } catch (t: Throwable) {
            // ignored — destinations fall back to console
        }
    }
}