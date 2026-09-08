// device-id — SHA-256(stable id)[:16], persisted (ACR-4).

package ai.kylinlab.kylinlogger

import java.io.File
import java.security.MessageDigest

object DeviceId {

    @Volatile
    private var cached: String? = null

    /** Stable per-device source, in priority order (env override -> hostname fallback). */
    fun stableSource(): String {
        for (key in listOf("KYLIN_STABLE_ID", "DEVICE_ID_SOURCE")) {
            val v = System.getenv(key)
            if (v != null && v.trim().isNotEmpty()) return v.trim()
        }
        return System.getenv("COMPUTERNAME")
            ?: System.getenv("HOSTNAME")
            ?: "unknown-device"
    }

    /** SHA-256(stable_id)[:16] — hex digest, never reversible. */
    fun hash16(input: String): String {
        val md = MessageDigest.getInstance("SHA-256")
        val digest = md.digest(input.toByteArray(Charsets.UTF_8))
        val sb = StringBuilder(32)
        for (b in digest) {
            val v = b.toInt() and 0xff
            sb.append(HEX[v ushr 4]).append(HEX[v and 0x0f])
        }
        return sb.substring(0, 16)
    }

    private val HEX = "0123456789abcdef"

    fun idFile(): File = File(PathResolver.configDir(), "device_id.json")

    /** Load the persisted device_id, or create + persist a new one. Idempotent.
     *  Thread-safe: a single process-global cache (same default as the Rust adapter). */
    fun loadOrCreate(): String {
        cached?.let { return it }
        synchronized(this) {
            cached?.let { return it }
            val file = idFile()
            try {
                if (file.isFile) {
                    val parsed = Json.parse(file.readText())
                    val id = (parsed as? JsonValue.Obj)
                        ?.entries?.get("device_id")
                        ?.let { it as? JsonValue.Str }
                        ?.value
                    if (id != null && id.length == 16 && id.all { it in HEX }) {
                        cached = id
                        return id
                    }
                }
            } catch (t: Throwable) {
                // corrupted store -> regenerate below
            }
            val id = hash16(stableSource())
            // Persist best-effort; a failure degrades to in-memory only (non-fatal).
            try {
                file.parentFile?.mkdirs()
                file.writeText("{\"device_id\": \"$id\", \"source\": \"env-or-hostname\"}")
            } catch (t: Throwable) {
                // non-fatal
            }
            cached = id
            return id
        }
    }

    /** In-memory current value; loads if not yet loaded. */
    fun current(): String = cached ?: loadOrCreate()
}