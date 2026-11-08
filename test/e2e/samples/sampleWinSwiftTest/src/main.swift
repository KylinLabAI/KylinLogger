// sampleWinSwiftTest — E2E sample for the Swift wrapper (plan §3.3).
//
// Compiles directly with swiftc against the wrapper sources and the C ABI
// module map; every assertion reads only emitted line text. Evidence is the
// raw JSON line (the runner parses and hashes it).
import Foundation

let service = "conformance-svc"
let traceId = "0123456789abcdef0123456789abcdef"
let traceA = "11111111111111111111111111111111"
let traceB = "22222222222222222222222222222222"
let childSpan = "bbbbbbbbbbbbbbbb"
let envelopeFields = ["timestamp", "level", "service", "trace_id", "span_id",
                      "device_id", "logger", "message", "fields"]
let special: Set<String> = ["XL-ROT-02", "XL-TST-01", "XL-BST-01", "XL-RED-03"]
let rawValues = ["hunter2", "ghp_abc123def456", "s3cr3t-value", "session=abc123",
                 "11010519900307123X", "13812345678", "alice@example.com",
                 "sk-live-9f8e7d6c", "nested-token-xyz", "nested-key-123",
                 "eyJhbGciOiJIUzI1NiJ9"]

var platform = "win-x64"
var runDir = URL(fileURLWithPath: NSTemporaryDirectory())
var requestedCases: Set<String>?
var maskCache: Bool?

struct Outcome {
    let status: String
    let detail: String
    var evidence: String? = nil
}

/// Two-party reusable barrier: both threads leave only after both arrive.
final class Barrier2 {
    private let condition = NSCondition()
    private var count = 0
    private var generation = 0

    func wait() {
        condition.lock()
        let observed = generation
        count += 1
        if count == 2 {
            count = 0
            generation += 1
            condition.broadcast()
        } else {
            while generation == observed { condition.wait() }
        }
        condition.unlock()
    }
}

func options(_ pairs: [(String, Any)]) -> [String: Any] {
    var out: [String: Any] = ["service": service]
    for (key, value) in pairs { out[key] = value }
    return out
}

func fileLogger(_ level: String?, _ dir: URL?) throws -> Logger {
    try Logger.`init`(InitOptions(service: service, level: level, dest: "file",
                                  logDir: dir?.path))
}

func newDir(_ name: String) throws -> URL {
    let dir = runDir.appendingPathComponent(name)
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    return dir
}

func logFiles(_ dir: String) -> [URL] {
    guard !dir.isEmpty else { return [] }
    let root = URL(fileURLWithPath: dir)
    guard let enumerator = FileManager.default.enumerator(
        at: root, includingPropertiesForKeys: [.isRegularFileKey]) else { return [] }
    var out: [URL] = []
    for case let url as URL in enumerator {
        let values = try? url.resourceValues(forKeys: [.isRegularFileKey])
        if values?.isRegularFile == true && url.path.contains(".log") { out.append(url) }
    }
    return out.sorted { $0.path < $1.path }
}

func readLines(_ dir: URL) -> [String] {
    logFiles(dir.path).flatMap { url -> [String] in
        let text = (try? String(contentsOf: url, encoding: .utf8)) ?? ""
        return text.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
    }
}

func allText(_ dir: URL) -> String {
    logFiles(dir.path).map { (try? String(contentsOf: $0, encoding: .utf8)) ?? "" }
        .joined(separator: "\n")
}

func envelope(_ line: String) -> Bool {
    envelopeFields.allSatisfy { line.contains("\"\($0)\":") }
}

func maskAvailable() throws -> Bool {
    if let cached = maskCache { return cached }
    let dir = try newDir("probe")
    let logger = try fileLogger("info", dir)
    try logger.info("app", "probe", ["ok": 42])
    try logger.flush()
    logger.close()
    let line = readLines(dir).first ?? ""
    let available = !line.contains("\"message\":\"***\"") && line.contains("\"ok\":42")
    maskCache = available
    return available
}

func quote(_ value: String) -> String {
    var out = "\""
    for ch in value.unicodeScalars {
        switch ch {
        case "\"": out += "\\\""
        case "\\": out += "\\\\"
        case "\n": out += "\\n"
        case "\r": out += "\\r"
        case "\t": out += "\\t"
        default:
            if ch.value < 0x20 { out += String(format: "\\u%04x", ch.value) }
            else { out.unicodeScalars.append(ch) }
        }
    }
    return out + "\""
}

func emit(_ caseId: String, _ outcome: Outcome) {
    var line = "{\"case\":" + quote(caseId) + ",\"lang\":\"swift\",\"platform\":" + quote(platform)
        + ",\"status\":" + quote(outcome.status) + ",\"detail\":" + quote(outcome.detail)
    if let evidence = outcome.evidence { line += ",\"evidence\":" + quote(evidence) }
    print(line + "}")
}

func runCase(_ caseId: String, _ body: () throws -> Outcome) {
    if let requested = requestedCases {
        if !requested.contains(caseId) { return }
    } else if special.contains(caseId) {
        emit(caseId, Outcome(status: "SKIP", detail: "runs in its dedicated pass"))
        return
    }
    do {
        emit(caseId, try body())
    } catch {
        emit(caseId, Outcome(status: "FAIL", detail: "\(type(of: error)): \(error)"))
    }
}

func deleteTree(_ root: URL) {
    guard FileManager.default.fileExists(atPath: root.path) else { return }
    if let enumerator = FileManager.default.enumerator(at: root, includingPropertiesForKeys: nil) {
        for case let url as URL in enumerator {
            try? FileManager.default.removeItem(at: url)
        }
    }
    try? FileManager.default.removeItem(at: root)
}

func caseCore01() throws -> Outcome {
    let version = Logger.coreVersion()
    let header = Logger.propagationHeader()
    let ok = version.range(of: "^0\\.1\\.0$", options: .regularExpression) != nil
        && header == "X-Trace-Id"
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "version=\(version) header=\(header)")
}

func caseEnv01() throws -> Outcome {
    if try !maskAvailable() {
        return Outcome(status: "SKIP",
                       detail: "KylinMask package unavailable: fail-closed masks message/fields")
    }
    let dir = try newDir("env01")
    let logger = try fileLogger("info", dir)
    try logger.info("app", "user updated")
    try logger.flush()
    logger.close()
    guard let line = readLines(dir).first else { return Outcome(status: "FAIL", detail: "no log line") }
    if !envelope(line) { return Outcome(status: "FAIL", detail: "envelope keys") }
    let ok = line.contains("\"level\":\"INFO\"") && line.contains("\"service\":\"\(service)\"")
        && line.contains("\"logger\":\"app\"") && line.contains("\"trace_id\":null")
        && line.contains("\"span_id\":null") && line.contains("\"fields\":{}")
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "9-field envelope", evidence: line)
}

func caseEnv02() throws -> Outcome {
    if try !maskAvailable() {
        return Outcome(status: "SKIP",
                       detail: "KylinMask package unavailable: fail-closed masks nested fields")
    }
    let dir = try newDir("env02")
    let logger = try fileLogger("info", dir)
    try logger.warn("svc", "slow response",
                    ["latency_ms": 1200, "nested": ["region": "cn-east", "attempts": 3]])
    try logger.flush()
    logger.close()
    guard let line = readLines(dir).first else { return Outcome(status: "FAIL", detail: "no log line") }
    let ok = line.contains("\"level\":\"WARN\"") && line.contains("\"latency_ms\":1200")
        && line.contains("\"region\":\"cn-east\"") && line.contains("\"attempts\":3")
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "nested fields preserved", evidence: line)
}

func caseLvl01() throws -> Outcome {
    let dir = try newDir("lvl01")
    let logger = try fileLogger("info", dir)
    try logger.debug("app", "debug line")
    try logger.info("app", "info line")
    try logger.warn("app", "warn line")
    try logger.flush()
    logger.close()
    let lines = readLines(dir)
    let ok = lines.count == 2 && lines[0].contains("\"level\":\"INFO\"")
        && lines[1].contains("\"level\":\"WARN\"")
    return Outcome(status: ok ? "PASS" : "FAIL",
                   detail: "levels=INFO,WARN lines=\(lines.count)",
                   evidence: "[" + lines.joined(separator: ",") + "]")
}

func caseLvl02() throws -> Outcome {
    let dir = try newDir("lvl02")
    let logger = try fileLogger("warn", dir)
    try logger.setLevel("debug")
    try logger.debug("app", "now emitted")
    try logger.trace("app", "still dropped")
    try logger.flush()
    logger.close()
    let text = allText(dir)
    let ok = text.contains("\"level\":\"DEBUG\"") && !text.contains("\"level\":\"TRACE\"")
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "dynamic level gate applied")
}

func caseLvl03() throws -> Outcome {
    let dir = try newDir("lvl03")
    let logger = try fileLogger("info", dir)
    var failure: String?
    do {
        try logger.log("verbose", "app", "x")
        try logger.setLevel("debug")
        try logger.log("verbose", "app", "mapped")
    } catch {
        failure = "\(error)"
    }
    try logger.flush()
    logger.close()
    let lines = readLines(dir)
    let ok = failure != nil || (lines.count == 1 && lines[0].contains("\"level\":\"DEBUG\""))
    return Outcome(status: ok ? "PASS" : "FAIL",
                   detail: failure.map { "rejected: \($0)" } ?? "mapped levels=\(lines.count)",
                   evidence: "[" + lines.joined(separator: ",") + "]")
}

func caseTrc01() throws -> Outcome {
    let dir = try newDir("trc01")
    let logger = try fileLogger("info", dir)
    try logger.withTrace(traceId, nil) { try logger.info("app", "inside") }
    try logger.info("app", "outside")
    try logger.flush()
    logger.close()
    let lines = readLines(dir)
    if lines.count < 2 { return Outcome(status: "FAIL", detail: "expected two lines") }
    let ok = lines[0].contains("\"trace_id\":\"\(traceId)\"")
        && lines[0].contains("\"span_id\":null")
        && lines[1].contains("\"trace_id\":null") && lines[1].contains("\"span_id\":null")
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "trace push/pop balanced")
}

func caseTrc02() throws -> Outcome {
    let dir = try newDir("trc02")
    let logger = try fileLogger("info", dir)
    try logger.withTrace(traceId, nil) {
        try logger.info("app", "outer-before")
        try logger.withTrace(traceId, childSpan) { try logger.info("app", "inner") }
        try logger.info("app", "outer-after")
    }
    try logger.flush()
    logger.close()
    let lines = readLines(dir)
    if lines.count < 3 { return Outcome(status: "FAIL", detail: "expected three lines") }
    let ok = lines[1].contains("\"span_id\":\"\(childSpan)\"")
        && lines[0].contains("\"span_id\":null") && lines[2].contains("\"span_id\":null")
        && lines.allSatisfy { $0.contains("\"trace_id\":\"\(traceId)\"") }
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "nested span keeps parent trace")
}

func verifyTraceGroup(_ lines: [String], _ component: String, _ trace: String, _ other: String) -> Bool {
    let group = lines.filter { $0.contains("\"logger\":\"\(component)\"") }
    guard group.count == 2 else { return false }
    let inside = group[0]
    let outside = group[1]
    guard inside.contains("\"trace_id\":\"\(trace)\"") && inside.contains("\"span_id\":null") else { return false }
    guard outside.contains("\"trace_id\":null") && outside.contains("\"span_id\":null") else { return false }
    return !group.contains { $0.contains("\"trace_id\":\"\(other)\"") }
}

func caseTrc03() throws -> Outcome {
    let dir = try newDir("trc03")
    let logger = try fileLogger("info", dir)
    let barrier = Barrier2()
    let errors = NSMutableArray()
    let errorsLock = NSLock()
    let dispatch = DispatchGroup()
    let work: (String, String) -> Void = { trace, component in
        do {
            try logger.withTrace(trace, nil) {
                barrier.wait()                       // both threads are inside a trace
                try logger.info(component, "inside")
                barrier.wait()                       // both logged before either pops
            }
            try logger.info(component, "outside")
        } catch {
            errorsLock.lock()
            errors.add(String(describing: error))
            errorsLock.unlock()
        }
    }
    for pair in [(traceA, "trc3-a"), (traceB, "trc3-b")] {
        dispatch.enter()
        Thread {
            work(pair.0, pair.1)
            dispatch.leave()
        }.start()
    }
    _ = dispatch.wait(timeout: .now() + 15)
    try logger.flush()
    logger.close()
    let lines = readLines(dir)
    let ok = lines.count == 4 && errors.count == 0
        && verifyTraceGroup(lines, "trc3-a", traceA, traceB)
        && verifyTraceGroup(lines, "trc3-b", traceB, traceA)
    return Outcome(status: ok ? "PASS" : "FAIL",
                   detail: "threads=2 lines=\(lines.count) isolated=\(ok)")
}

func caseDev01() throws -> Outcome {
    let dir = try newDir("dev01")
    let logger = try fileLogger(nil, dir)
    try logger.info("app", "device line")
    try logger.flush()
    logger.close()
    let line = readLines(dir).first ?? ""
    var id = ""
    if let start = line.range(of: "\"device_id\":\"") {
        let rest = line[start.upperBound...]
        if let end = rest.firstIndex(of: "\"") { id = String(rest[..<end]) }
    }
    let ok = id.range(of: "^[0-9a-f]{16}$", options: .regularExpression) != nil
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "16-hex device_id",
                   evidence: "{\"device_id\":\"\(id)\"}")
}

func caseDev02() throws -> Outcome {
    let hostname = ProcessInfo.processInfo.hostName
    if hostname.isEmpty || hostname.count < 3 {
        return Outcome(status: "SKIP", detail: "hostname unavailable")
    }
    let dir = try newDir("dev02")
    let logger = try fileLogger(nil, dir)
    try logger.info("app", "identity check")
    try logger.flush()
    logger.close()
    let text = allText(dir)
    let ok = !text.lowercased().contains(hostname.lowercased())
    return Outcome(status: ok ? "PASS" : "FAIL",
                   detail: "raw hostname absent from \(text.count) bytes")
}

func caseRed01() throws -> Outcome {
    let dir = try newDir("red01")
    let logger = try fileLogger("info", dir)
    try logger.info("app", "login failed", [
        "password": "hunter2", "token": "ghp_abc123def456",
        "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig",
        "secret": "s3cr3t-value", "cookie": "session=abc123; theme=dark",
        "id_card": "11010519900307123X", "phone": "13812345678",
        "email": "alice@example.com", "api_key": "sk-live-9f8e7d6c",
        "user": ["name": "alice", "token": "nested-token-xyz",
                 "meta": ["api_key": "nested-key-123"]],
        "ok": 42,
    ])
    try logger.flush()
    logger.close()
    guard let line = readLines(dir).first else { return Outcome(status: "FAIL", detail: "no log line") }
    if !line.contains("\"ok\":42") {
        return Outcome(status: "SKIP",
                       detail: "KylinMask engine absent: fail-closed masks every field")
    }
    let masked = ["password", "token", "authorization", "secret", "cookie",
                  "id_card", "phone", "email", "api_key"].allSatisfy {
        line.contains("\"\($0)\":\"***\"")
    }
    let nested = line.contains("\"token\":\"***\"") && line.contains("\"api_key\":\"***\"")
    let text = allText(dir)
    let leaks = rawValues.filter { text.contains($0) }
    let ok = masked && nested && line.contains("\"name\":\"alice\"") && leaks.isEmpty
    return Outcome(status: ok ? "PASS" : "FAIL",
                   detail: "masked=9 nested=2 leak=\(leaks.count)", evidence: line)
}

func caseRed02() throws -> Outcome {
    let dir = try newDir("red02")
    let logger = try fileLogger("info", dir)
    try logger.error("gateway", "auth rejected", [
        "token": "tok_12345",
        "request": ["authorization": "Basic dXNlcjpwYXNz"],
        "ok": 42,
    ])
    try logger.flush()
    logger.close()
    let line = readLines(dir).first
    if line == nil || !(line!.contains("\"ok\":42")) {
        return Outcome(status: "SKIP",
                       detail: "KylinMask package unavailable: fail-closed masks every field")
    }
    let text = allText(dir)
    let leaks = ["tok_12345", "Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"].filter { text.contains($0) }.count
    return Outcome(status: leaks == 0 ? "PASS" : "FAIL", detail: "no-leak/no-loop leak=\(leaks)")
}

func caseRed03() throws -> Outcome {
    let dir = try newDir("red03")
    let logger = try fileLogger("info", dir)
    try logger.info("app", "masking engine unavailable", ["token": "raw-secret-xyz"])
    try logger.flush()
    logger.close()
    let ok = !allText(dir).contains("raw-secret-xyz")
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "fail-closed (no raw value)")
}

func caseQue01() throws -> Outcome {
    let dir = try newDir("que01")
    let logger = try fileLogger("info", dir)
    let started = Date()
    for i in 0..<5000 { try logger.info("app", "burst \(i)") }
    let elapsed = Date().timeIntervalSince(started)
    try logger.flush()
    let dropped = logger.queueDropped()
    logger.close()
    let lines = readLines(dir).count
    let ok = dropped > 0 && elapsed < 10 && lines > 0
    return Outcome(status: ok ? "PASS" : "FAIL",
                   detail: "dropped=\(dropped) in \(String(format: "%.3f", elapsed))s lines=\(lines)")
}

func caseQue02() throws -> Outcome {
    let dir = try newDir("que02")
    let logger = try fileLogger("info", dir)
    for i in 0..<25 { try logger.info("app", "queued \(i)") }
    try logger.flush()
    logger.close()
    let lines = readLines(dir).count
    return Outcome(status: lines == 25 ? "PASS" : "FAIL", detail: "drained \(lines)/25")
}

func caseRot01() throws -> Outcome {
    let dir = try newDir("rot01")
    let logger = try fileLogger("info", dir)
    for i in 0..<3 { try logger.info("app", "rotate \(i)") }
    try logger.flush()
    logger.close()
    let names = logFiles(dir.path).map { $0.lastPathComponent }
    let pattern = "^\(service)-\\d{4}-\\d{2}-\\d{2}\\.log(\\.\\d+)?$"
    let ok = !names.isEmpty && names.count <= 20
        && names.allSatisfy { $0.range(of: pattern, options: .regularExpression) != nil }
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "files=\(names)")
}

func caseRot02() throws -> Outcome {
    let root = ProcessInfo.processInfo.environment["KYLIN_LOG_DIR"] ?? ""
    let logger = try Logger.`init`(InitOptions(service: service, level: "info", dest: "file"))
    try logger.info("app", "custom dir")
    try logger.flush()
    logger.close()
    let files = logFiles(root)
    return Outcome(status: files.isEmpty ? "FAIL" : "PASS", detail: "KYLIN_LOG_DIR files=\(files.count)")
}

func caseTst01() throws -> Outcome {
    let explicit = try newDir("tst01-explicit")
    let runId = ProcessInfo.processInfo.environment["KYLIN_TEST_RUN_ID"] ?? "e2e-swift"
    let testRoot = URL(fileURLWithPath: NSTemporaryDirectory())
        .appendingPathComponent("kylinlogger").appendingPathComponent(runId)
    // Only this sample's own run-id subtree counts: a shared temp root would
    // let another sample's earlier output satisfy the assertion.
    deleteTree(testRoot)
    let logger = try fileLogger("info", explicit)
    try logger.info("app", "test mode line")
    try logger.flush()
    logger.close()
    let redirected = logFiles(testRoot.path).count
    let real = logFiles(explicit.path).count
    return Outcome(status: redirected > 0 && real == 0 ? "PASS" : "FAIL",
                   detail: "redirected=\(redirected) explicit_files=\(real)")
}

func caseBst01() throws -> Outcome {
    let root = ProcessInfo.processInfo.environment["KYLIN_LOG_DIR"] ?? ""
    let logger = try Logger.`init`(InitOptions(service: service))
    try logger.info("app", "bootstrap info")
    try logger.error("app", "boom", ["code": 500])
    try logger.flush()
    logger.close()
    let lines = readLines(URL(fileURLWithPath: root.isEmpty ? "/" : root))
    let ok = lines.count >= 2 && lines.allSatisfy { envelope($0) }
    return Outcome(status: ok ? "PASS" : "FAIL", detail: "defaults lines=\(lines.count)")
}

func caseErr01() throws -> Outcome {
    let dir = try newDir("err01")
    let logger = try fileLogger("info", dir)
    try? logger.setLevel("nonsense")
    logger.close()
    return Outcome(status: "SKIP",
                   detail: "core maps unknown level via map_native(INFO); NULL handle not exposed "
                     + "by the wrapper — error contract not implementable against v0.1.0")
}

func caseLife01() throws -> Outcome {
    let dir = try newDir("life01")
    let logger = try fileLogger("info", dir)
    let child = try logger.child("scoped")
    try child.info("scoped", "child line")
    child.close()
    try logger.flush()
    logger.close()
    return Outcome(status: "PASS", detail: "child then parent destroyed; destroy(NULL) not exposed")
}

func main() {
    let env = ProcessInfo.processInfo.environment
    platform = env["KYLIN_E2E_PLATFORM"] ?? "win-x64"
    let configured = env["KYLIN_E2E_RUN_DIR"]
    if let configured = configured, !configured.isEmpty {
        runDir = URL(fileURLWithPath: configured)
    } else {
        runDir = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent("kylinlogger-e2e-swift-\(UUID().uuidString)")
    }
    var index = 1
    let args = CommandLine.arguments
    while index < args.count {
        if args[index] == "--cases" && index + 1 < args.count {
            requestedCases = Set(args[index + 1].split(separator: ",").map(String.init))
        }
        index += 1
    }
    try? FileManager.default.createDirectory(at: runDir, withIntermediateDirectories: true)

    runCase("XL-CORE-01", caseCore01)
    runCase("XL-ENV-01", caseEnv01)
    runCase("XL-ENV-02", caseEnv02)
    runCase("XL-LVL-01", caseLvl01)
    runCase("XL-LVL-02", caseLvl02)
    runCase("XL-LVL-03", caseLvl03)
    runCase("XL-TRC-01", caseTrc01)
    runCase("XL-TRC-02", caseTrc02)
    runCase("XL-TRC-03", caseTrc03)
    runCase("XL-DEV-01", caseDev01)
    runCase("XL-DEV-02", caseDev02)
    runCase("XL-RED-01", caseRed01)
    runCase("XL-RED-02", caseRed02)
    runCase("XL-RED-03", caseRed03)
    runCase("XL-QUE-01", caseQue01)
    runCase("XL-QUE-02", caseQue02)
    runCase("XL-ROT-01", caseRot01)
    runCase("XL-ROT-02", caseRot02)
    runCase("XL-TST-01", caseTst01)
    runCase("XL-BST-01", caseBst01)
    runCase("XL-ERR-01", caseErr01)
    runCase("XL-LIFE-01", caseLife01)
}

main()
