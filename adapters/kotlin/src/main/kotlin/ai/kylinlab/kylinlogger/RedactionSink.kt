// redaction-sink — delegates masking of the final envelope to KylinMask
// `logger-v1` (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no
// raw fallback exist here: the profile (incl. key_denylist) is read from the
// KylinMask binary package (`KYLINMASK_DIR` — the vendored package pulled
// from KylinArtifacts, or a dev override), and the engine is KylinMask's C-FFI
// core reached through a facade `ai.kylinlab.kylinmask.MaskEngine` supplied on
// the runtime classpath by the host app / conformance runner (one-way
// dependency KylinLogger -> KylinMask; never the reverse).
//
// The engine is an OPTIONAL runtime dependency, resolved reflectively so this
// module keeps zero compile-time deps beyond kotlin-stdlib. Fail-closed: on
// any engine/parse error the caller writes a safe `***` placeholder — never
// the raw envelope.

package ai.kylinlab.kylinlogger

import java.io.File
import java.lang.reflect.Method

/** Candidate logger-v1 profile locations, in priority order. */
object RedactionSink {

    fun profileCandidates(): List<File> {
        val out = mutableListOf<File>()
        val dir = System.getenv("KYLINMASK_DIR")
        if (dir != null && dir.trim().isNotEmpty()) {
            out += File(dir, "configs").resolve("profiles").resolve("logger-v1.json")
        }
        val p = System.getenv("KYLINMASK_PROFILE")
        if (p != null && p.trim().isNotEmpty()) out += File(p)
        return out
    }

    /** Fail-closed placeholder (ACR-5/SC8): every sensitive surface replaced
     *  with `***`, never raw. */
    fun failClosed(env: Envelope): Envelope {
        val fields = LinkedHashMap<String, JsonValue>()
        for (k in env.fields.entries.keys) {
            fields[k] = JsonValue.Str("***")
        }
        return env.copy(message = "***", fields = JsonValue.Obj(fields))
    }
}

/** Owns the resolved masking engine for one Logger instance. Resolved at
 *  `init()` time so each Logger honors the env state it was created under
 *  (deterministic for tests, cheap: the logger-v1 profile compiles no regex). */
class Redactor {

    private val engine: Any? = loadEngine()

    /** Whether a usable structured engine is present. */
    fun available(): Boolean = engine != null

    /** Mask the whole envelope (fixed fields + nested fields) via KylinMask
     *  `logger-v1`. Returns null on any engine/parse error — the caller writes
     *  the fail-closed placeholder, never the raw envelope. */
    fun mask(env: Envelope): Envelope? {
        val e = engine ?: return null
        val json = Envelope.toLine(env)
        val maskedJson = try {
            maskJsonMethod?.invoke(e, json) as? String
        } catch (t: Throwable) {
            return null
        } ?: return null
        return try {
            Envelope.parse(maskedJson)
        } catch (t: Throwable) {
            null
        }
    }

    companion object {
        private val maskJsonMethod: Method? = try {
            Class.forName("ai.kylinlab.kylinmask.MaskEngine")
                .getMethod("maskJson", String::class.java)
        } catch (t: Throwable) {
            null
        }

        /** Build a MaskEngine from the first readable logger-v1 profile.
         *  Returns null when unavailable — fail-closed (never a raw passthrough). */
        fun loadEngine(): Any? {
            if (maskJsonMethod == null) return null
            for (p in RedactionSink.profileCandidates()) {
                val text = try {
                    p.readText()
                } catch (t: Throwable) {
                    continue
                }
                try {
                    val ctor = Class.forName("ai.kylinlab.kylinmask.MaskEngine")
                        .getConstructor(String::class.java)
                    return ctor.newInstance(text)
                } catch (t: Throwable) {
                    continue // engine unavailable or config invalid -> try next
                }
            }
            return null
        }
    }
}