// KylinLogger — Kotlin/JVM conformance runner (mirror of
// `test/runners/rust/src/main.rs`). Executes EVERY E2E-* case from
// `test/fixtures/conformance.json` against the built adapter with the real
// KylinMask engine (SC8). Stage I -> J gate: all cases green.
//
// Run:  gradle -p test/runners/kotlin run
//
// Notes:
//  - Env mutation (workspace/withEnv) requires the JVM flag
//    `--add-opens java.base/java.lang=ALL-UNNAMED` (set by build.gradle.kts).
//  - Child probes (device-id stability, container stdout) re-spawn this class
//    (`MainKt`) with the same classpath and `-Djna.library.path`, so masking
//    works inside the child JVMs too.

import ai.kylinlab.kylinlogger.Destinations
import ai.kylinlab.kylinlogger.DeviceId
import ai.kylinlab.kylinlogger.InitOptions
import ai.kylinlab.kylinlogger.Json
import ai.kylinlab.kylinlogger.JsonValue
import ai.kylinlab.kylinlogger.LevelGate
import ai.kylinlab.kylinlogger.PathResolver
import ai.kylinlab.kylinlogger.TraceContext
import ai.kylinlab.kylinlogger.init
import ai.kylinlab.kylinlogger.isoDate
import kotlin.system.exitProcess
import java.io.File
import java.time.Instant

const val SERVICE: String = "conformance-svc"

val ENVELOPE_FIELDS: List<String> = listOf(
    "timestamp", "level", "service", "trace_id", "span_id",
    "device_id", "logger", "message", "fields",
)

// KylinMask binary package root for direct invocations: the gitignored vendor
// cache relative to the Gradle working dir (test/runners/kotlin: up 3 to repo
// root). Env KYLINMASK_DIR (exported by tools/build.py) always wins.
const val DEFAULT_KM_DIR: String = "../../../vendor/kylinmask"

// ---------------------------------------------------------------------------
// Fixtures + tiny helpers
// ---------------------------------------------------------------------------

private fun JsonValue?.str(): String? = (this as? JsonValue.Str)?.value
private fun JsonValue?.obj(): JsonValue.Obj? = this as? JsonValue.Obj
private fun JsonValue?.arr(): List<JsonValue>? = (this as? JsonValue.Arr)?.items
private fun get(v: JsonValue?, k: String): JsonValue? = v?.obj()?.entries?.get(k)

private fun fixtures(): JsonValue {
    val override = System.getProperty("conformance.fixtures")
        ?: System.getenv("KYLIN_CONFORMANCE_FIXTURES")
    val p = if (!override.isNullOrBlank()) File(override)
        else File("../../fixtures/conformance.json") // project dir = test/runners/kotlin
    if (!p.isFile) error("conformance fixtures not found at ${p.absolutePath} (run from test/runners/kotlin)")
    return Json.parse(p.readText())
}

private fun case(f: JsonValue, group: String, idx: Int): JsonValue {
    val cases = get(get(f, "cases"), group)?.arr()
        ?: error("fixture group '$group' missing")
    return cases[idx]
}

private fun matchesTimestamp(s: String): Boolean {
    // ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$ (24 chars, UTC ms)
    if (s.length != 24) return false
    val b = s.toCharArray()
    fun digit(i: Int) = b[i].isDigit()
    return digit(0) && digit(1) && digit(2) && digit(3) && b[4] == '-' &&
        digit(5) && digit(6) && b[7] == '-' &&
        digit(8) && digit(9) && b[10] == 'T' &&
        digit(11) && digit(12) && b[13] == ':' &&
        digit(14) && digit(15) && b[16] == ':' &&
        digit(17) && digit(18) && b[19] == '.' &&
        digit(20) && digit(21) && digit(22) && b[23] == 'Z'
}

private fun matchesDeviceId(s: String): Boolean =
    s.length == 16 && s.all { it.isDigit() || it in 'a'..'f' || it in 'A'..'F' }

private fun isLogFile(name: String): Boolean = Destinations.isLogFile(name)

/** Recursively read all JSON envelope lines from every rotating log file under
 *  `dir` (never config records such as device_id.json), oldest first. */
private fun readAllLines(dir: File): List<JsonValue> {
    val lines = mutableListOf<JsonValue>()
    if (!dir.exists()) return lines
    fun walk(d: File) {
        val children = d.listFiles() ?: return
        for (p in children) {
            if (p.isDirectory) {
                walk(p)
                continue
            }
            if (!isLogFile(p.name)) continue
            val text = try {
                p.readText()
            } catch (t: Throwable) {
                continue
            }
            for (raw in text.lines()) {
                val t = raw.trim()
                if (t.isEmpty()) continue
                try {
                    lines.add(Json.parse(t))
                } catch (t: Throwable) {
                    // non-JSON line (never a config record) -> skip
                }
            }
        }
    }
    walk(dir)
    lines.sortBy { get(it, "timestamp")?.str() ?: "" }
    return lines
}

private fun assertEnvelope(actual: JsonValue, expected: JsonValue): String? {
    val a = actual.obj() ?: return "actual line is not an object"
    val e = expected.obj() ?: return "expected envelope is not an object"
    for ((k, ev) in e.entries) {
        val av = a.entries[k] ?: return "missing envelope field $k"
        if (k == "timestamp" && ev.str() == "<TS>") {
            val s = av.str() ?: return "timestamp not a string"
            if (!matchesTimestamp(s)) return "timestamp format: $s"
            continue
        }
        if (k == "device_id" && ev.str() == "<DEVICE_ID>") {
            val s = av.str() ?: return "device_id not a string"
            if (!matchesDeviceId(s)) return "device_id pattern: $s"
            continue
        }
        if (av != ev) return "envelope field $k: got $av, want $ev"
    }
    val keys = a.entries.keys.sorted()
    val want = ENVELOPE_FIELDS.sorted()
    if (keys.size != want.size) return "envelope has ${keys.size} fields, want ${want.size}"
    for (i in keys.indices) {
        if (keys[i] != want[i]) return "unexpected envelope key ${keys[i]}"
    }
    return null
}

private fun noRaw(text: String, values: List<String>, label: String): String? {
    for (v in values) {
        if (text.contains(v)) return "$label: raw value leaked -> ${v.take(32)}"
    }
    return null
}

private fun assertEq(a: Any?, b: Any?, what: String): String? =
    if (a == b) null else "$what: $a != $b"

private fun assertTrue(cond: Boolean, what: String): String? =
    if (cond) null else what

/** Convert a fixture JsonValue into the Java value map the logger API takes. */
private fun toJava(v: JsonValue?): Any? = when (v) {
    null -> null
    JsonValue.Null -> null
    is JsonValue.Bool -> v.value
    is JsonValue.Str -> v.value
    is JsonValue.Num -> if (v.isIntegral()) v.toLong() else v.toDouble()
    is JsonValue.Arr -> v.items.map { toJava(it) }
    is JsonValue.Obj -> {
        val m = LinkedHashMap<String, Any?>()
        for ((k, x) in v.entries) m[k] = toJava(x)
        m
    }
}

// ---------------------------------------------------------------------------
// Run workspace + env handling
// ---------------------------------------------------------------------------

private var runCounter = 0

/** Fresh run-scoped workspace; sets KYLIN_CONFIG_DIR + KYLIN_TEST_MODE=0. */
private fun workspace(): File {
    val n = runCounter++
    val runId = "run-${System.currentTimeMillis()}-${PathResolver.pid()}-$n"
    val root = File(PathResolver.tempDir(), "kylinlogger").resolve(runId)
    root.mkdirs()
    Env.set("KYLIN_CONFIG_DIR", File(root, "config").absolutePath)
    Env.set("KYLIN_TEST_MODE", "0")
    return root
}

/**
 * Process-env mutation via the JDK's private env maps (needs --add-opens).
 *
 * JDK 9+ layout: `ProcessEnvironment.theEnvironment` is a
 * `HashMap<Variable, Value>` whose keys/values are the package-private
 * `ProcessEnvironment.Variable`/`Value` types. `System.getenv()` is an
 * unmodifiable String view over the SAME map, so writing it with plain
 * String keys corrupts it (later `ProcessBuilder.environment()` throws
 * ClassCastException: String cannot be cast to ProcessEnvironment$Variable).
 * Keys/values must go through the package-private `valueOf(String)`
 * factories. On Windows the second static map,
 * `theCaseInsensitiveEnvironment`, is a plain `TreeMap<String,String>`.
 */
private object Env {
    // Each writer applies one set (v != null) / remove (v == null) to one map.
    private val writers: List<(String, String?) -> Unit> = try {
        val pe = Class.forName("java.lang.ProcessEnvironment")
        val out = mutableListOf<(String, String?) -> Unit>()
        try {
            val f = pe.getDeclaredField("theEnvironment")
            f.isAccessible = true
            @Suppress("UNCHECKED_CAST")
            val m = f.get(null) as MutableMap<Any?, Any?>
            val keyOf = Class.forName("java.lang.ProcessEnvironment\$Variable")
                .getDeclaredMethod("valueOf", String::class.java)
                .apply { isAccessible = true }
            val valOf = Class.forName("java.lang.ProcessEnvironment\$Value")
                .getDeclaredMethod("valueOf", String::class.java)
                .apply { isAccessible = true }
            out += { k, v ->
                val key = keyOf.invoke(null, k)
                if (v != null) m[key] = valOf.invoke(null, v) else m.remove(key)
            }
        } catch (_: NoSuchFieldException) {
            // JDK without the Variable/Value map — the String-keyed map below
            // (if present) is the only one.
        }
        try {
            val f = pe.getDeclaredField("theCaseInsensitiveEnvironment")
            f.isAccessible = true
            @Suppress("UNCHECKED_CAST")
            val m = f.get(null) as MutableMap<String, String>
            out += { k, v -> if (v != null) m[k] = v else m.remove(k) }
        } catch (_: NoSuchFieldException) {
            // Non-Windows JVM — expected.
        }
        if (out.isEmpty()) throw IllegalStateException("no ProcessEnvironment maps")
        out
    } catch (t: Throwable) {
        throw IllegalStateException(
            "env mutation requires --add-opens java.base/java.lang=ALL-UNNAMED " +
                "and --add-opens java.base/java.util=ALL-UNNAMED " +
                "(set by test/runners/kotlin/build.gradle.kts)",
            t,
        )
    }

    fun get(k: String): String? = System.getenv(k)

    fun set(k: String, v: String) {
        for (w in writers) w(k, v)
    }

    fun unset(k: String) {
        for (w in writers) w(k, null)
    }
}

/** Set/restore env vars around `f` (sequential runner; guards restore always). */
private fun <T> withEnv(pairs: List<Pair<String, String?>>, f: () -> T): T {
    val saved = pairs.map { (k, _) -> k to Env.get(k) }
    for ((k, v) in pairs) {
        if (v != null) Env.set(k, v) else Env.unset(k)
    }
    return try {
        f()
    } finally {
        for ((k, v) in saved) {
            if (v != null) Env.set(k, v) else Env.unset(k)
        }
    }
}

// ---------------------------------------------------------------------------
// Child-mode entry points (cross-process checks: device stability, container
// stdout capture — a JVM cannot redirect its own stdout in-process).
// ---------------------------------------------------------------------------

private fun childMain(mode: String) {
    when (mode) {
        "device_probe" -> println("DEVICE:${DeviceId.current()}")
        "ctn_console" -> {
            val ws = File(Env.get("KYLIN_CTN_DIR") ?: "")
            val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
            logger.info("app", "container line", null)
            logger.flush()
        }
        "ctn_fallback" -> {
            val ws = File(Env.get("KYLIN_CTN_DIR") ?: "")
            val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
            logger.info("app", "fallback line", null)
            logger.flush()
        }
        else -> exitProcess(2)
    }
}

private data class ChildOutput(val code: Int, val stdout: String)

private fun spawnChild(mode: String, extra: List<Pair<String, String?>>): ChildOutput {
    val javaBin = File(System.getProperty("java.home"), "bin")
        .resolve(if (File.separatorChar == '\\') "java.exe" else "java")
    val cp = System.getProperty("java.class.path")
        ?: error("java.class.path unset — run via `gradle run`")
    val cmd = mutableListOf(javaBin.absolutePath, "-cp", cp)
    System.getProperty("jna.library.path")?.let { cmd += "-Djna.library.path=$it" }
    // Child JVMs need the same opens as the parent: Env.<clinit> reflects into
    // ProcessEnvironment (java.lang/java.util) even for pure reads.
    cmd += "--add-opens"; cmd += "java.base/java.lang=ALL-UNNAMED"
    cmd += "--add-opens"; cmd += "java.base/java.util=ALL-UNNAMED"
    cmd += "MainKt"
    return try {
        val pb = ProcessBuilder(cmd)
        pb.redirectErrorStream(true)
        // Mirror the parent's mutated env into the child: a JVM cannot change
        // its real OS env block, so in-process `Env.set` never reaches a
        // ProcessBuilder child. Copy every KYLIN_* var explicitly (the Rust
        // runner inherits them naturally via set_var).
        for (e in System.getenv()) {
            if (e.key.startsWith("KYLIN")) pb.environment()[e.key] = e.value
        }
        pb.environment()["KYLIN_CONFORM_CHILD"] = mode
        pb.environment()["KYLIN_TEST_MODE"] = "0"
        for ((k, v) in extra) {
            if (v != null) pb.environment()[k] = v else pb.environment().remove(k)
        }
        val p = pb.start()
        val out = p.inputStream.readBytes().toString(Charsets.UTF_8)
        val code = p.waitFor()
        ChildOutput(code, out)
    } catch (t: Throwable) {
        error("spawn $mode: $t")
    }
}

// ---------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------

private fun expect(failures: MutableList<String>, name: String, f: () -> String?) {
    val e = try {
        f()
    } catch (t: Throwable) {
        "threw ${t.javaClass.simpleName}: ${t.message}"
    }
    when (e) {
        null -> println("  PASS $name")
        else -> {
            println("  FAIL $name: $e")
            failures.add("$name: $e")
        }
    }
}

// ---------------------------------------------------------------------------
// The suite
// ---------------------------------------------------------------------------

private fun runSuite(): Int {
    val f = fixtures()
    val failures = mutableListOf<String>()

    // The whole suite runs against the real KylinMask engine (SC8).
    val kmDir = System.getenv("KYLINMASK_DIR") ?: DEFAULT_KM_DIR
    Env.set("KYLINMASK_DIR", kmDir)

    // ----------------------------------------------------------------- E1
    expect(failures, "E2E-ENV-1 [core]") {
        val c = case(f, "envelope", 0)
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        logger.info(c.fieldStr("component")!!, c.fieldStr("message")!!, null)
        logger.flush()
        val lines = readAllLines(ws)
        assertEq(lines.size, 1, "one envelope line")
            ?: assertEnvelope(lines[0], get(c, "expected")!!)
    }

    expect(failures, "E2E-ENV-2 [full]") {
        val c = case(f, "envelope", 1)
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        logger.warn(
            c.fieldStr("component")!!,
            c.fieldStr("message")!!,
            toJava(get(c, "fields")) as? Map<String, Any?>,
        )
        logger.flush()
        val lines = readAllLines(ws)
        assertEq(lines.size, 1, "one envelope line")
            ?: assertEnvelope(lines[0], get(c, "expected")!!)
            ?: assertEq(get(get(lines[0], "fields"), "nested"), get(get(c, "fields"), "nested"), "nested fields preserved")
            ?: assertTrue(matchesTimestamp(get(lines[0], "timestamp")?.str() ?: ""), "timestamp pattern")
    }

    // ----------------------------------------------------------------- E2
    expect(failures, "E2E-LVL-1 [core]") {
        val c = case(f, "level-gate", 0)
        val ws = workspace()
        withEnv(listOf("KYLIN_LOG_LEVEL" to "info")) {
            val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
            val calls = get(c, "calls")!!.arr()!!
            for (call in calls) {
                logger.log(
                    call.fieldStr("level")!!,
                    call.fieldStr("component")!!,
                    call.fieldStr("message")!!,
                    null,
                )
            }
            logger.flush()
            val lines = readAllLines(ws)
            for (call in calls) {
                val msg = call.fieldStr("message")!!
                val present = lines.any { get(it, "message")?.str() == msg }
                val emitted = get(call, "emitted")?.let { it as? JsonValue.Bool }?.value ?: false
                assertEq(present, emitted, "$msg emitted=$emitted")?.let { return@withEnv it }
            }
            null
        }
    }

    expect(failures, "E2E-LVL-2 [full]") {
        val c = case(f, "level-gate", 1)
        val ws = workspace()
        val logger = init(
            InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false, level = "warn"),
        )
        val calls = get(c, "calls")!!.arr()!!
        logger.debug(calls[0].fieldStr("component")!!, calls[0].fieldStr("message")!!, null)
        logger.flush()
        assertEq(readAllLines(ws).size, 0, "debug dropped under warn gate")?.let { return@expect it }
        logger.setLevel("debug")
        logger.debug(calls[0].fieldStr("component")!!, calls[0].fieldStr("message")!!, null)
        logger.trace(calls[1].fieldStr("component")!!, calls[1].fieldStr("message")!!, null)
        logger.flush()
        val lines = readAllLines(ws)
        val m0 = calls[0].fieldStr("message")!!
        val m1 = calls[1].fieldStr("message")!!
        assertTrue(lines.any { get(it, "message")?.str() == m0 }, "debug emitted after set_level")
            ?: assertTrue(!lines.any { get(it, "message")?.str() == m1 }, "trace still dropped")
    }

    expect(failures, "E2E-LVL-3 [full]") {
        val c = case(f, "level-gate", 2)
        val mapped = LevelGate.mapNative(c.fieldStr("unknown_level")!!)
        assertEq(mapped, c.fieldStr("expect_maps_to"), "map_native")
            ?: assertTrue(
                get(f, "envelope_levels")!!.arr()!!.any { it.str() == mapped },
                "no invented level",
            )
    }

    // ----------------------------------------------------------------- E3
    expect(failures, "E2E-TRC-1 [core]") {
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        val tid = "a".repeat(32)
        logger.withTrace(tid, null) { logger.info("app", "inside", null) }
        logger.info("app", "outside", null)
        logger.flush()
        val lines = readAllLines(ws)
        val inside = lines.find { get(it, "message")?.str() == "inside" } ?: return@expect "inside line present"
        val outside = lines.find { get(it, "message")?.str() == "outside" } ?: return@expect "outside line present"
        assertEq(get(inside, "trace_id"), JsonValue.Str(tid), "inside trace_id")
            ?: assertEq(get(inside, "span_id"), JsonValue.Null, "inside span_id")
            ?: assertEq(get(outside, "trace_id"), JsonValue.Null, "outside trace_id")
            ?: assertEq(get(outside, "span_id"), JsonValue.Null, "outside span_id")
    }

    expect(failures, "E2E-TRC-2 [full]") {
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        assertEq(TraceContext.propagationHeader(), "X-Trace-Id", "single-sourced header name")
            ?: run {
                val tid = "b".repeat(32)
                val span = "c".repeat(16)
                logger.withTrace(tid, span) { logger.info("server", "handled request", null) }
                logger.flush()
                val line = readAllLines(ws)
                    .find { get(it, "message")?.str() == "handled request" }
                    ?: return@expect "server line present"
                assertEq(get(line, "trace_id"), JsonValue.Str(tid), "server trace_id")
                    ?: assertEq(get(line, "span_id"), JsonValue.Str(span), "server span_id")
            }
    }

    expect(failures, "E2E-TRC-3 [full]") {
        val c = case(f, "trace-context", 1)
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        val tid = "d".repeat(32)
        val childSpan = c.fieldStr("child_span_id")!!
        logger.withTrace(tid, null) {
            logger.withTrace(tid, childSpan) { logger.info("app", "nested", null) }
        }
        logger.flush()
        val line = readAllLines(ws)
            .find { get(it, "message")?.str() == "nested" }
            ?: return@expect "nested line present"
        assertEq(get(line, "trace_id"), JsonValue.Str(tid), "nested trace_id")
            ?: assertEq(get(line, "span_id"), JsonValue.Str(childSpan), "nested span_id")
    }

    // ----------------------------------------------------------------- E4
    expect(failures, "E2E-DEV-1 [core]") {
        val ws = workspace()
        val configDir = File(ws, "config")
        fun probe(): String {
            val out = spawnChild(
                "device_probe",
                listOf("KYLIN_CONFIG_DIR" to configDir.absolutePath),
            ).stdout
            val idx = out.indexOf("DEVICE:")
            if (idx < 0) error("device probe output")
            return out.substring(idx + "DEVICE:".length).trim()
        }
        val id1 = probe()
        val id2 = probe()
        assertTrue(matchesDeviceId(id1), "device_id pattern")
            ?: assertEq(id2, id1, "same persisted device_id across processes")
    }

    expect(failures, "E2E-DEV-2 [full]") {
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        logger.info("app", "hello", null)
        logger.flush()
        val line = readAllLines(ws).firstOrNull() ?: return@expect "line present"
        assertTrue(matchesDeviceId(get(line, "device_id")?.str() ?: ""), "device_id pattern")
            ?: run {
                val host = System.getenv("COMPUTERNAME")
                    ?: System.getenv("HOSTNAME")
                    ?: ""
                // HOSTNAME is a *shell* variable that is not exported on macOS
                // and on most non-bash shells, so it resolves to "" and every
                // string contains "" — an unguarded check reports a false leak.
                // Assert only when the machine name is actually known.
                if (host.isEmpty()) null
                else noRaw(Json.write(line), listOf(host), "device-id")
            }
    }

    // ----------------------------------------------------------------- E5
    expect(failures, "E2E-RED-1 [core]") {
        val c = case(f, "redaction", 0)
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        logger.info(
            c.fieldStr("component")!!,
            c.fieldStr("message")!!,
            toJava(get(c, "fields")) as? Map<String, Any?>,
        )
        logger.flush()
        val lines = readAllLines(ws)
        assertEq(lines.size, 1, "one line")
            ?: assertEnvelope(lines[0], get(c, "expected")!!)
            ?: noRaw(
                Json.write(lines[0]),
                get(c, "forbidden_raw_values")!!.arr()!!.mapNotNull { it.str() },
                "redaction",
            )
    }

    expect(failures, "E2E-RED-2 [core]") {
        val c = case(f, "redaction", 1)
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        logger.error(
            c.fieldStr("component")!!,
            c.fieldStr("message")!!,
            toJava(get(c, "fields")) as? Map<String, Any?>,
        )
        logger.flush()
        val joined = readAllLines(ws).joinToString("\n") { Json.write(it) }
        noRaw(
            joined,
            get(c, "forbidden_raw_values")!!.arr()!!.mapNotNull { it.str() },
            "no-leak",
        )
    }

    expect(failures, "E2E-RED-3 [full]") {
        val c = case(f, "redaction", 2)
        val ws = workspace()
        withEnv(listOf("KYLINMASK_DIR" to null, "KYLINMASK_PROFILE" to null)) {
            val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
            logger.info(
                c.fieldStr("component")!!,
                c.fieldStr("message")!!,
                toJava(get(c, "fields")) as? Map<String, Any?>,
            )
            logger.flush()
            val lines = readAllLines(ws)
            noRaw(lines.joinToString("\n") { Json.write(it) }, listOf("raw-secret-xyz"), "fail-closed")
                ?.let { return@withEnv it }
            for (l in lines) {
                val tok = get(get(l, "fields"), "token")?.str()
                if (tok != null) {
                    assertEq(tok, "***", "fail-closed placeholder")?.let { return@withEnv it }
                }
            }
            null
        }
    }

    // ----------------------------------------------------------------- E10
    expect(failures, "E2E-QUE-1 [core]") {
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        val burst = 200
        val t0 = System.nanoTime()
        for (i in 0 until burst) {
            logger.info("app", "burst-$i", null)
        }
        val elapsedMs = (System.nanoTime() - t0) / 1_000_000
        assertTrue(elapsedMs < 2000, "enqueue never blocks")
            ?: run {
                logger.flush()
                val stats = logger.queueStats()
                val lines = readAllLines(ws)
                assertEq(lines.size, burst - stats.dropped.toInt(), "oldest dropped counted")
                    ?: assertEq(stats.dropped, stats.overflowCount, "dropped == overflow_count")
            }
    }

    expect(failures, "E2E-QUE-2 [full]") {
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        for (i in 0 until 25) {
            logger.info("app", "flush-$i", null)
        }
        logger.flush()
        assertEq(readAllLines(ws).size, 25, "all flushed lines reached destination")
    }

    // ----------------------------------------------------------------- E6
    expect(failures, "E2E-ROT-1 [core]") {
        val c = case(f, "destinations-rotation", 0)
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = c.fieldStr("dest")!!, logDir = ws.absolutePath, testMode = false))
        for (i in 0 until 20) {
            logger.info("app", "rot-$i", null)
        }
        logger.flush()
        val keep = (get(c, "keep") as JsonValue.Num).toLong().toInt()
        val files = ws.listFiles()?.filter { isLogFile(it.name) } ?: emptyList()
        assertTrue(files.isNotEmpty(), "daily log file created")
            ?: assertTrue(files.size <= keep, "keep <= $keep")
            ?: assertTrue(readAllLines(ws).size >= 20, "all 20 lines landed")
    }

    expect(failures, "E2E-ROT-2 [full]") {
        val ws = workspace()
        val custom = File(ws, "custom-logs")
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = custom.absolutePath, testMode = false))
        logger.info("app", "custom dir", null)
        logger.flush()
        val today = isoDate(Instant.now())
        assertTrue(File(custom, "$SERVICE-$today.log").exists(), "override dir used")
    }

    // ----------------------------------------------------------------- E7
    expect(failures, "E2E-CTN-1 [core]") {
        val ws = workspace()
        val out = spawnChild(
            "ctn_console",
            listOf("KYLIN_CONTAINER" to "1", "KYLIN_CTN_DIR" to ws.absolutePath),
        ).stdout
        val envelopes = out.lineSequence()
            .mapNotNull { line ->
                try {
                    Json.parse(line.trim())
                } catch (t: Throwable) {
                    null
                }
            }
            .filter { get(it, "message")?.str() == "container line" }
            .toList()
        assertTrue(envelopes.isNotEmpty(), "envelope line on stdout")
            ?: assertTrue(
                !(ws.listFiles()?.any { isLogFile(it.name) } ?: false),
                "no log file created in container",
            )
    }

    expect(failures, "E2E-CTN-2 [full]") {
        val ws = workspace()
        val out = spawnChild(
            "ctn_fallback",
            listOf(
                "KYLIN_CONTAINER" to "1",
                "KYLIN_LOG_DEST" to "file",
                "KYLIN_CTN_DIR" to ws.absolutePath,
            ),
        ).stdout
        val envelopes = out.lineSequence()
            .mapNotNull { line ->
                try {
                    Json.parse(line.trim())
                } catch (t: Throwable) {
                    null
                }
            }
            .filter { get(it, "message")?.str() == "fallback line" }
            .toList()
        assertTrue(envelopes.isNotEmpty(), "record not lost — console fallback")
    }

    // ----------------------------------------------------------------- E8
    expect(failures, "E2E-TST-1 [core]") {
        val ws = workspace()
        val runId = "tst-${PathResolver.pid()}"
        val realDir = File(ws, "real-dir")
        val runRoot = File(PathResolver.tempDir(), "kylinlogger").resolve(runId)
        runRoot.deleteRecursively()
        withEnv(listOf("KYLIN_TEST_MODE" to "1", "KYLIN_TEST_RUN_ID" to runId)) {
            val logger = init(
                InitOptions(SERVICE, dest = "file", logDir = realDir.absolutePath, testMode = true),
            )
            logger.info("app", "test mode line", null)
            logger.flush()
            null
        }
        assertTrue(!realDir.exists(), "real log dir untouched")
            ?: assertTrue(runRoot.exists(), "temp run dir exists under {temp}/kylinlogger/")
    }

    expect(failures, "E2E-TST-2 [full]") {
        val c = case(f, "test-mode", 1)
        val runId = "tst-${PathResolver.pid()}"
        val runRoot = File(PathResolver.tempDir(), "kylinlogger").resolve(runId)
        runRoot.deleteRecursively()
        withEnv(listOf("KYLIN_TEST_MODE" to "1", "KYLIN_TEST_RUN_ID" to runId)) {
            val logger = init(InitOptions(SERVICE, testMode = true))
            logger.info("app", "masked in test", toJava(get(c, "fields")) as? Map<String, Any?>)
            logger.flush()
            null
        }
        val text = readAllLines(runRoot).joinToString("\n") { Json.write(it) }
        noRaw(text, listOf("test-secret-1", "13800000000"), "test-mode redaction")
    }

    // ----------------------------------------------------------------- E11
    expect(failures, "E2E-BST-1 [core]") {
        val ws = workspace()
        val logger = init(InitOptions(SERVICE, dest = "file", logDir = ws.absolutePath, testMode = false))
        // exactly the app's pre-existing statements — only init changed (ACR-9)
        logger.info("app", "user updated", null)
        logger.error("app", "boom", mapOf("code" to 500))
        logger.flush()
        val lines = readAllLines(ws)
        assertEq(lines.size, 2, "two lines")
            ?: assertEq(get(lines[0], "message")?.str(), "user updated", "line 0 message")
            ?: assertEq(get(lines[1], "message")?.str(), "boom", "line 1 message")
            ?: assertEq(get(get(lines[1], "fields"), "code"), JsonValue.Num.I64(500), "fields.code")
            ?: run {
                for (l in lines) {
                    for (field in ENVELOPE_FIELDS) {
                        assertTrue(get(l, field) != null, "line has field $field")?.let { return@run it }
                    }
                }
                null
            }
    }

    expect(failures, "E2E-BST-2 [full]") {
        val runId = "tst-${PathResolver.pid()}"
        val runRoot = File(PathResolver.tempDir(), "kylinlogger").resolve(runId)
        runRoot.deleteRecursively()
        withEnv(
            listOf(
                "KYLIN_TEST_MODE" to "1",
                "KYLIN_TEST_RUN_ID" to runId,
                "KYLIN_LOG_LEVEL" to null,
                "KYLIN_LOG_DEST" to null,
            ),
        ) {
            val logger = init(InitOptions(SERVICE))
            logger.info("app", "defaults work", null)
            logger.debug("app", "dropped at info gate", null)
            logger.flush()
            null
        }
        val lines = readAllLines(runRoot)
        val hit = lines.find { get(it, "message")?.str() == "defaults work" }
            ?: return@expect "default init logs via env-derived dest"
        assertEq(get(hit, "level")?.str(), "INFO", "default level = info")
            ?: assertTrue(
                !lines.any { get(it, "message")?.str() == "dropped at info gate" },
                "info gate default",
            )
    }

    expect(failures, "E2E-BST-3 [full]") {
        // one-way dependency: KylinLogger imports KylinMask; no reverse import.
        val kmRoot = System.getenv("KYLINMASK_DIR") ?: return@expect "KYLINMASK_DIR unset"
        val root = File(kmRoot)
        val skip = setOf("target", "node_modules", ".git")
        var scanned = 0
        val stack = ArrayDeque<File>()
        stack.addLast(root)
        while (stack.isNotEmpty()) {
            if (scanned > 300) break
            val d = stack.removeLast()
            val children = d.listFiles() ?: continue
            for (p in children) {
                val name = p.name
                if (p.isDirectory) {
                    if (name in skip) continue
                    stack.addLast(p)
                } else if (name.endsWith(".rs") || name.endsWith(".toml") || name.endsWith(".go") ||
                    name.endsWith(".py") || name.endsWith(".ts") || name.endsWith(".js") || name.endsWith(".json")
                ) {
                    val text = try {
                        p.readText()
                    } catch (t: Throwable) {
                        continue
                    }
                    if (text.lowercase().contains("kylinlogger")) {
                        return@expect "reverse import in ${p.absolutePath}"
                    }
                    scanned++
                }
            }
        }
        assertTrue(scanned > 0, "KylinMask sources scanned")
    }

    // -----------------------------------------------------------------
    println()
    return if (failures.isEmpty()) {
        println("KOTLIN CONFORMANCE: ALL GREEN")
        0
    } else {
        println("KOTLIN CONFORMANCE: ${failures.size} FAILED")
        for (ff in failures) {
            println("  - $ff")
        }
        1
    }
}

fun main(args: Array<String>) {
    val mode = System.getenv("KYLIN_CONFORM_CHILD")
    if (mode != null) {
        childMain(mode)
        return
    }
    exitProcess(runSuite())
}

/** Shortcut: string field of a fixture case. */
private fun JsonValue.fieldStr(k: String): String? = get(this, k)?.str()
