// destinations — routes masked envelopes to rotating file / console sinks
// (ACR-6/7, tech_design §2.4/§5.3). Auto-fallback to console when a
// destination is unavailable; test-mode redirects via path-resolver (temp).
// Thread-safe: `write` may be called from the async-queue drain worker.

package ai.kylinlab.kylinlogger

import java.io.File
import java.nio.file.Files
import java.time.Instant

data class RotationConfig(
    val sizeBytes: Long = 10 * 1024 * 1024,
    val daily: Boolean = true,
    val keep: Int = 20,
)

val DEFAULT_ROTATION: RotationConfig = RotationConfig()

data class DestConfig(
    /** 'file' | 'console' | 'file,console' | 'oslog' | 'logcat' */
    val dest: String,
    val service: String,
    val logDir: String?,
    val testMode: Boolean,
    val containerMode: Boolean,
    val rotation: RotationConfig = DEFAULT_ROTATION,
)

class Destinations(cfg: DestConfig) {

    private val service: String = cfg.service
    private val logDirPath: File
    private val rotation: RotationConfig = cfg.rotation
    private val dests: List<String>
    @Volatile private var fileFallback = false

    init {
        // Test-mode redirect wins over any explicit logDir: file sinks go to
        // the run-scoped temp dir, never a real log dir (ACR-6/SC5).
        logDirPath = if (cfg.testMode) {
            PathResolver.logDir(service)
        } else {
            cfg.logDir?.let { File(it) } ?: PathResolver.logDir(service)
        }
        // Container mode forces stdout/console (contract §11).
        dests = if (cfg.containerMode) {
            listOf("console")
        } else {
            val parts = cfg.dest.split(',')
                .map { it.trim() }
                .filter { it.isNotEmpty() }
            if (parts.isEmpty()) listOf("file") else parts
        }
    }

    /** Fan-out one masked envelope to every configured sink. */
    fun write(masked: Envelope) {
        val line = Envelope.toLine(masked)
        for (d in dests) {
            if (d == "file") {
                writeFile(line)
            } else {
                // console / oslog / logcat echo — stdout/JSON (ACR-6/7)
                println(line)
            }
        }
    }

    private fun writeFile(line: String) {
        if (fileFallback) {
            println(line) // ACR-7 fallback; never silently lost
            return
        }
        try {
            PathResolver.ensureDir(logDirPath)
            val today = isoDate(Instant.now())
            val base = "$service-$today.log"
            val filePath = File(logDirPath, base)
            filePath.appendText(line + "\n", Charsets.UTF_8)
            rotateIfNeeded(filePath)
        } catch (t: Throwable) {
            fileFallback = true
            println(line) // dest unavailable -> console fallback (ACR-7)
        }
    }

    /** Size rotation (10 MB split) + daily keep (<= `keep` files). Best-effort —
     *  rotation never breaks the log path. */
    private fun rotateIfNeeded(filePath: File) {
        try {
            if (filePath.length() >= rotation.sizeBytes) {
                for (n in (rotation.keep - 1) downTo 1) {
                    val from = File("${filePath.path}.$n")
                    val to = File("${filePath.path}.${n + 1}")
                    if (from.exists()) from.renameTo(to)
                }
                filePath.renameTo(File("${filePath.path}.1"))
            }
            if (rotation.daily) {
                val entries = mutableListOf<Pair<File, Long>>()
                logDirPath.listFiles()?.forEach { f ->
                    if (isRotatingLog(f.name, service)) {
                        val mtime = try {
                            Files.getLastModifiedTime(f.toPath()).toMillis()
                        } catch (t: Throwable) {
                            0L
                        }
                        entries += f to mtime
                    }
                }
                entries.sortByDescending { it.second } // newest first
                for ((p, _) in entries.drop(rotation.keep)) {
                    try {
                        p.delete()
                    } catch (t: Throwable) {
                        // best-effort
                    }
                }
            }
        } catch (t: Throwable) {
            // rotation is best-effort; never breaks the log path
        }
    }

    companion object {
        /** `true` for `<service>-YYYY-MM-DD.log[.N]` rotating-log names only
         *  (never config records such as device_id.json). */
        fun isRotatingLog(name: String, service: String): Boolean {
            val prefix = "$service-"
            if (!name.startsWith(prefix)) return false
            val rest = name.substring(prefix.length)
            if (rest.length < 10) return false
            val date = rest.substring(0, 10)
            if (date[4] != '-' || date[7] != '-') return false
            if (!date.substring(0, 4).all { it.isDigit() } ||
                !date.substring(5, 7).all { it.isDigit() } ||
                !date.substring(8, 10).all { it.isDigit() }
            ) return false
            val tail = rest.substring(10)
            return tail == ".log" ||
                (tail.startsWith(".log.") && tail.length > 5 && tail.substring(5).all { it.isDigit() })
        }

        /** `true` for any rotating log file name (runner-side helper). */
        fun isLogFile(name: String): Boolean {
            if (name.endsWith(".log")) return true
            val idx = name.lastIndexOf(".log.")
            if (idx >= 0) {
                return name.substring(idx + 5).all { it.isDigit() }
            }
            return false
        }
    }
}