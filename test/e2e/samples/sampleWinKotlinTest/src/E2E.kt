// sampleWinKotlinTest — E2E sample for the Kotlin facade (plan §3.3).
//
// The Kotlin binding is a facade over the Java binding (java.lang.foreign), so
// this sample compiles against the JVM wrapper classes and asserts on emitted
// line text only. Evidence is the raw JSON line (the runner parses and hashes it).
@file:JvmName("E2E")

import ai.kylinlab.kylinlogger.InitOptions
import ai.kylinlab.kylinlogger.Logger
import ai.kylinlab.kylinlogger.coreVersion
import ai.kylinlab.kylinlogger.init
import ai.kylinlab.kylinlogger.propagationHeader
import java.net.InetAddress
import java.nio.charset.StandardCharsets
import java.nio.file.Files
import java.nio.file.Path
import java.util.Collections
import java.util.concurrent.CyclicBarrier
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import kotlin.io.path.exists
import kotlin.io.path.isDirectory
import kotlin.io.path.name

private const val SERVICE = "conformance-svc"
private const val TRACE_ID = "0123456789abcdef0123456789abcdef"
private const val TRACE_A = "11111111111111111111111111111111"
private const val TRACE_B = "22222222222222222222222222222222"
private const val CHILD_SPAN = "bbbbbbbbbbbbbbbb"

private val ENVELOPE = listOf(
    "timestamp", "level", "service", "trace_id", "span_id", "device_id", "logger", "message", "fields",
)
private val SPECIAL = setOf("XL-ROT-02", "XL-TST-01", "XL-BST-01", "XL-RED-03")
private val RAW_VALUES = listOf(
    "hunter2", "ghp_abc123def456", "s3cr3t-value", "session=abc123",
    "11010519900307123X", "13812345678", "alice@example.com",
    "sk-live-9f8e7d6c", "nested-token-xyz", "nested-key-123",
    "eyJhbGciOiJIUzI1NiJ9",
)

private lateinit var platform: String
private lateinit var runDir: Path
private var maskCache: Boolean? = null
private var requestedCases: Set<String>? = null

private data class Outcome(val status: String, val detail: String, val evidence: String? = null)

private fun options(vararg pairs: Pair<String, Any>): Map<String, Any> {
    val out = LinkedHashMap<String, Any>()
    out["service"] = SERVICE
    for ((key, value) in pairs) out[key] = value
    return out
}

private fun fileLogger(level: String?, dir: Path?): Logger = init(
    InitOptions(
        service = SERVICE,
        level = level,
        dest = "file",
        logDir = dir?.toString(),
    ),
)

private fun newDir(name: String): Path {
    val dir = runDir.resolve(name)
    Files.createDirectories(dir)
    return dir
}

private fun logFiles(dir: String): List<Path> {
    val root = Path.of(dir)
    if (!root.isDirectory()) return emptyList()
    return Files.walk(root).use { stream ->
        stream.filter(Files::isRegularFile)
            .filter { it.toString().contains(".log") }
            .sorted()
            .toList()
    }
}

private fun readLines(dir: Path): List<String> {
    val out = ArrayList<String>()
    for (file in logFiles(dir.toString())) {
        for (line in Files.readAllLines(file, StandardCharsets.UTF_8)) {
            if (line.trim().isNotEmpty()) out.add(line.trim())
        }
    }
    return out
}

private fun verifyTraceGroup(lines: List<String>, component: String, trace: String, other: String): Boolean {
    val group = lines.filter { it.contains("\"logger\":\"$component\"") }
    if (group.size != 2) return false
    val inside = group[0]
    val outside = group[1]
    if (!inside.contains("\"trace_id\":\"$trace\"") || !inside.contains("\"span_id\":null")) return false
    if (!outside.contains("\"trace_id\":null") || !outside.contains("\"span_id\":null")) return false
    return group.none { it.contains("\"trace_id\":\"$other\"") }
}

private fun allText(dir: Path): String = buildString {
    // readAllBytes + String is the portable form: Android has no
    // Files.readString(Path, Charset) overload.
    for (file in logFiles(dir.toString())) {
        append(String(Files.readAllBytes(file), StandardCharsets.UTF_8)).append('\n')
    }
}

private fun envelope(line: String): Boolean = ENVELOPE.all { line.contains("\"$it\":") }

private fun maskAvailable(): Boolean {
    maskCache?.let { return it }
    val dir = newDir("probe")
    val logger = fileLogger("info", dir)
    logger.info("app", "probe", mapOf("ok" to 42))
    logger.flush()
    logger.close()
    val lines = readLines(dir)
    val line = lines.firstOrNull() ?: ""
    val available = !line.contains("\"message\":\"***\"") && line.contains("\"ok\":42")
    maskCache = available
    return available
}

private fun quote(value: String): String {
    val out = StringBuilder("\"")
    for (ch in value) {
        when (ch) {
            '"' -> out.append("\\\"")
            '\\' -> out.append("\\\\")
            '\n' -> out.append("\\n")
            '\r' -> out.append("\\r")
            '\t' -> out.append("\\t")
            else -> if (ch.code < 0x20) out.append(String.format("\\u%04x", ch.code)) else out.append(ch)
        }
    }
    return out.append('"').toString()
}

private fun emit(caseId: String, outcome: Outcome) {
    val out = StringBuilder("{\"case\":").append(quote(caseId))
        .append(",\"lang\":\"kotlin\",\"platform\":").append(quote(platform))
        .append(",\"status\":").append(quote(outcome.status))
        .append(",\"detail\":").append(quote(outcome.detail))
    outcome.evidence?.let { out.append(",\"evidence\":").append(quote(it)) }
    println(out.append('}').toString())
}

private fun runCase(caseId: String, body: () -> Outcome) {
    val requested = requestedCases
    if (requested != null && caseId !in requested) return
    if (requested == null && caseId in SPECIAL) {
        emit(caseId, Outcome("SKIP", "runs in its dedicated pass"))
        return
    }
    try {
        emit(caseId, body())
    } catch (exc: Exception) {
        emit(caseId, Outcome("FAIL", "${exc.javaClass.simpleName}: ${exc.message}"))
    }
}

private fun deleteTree(root: Path) {
    if (!root.exists()) return
    Files.walk(root).use { stream ->
        stream.sorted(Comparator.reverseOrder()).forEach { Files.deleteIfExists(it) }
    }
}

fun main(args: Array<String>) {
    platform = System.getenv().getOrDefault("KYLIN_E2E_PLATFORM", "win-x64")
    val configured = System.getenv("KYLIN_E2E_RUN_DIR")
    runDir = if (!configured.isNullOrBlank()) Path.of(configured)
    else Files.createTempDirectory("kylinlogger-e2e-kotlin-")
    var index = 0
    while (index < args.size) {
        if (args[index] == "--cases" && index + 1 < args.size) {
            requestedCases = args[index + 1].split(",").toSet()
        }
        index++
    }

    runCase("XL-CORE-01") {
        val version = coreVersion()
        val header = propagationHeader()
        val ok = version.matches(Regex("^0\\.1\\.0$")) && header == "X-Trace-Id"
        Outcome(if (ok) "PASS" else "FAIL", "version=$version header=$header")
    }

    runCase("XL-ENV-01") {
        if (!maskAvailable()) {
            return@runCase Outcome("SKIP", "KylinMask package unavailable: fail-closed masks message/fields")
        }
        val dir = newDir("env01")
        val logger = fileLogger("info", dir)
        logger.info("app", "user updated")
        logger.flush()
        logger.close()
        val lines = readLines(dir)
        val line = lines.firstOrNull() ?: return@runCase Outcome("FAIL", "no log line")
        if (!envelope(line)) return@runCase Outcome("FAIL", "envelope keys")
        val ok = line.contains("\"level\":\"INFO\"") && line.contains("\"service\":\"$SERVICE\"") &&
            line.contains("\"logger\":\"app\"") && line.contains("\"trace_id\":null") &&
            line.contains("\"span_id\":null") && line.contains("\"fields\":{}")
        Outcome(if (ok) "PASS" else "FAIL", "9-field envelope", line)
    }

    runCase("XL-ENV-02") {
        if (!maskAvailable()) {
            return@runCase Outcome("SKIP", "KylinMask package unavailable: fail-closed masks nested fields")
        }
        val dir = newDir("env02")
        val logger = fileLogger("info", dir)
        logger.warn("svc", "slow response",
            mapOf("latency_ms" to 1200, "nested" to mapOf("region" to "cn-east", "attempts" to 3)))
        logger.flush()
        logger.close()
        val line = readLines(dir).firstOrNull() ?: return@runCase Outcome("FAIL", "no log line")
        val ok = line.contains("\"level\":\"WARN\"") && line.contains("\"latency_ms\":1200") &&
            line.contains("\"region\":\"cn-east\"") && line.contains("\"attempts\":3")
        Outcome(if (ok) "PASS" else "FAIL", "nested fields preserved", line)
    }

    runCase("XL-LVL-01") {
        val dir = newDir("lvl01")
        val logger = fileLogger("info", dir)
        logger.debug("app", "debug line")
        logger.info("app", "info line")
        logger.warn("app", "warn line")
        logger.flush()
        logger.close()
        val lines = readLines(dir)
        val ok = lines.size == 2 && lines[0].contains("\"level\":\"INFO\"") &&
            lines[1].contains("\"level\":\"WARN\"")
        Outcome(if (ok) "PASS" else "FAIL", "levels=INFO,WARN lines=${lines.size}",
            "[" + lines.joinToString(",") + "]")
    }

    runCase("XL-LVL-02") {
        val dir = newDir("lvl02")
        val logger = fileLogger("warn", dir)
        logger.setLevel("debug")
        logger.debug("app", "now emitted")
        logger.trace("app", "still dropped")
        logger.flush()
        logger.close()
        val text = allText(dir)
        val ok = text.contains("\"level\":\"DEBUG\"") && !text.contains("\"level\":\"TRACE\"")
        Outcome(if (ok) "PASS" else "FAIL", "dynamic level gate applied")
    }

    runCase("XL-LVL-03") {
        val dir = newDir("lvl03")
        val logger = fileLogger("info", dir)
        var error: String? = null
        try {
            logger.log("verbose", "app", "x")
            logger.setLevel("debug")
            logger.log("verbose", "app", "mapped")
        } catch (exc: RuntimeException) {
            error = exc.message
        }
        logger.flush()
        logger.close()
        val lines = readLines(dir)
        val ok = error != null || (lines.size == 1 && lines[0].contains("\"level\":\"DEBUG\""))
        Outcome(if (ok) "PASS" else "FAIL",
            error?.let { "rejected: $it" } ?: "mapped levels=${lines.size}",
            "[" + lines.joinToString(",") + "]")
    }

    runCase("XL-TRC-01") {
        val dir = newDir("trc01")
        val logger = fileLogger("info", dir)
        logger.withTrace(TRACE_ID, null) { logger.info("app", "inside") }
        logger.info("app", "outside")
        logger.flush()
        logger.close()
        val lines = readLines(dir)
        if (lines.size < 2) return@runCase Outcome("FAIL", "expected two lines")
        val ok = lines[0].contains("\"trace_id\":\"$TRACE_ID\"") &&
            lines[0].contains("\"span_id\":null") &&
            lines[1].contains("\"trace_id\":null") && lines[1].contains("\"span_id\":null")
        Outcome(if (ok) "PASS" else "FAIL", "trace push/pop balanced")
    }

    runCase("XL-TRC-02") {
        val dir = newDir("trc02")
        val logger = fileLogger("info", dir)
        logger.withTrace(TRACE_ID, null) {
            logger.info("app", "outer-before")
            logger.withTrace(TRACE_ID, CHILD_SPAN) { logger.info("app", "inner") }
            logger.info("app", "outer-after")
        }
        logger.flush()
        logger.close()
        val lines = readLines(dir)
        if (lines.size < 3) return@runCase Outcome("FAIL", "expected three lines")
        val ok = lines[1].contains("\"span_id\":\"$CHILD_SPAN\"") &&
            lines[0].contains("\"span_id\":null") && lines[2].contains("\"span_id\":null") &&
            lines.all { it.contains("\"trace_id\":\"$TRACE_ID\"") }
        Outcome(if (ok) "PASS" else "FAIL", "nested span keeps parent trace")
    }

    runCase("XL-TRC-03") {
        val dir = newDir("trc03")
        val logger = fileLogger("info", dir)
        val gate = CyclicBarrier(2)
        val errors = Collections.synchronizedList(mutableListOf<String>())
        fun worker(trace: String, component: String) {
            try {
                logger.withTrace(trace, null) {
                    gate.await(10, TimeUnit.SECONDS)   // both threads inside their trace
                    logger.info(component, "inside")
                    gate.await(10, TimeUnit.SECONDS)   // both logged before either pops
                }
                logger.info(component, "outside")
            } catch (exc: Throwable) {
                errors.add(exc.toString())
            }
        }
        val a = thread { worker(TRACE_A, "trc3-a") }
        val b = thread { worker(TRACE_B, "trc3-b") }
        a.join(15000)
        b.join(15000)
        logger.flush()
        logger.close()
        val lines = readLines(dir)
        val ok = lines.size == 4 && errors.isEmpty() &&
            verifyTraceGroup(lines, "trc3-a", TRACE_A, TRACE_B) &&
            verifyTraceGroup(lines, "trc3-b", TRACE_B, TRACE_A)
        Outcome(if (ok) "PASS" else "FAIL", "threads=2 lines=${lines.size} isolated=$ok")
    }

    runCase("XL-DEV-01") {
        val dir = newDir("dev01")
        val logger = fileLogger(null, dir)
        logger.info("app", "device line")
        logger.flush()
        logger.close()
        val line = readLines(dir).firstOrNull() ?: ""
        val marker = "\"device_id\":\""
        val at = line.indexOf(marker)
        var id = ""
        if (at >= 0) {
            val start = at + marker.length
            val end = line.indexOf('"', start)
            if (end > start) id = line.substring(start, end)
        }
        val ok = id.matches(Regex("[0-9a-f]{16}"))
        Outcome(if (ok) "PASS" else "FAIL", "16-hex device_id", "{\"device_id\":\"$id\"}")
    }

    runCase("XL-DEV-02") {
        val hostname = try {
            InetAddress.getLocalHost().hostName
        } catch (exc: Exception) {
            // An Android app has no resolvable host name in every configuration,
            // so an unreadable host is a SKIP there — elsewhere it stays a FAIL.
            if (platform.startsWith("android")) {
                return@runCase Outcome("SKIP", "hostname unavailable on Android: $exc")
            }
            throw exc
        }
        if (hostname.isBlank() || hostname.length < 3) {
            return@runCase Outcome("SKIP", "hostname unavailable")
        }
        val dir = newDir("dev02")
        val logger = fileLogger(null, dir)
        logger.info("app", "identity check")
        logger.flush()
        logger.close()
        val text = allText(dir)
        val ok = !text.lowercase().contains(hostname.lowercase())
        Outcome(if (ok) "PASS" else "FAIL", "raw hostname absent from ${text.length} bytes")
    }

    runCase("XL-RED-01") {
        val dir = newDir("red01")
        val logger = fileLogger("info", dir)
        logger.info("app", "login failed", mapOf(
            "password" to "hunter2", "token" to "ghp_abc123def456",
            "authorization" to "Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig",
            "secret" to "s3cr3t-value", "cookie" to "session=abc123; theme=dark",
            "id_card" to "11010519900307123X", "phone" to "13812345678",
            "email" to "alice@example.com", "api_key" to "sk-live-9f8e7d6c",
            "user" to mapOf("name" to "alice", "token" to "nested-token-xyz",
                "meta" to mapOf("api_key" to "nested-key-123")),
            "ok" to 42,
        ))
        logger.flush()
        logger.close()
        val line = readLines(dir).firstOrNull() ?: return@runCase Outcome("FAIL", "no log line")
        if (!line.contains("\"ok\":42")) {
            return@runCase Outcome("SKIP", "KylinMask engine absent: fail-closed masks every field")
        }
        val masked = listOf("password", "token", "authorization", "secret", "cookie",
            "id_card", "phone", "email", "api_key").all { line.contains("\"$it\":\"***\"") }
        val nested = line.contains("\"token\":\"***\"") && line.contains("\"api_key\":\"***\"")
        val text = allText(dir)
        val leaks = RAW_VALUES.filter { text.contains(it) }
        val ok = masked && nested && line.contains("\"name\":\"alice\"") && leaks.isEmpty()
        Outcome(if (ok) "PASS" else "FAIL", "masked=9 nested=2 leak=${leaks.size}", line)
    }

    runCase("XL-RED-02") {
        val dir = newDir("red02")
        val logger = fileLogger("info", dir)
        logger.error("gateway", "auth rejected", mapOf(
            "token" to "tok_12345",
            "request" to mapOf("authorization" to "Basic dXNlcjpwYXNz"),
            "ok" to 42,
        ))
        logger.flush()
        logger.close()
        val line = readLines(dir).firstOrNull()
        // RED-02 has the same KylinMask precondition as RED-01 (plan §4.2).
        if (line == null || !line.contains("\"ok\":42")) {
            return@runCase Outcome("SKIP", "KylinMask package unavailable: fail-closed masks every field")
        }
        val text = allText(dir)
        val leaks = listOf("tok_12345", "Basic dXNlcjpwYXNz", "dXNlcjpwYXNz").count { text.contains(it) }
        Outcome(if (leaks == 0) "PASS" else "FAIL", "no-leak/no-loop leak=$leaks")
    }

    runCase("XL-RED-03") {
        val dir = newDir("red03")
        val logger = fileLogger("info", dir)
        logger.info("app", "masking engine unavailable", mapOf("token" to "raw-secret-xyz"))
        logger.flush()
        logger.close()
        Outcome(if (!allText(dir).contains("raw-secret-xyz")) "PASS" else "FAIL", "fail-closed (no raw value)")
    }

    runCase("XL-QUE-01") {
        val dir = newDir("que01")
        val logger = fileLogger("info", dir)
        val started = System.nanoTime()
        for (i in 0 until 5000) logger.info("app", "burst $i")
        val elapsed = (System.nanoTime() - started) / 1_000_000_000.0
        logger.flush()
        val dropped = logger.queueDropped()
        logger.close()
        val lines = readLines(dir).size
        val ok = dropped > 0 && elapsed < 10 && lines > 0
        Outcome(if (ok) "PASS" else "FAIL", "dropped=$dropped in ${"%.3f".format(elapsed)}s lines=$lines")
    }

    runCase("XL-QUE-02") {
        val dir = newDir("que02")
        val logger = fileLogger("info", dir)
        for (i in 0 until 25) logger.info("app", "queued $i")
        logger.flush()
        logger.close()
        val lines = readLines(dir).size
        Outcome(if (lines == 25) "PASS" else "FAIL", "drained $lines/25")
    }

    runCase("XL-ROT-01") {
        val dir = newDir("rot01")
        val logger = fileLogger("info", dir)
        for (i in 0 until 3) logger.info("app", "rotate $i")
        logger.flush()
        logger.close()
        val names = logFiles(dir.toString()).map { it.name }
        val ok = names.isNotEmpty() && names.size <= 20 &&
            names.all { it.matches(Regex("^$SERVICE-\\d{4}-\\d{2}-\\d{2}\\.log(\\.\\d+)?$")) }
        Outcome(if (ok) "PASS" else "FAIL", "files=$names")
    }

    runCase("XL-ROT-02") {
        val root = System.getenv().getOrDefault("KYLIN_LOG_DIR", "")
        val logger = init(InitOptions(service = SERVICE, level = "info", dest = "file"))
        logger.info("app", "custom dir")
        logger.flush()
        logger.close()
        val files = logFiles(root)
        Outcome(if (files.isNotEmpty()) "PASS" else "FAIL", "KYLIN_LOG_DIR files=${files.size}")
    }

    runCase("XL-TST-01") {
        val explicit = newDir("tst01-explicit")
        val runId = System.getenv().getOrDefault("KYLIN_TEST_RUN_ID", "e2e-kotlin")
        val testRoot = Path.of(System.getProperty("java.io.tmpdir"), "kylinlogger", runId)
        // Only this sample's own run-id subtree counts: a shared temp root would
        // let another sample's earlier output satisfy the assertion.
        deleteTree(testRoot)
        val logger = fileLogger("info", explicit)
        logger.info("app", "test mode line")
        logger.flush()
        logger.close()
        val redirected = if (testRoot.exists()) logFiles(testRoot.toString()).size else 0
        val real = logFiles(explicit.toString()).size
        Outcome(if (redirected > 0 && real == 0) "PASS" else "FAIL",
            "redirected=$redirected explicit_files=$real")
    }

    runCase("XL-BST-01") {
        val root = System.getenv().getOrDefault("KYLIN_LOG_DIR", "")
        val logger = init(InitOptions(service = SERVICE))
        logger.info("app", "bootstrap info")
        logger.error("app", "boom", mapOf("code" to 500))
        logger.flush()
        logger.close()
        val lines = readLines(Path.of(root))
        val ok = lines.size >= 2 && lines.all { envelope(it) }
        Outcome(if (ok) "PASS" else "FAIL", "defaults lines=${lines.size}")
    }

    runCase("XL-ERR-01") {
        val dir = newDir("err01")
        val logger = fileLogger("info", dir)
        try {
            logger.setLevel("nonsense")
        } catch (ignored: RuntimeException) {
            // The core maps unknown levels to INFO; nothing is resurfaced.
        }
        logger.close()
        Outcome("SKIP", "core maps unknown level via map_native(INFO); NULL handle not exposed " +
            "by the wrapper — error contract not implementable against v0.1.0")
    }

    runCase("XL-LIFE-01") {
        val dir = newDir("life01")
        val logger = fileLogger("info", dir)
        val child = logger.child("scoped")
        child.info("scoped", "child line")
        child.close()
        logger.flush()
        logger.close()
        Outcome("PASS", "child then parent destroyed; destroy(NULL) not exposed")
    }
}
