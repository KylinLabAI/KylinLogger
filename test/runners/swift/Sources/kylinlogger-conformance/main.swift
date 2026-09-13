// Swift conformance suite — every E2E-* case from ta_plan.md, run against the
// BUILT Swift adapter with the real KylinMask engine (SC8). Mirrors
// `test/runners/rust/src/main.rs` and reads the SAME shared fixtures
// (`test/fixtures/conformance.json`). Stage I -> J gate: all cases green.
//
// Run (on macOS/Linux with a Swift toolchain):
//   swift run          # inside test/runners/swift

import Foundation
import KylinLogger

#if canImport(Darwin)
import Darwin
#elseif canImport(Glibc)
import Glibc
#endif

let SERVICE = "conformance-svc"
let ENVELOPE_FIELDS = [
    "timestamp", "level", "service", "trace_id", "span_id",
    "device_id", "logger", "message", "fields",
]
// defaultKMDir: the gitignored vendor cache (<repoRoot>/vendor/kylinmask),
// resolved relative to this source file. Env KYLINMASK_DIR (exported by
// tools/build.py) always wins; this only covers a direct `swift run`.
let DEFAULT_KM_DIR: String = {
    var url = URL(fileURLWithPath: #filePath)
    for _ in 0..<6 { url.deleteLastPathComponent() } // -> repo root
    return url.appendingPathComponent("vendor/kylinmask").path
}()

// ---------------------------------------------------------------------------
// Live environment access (getenv/setenv — ProcessInfo may snapshot env, and
// child processes must inherit the LIVE environment, not a stale snapshot).
// ---------------------------------------------------------------------------

func envVar(_ name: String) -> String? {
    guard let raw = getenv(name) else { return nil }
    return String(cString: raw)
}

func setEnv(_ name: String, _ value: String?) {
    if let value = value {
        setenv(name, value, 1)
    } else {
        unsetenv(name)
    }
}

func currentEnvironment() -> [String: String] {
    #if canImport(Darwin)
    // Darwin re-reads the live C environ on every access (and thus sees our
    // own setenv/unsetenv before each posix_spawn) — no manual environ walk.
    return ProcessInfo.processInfo.environment
    #else
    var dict: [String: String] = [:]
    guard let env = environ else { return dict }
    var i = 0
    while let entry = env[i] {
        let s = String(cString: entry)
        if let eq = s.firstIndex(of: "=") {
            dict[String(s[..<eq])] = String(s[s.index(after: eq)...])
        }
        i += 1
    }
    return dict
    #endif
}

// ---------------------------------------------------------------------------
// Fixtures + tiny helpers
// ---------------------------------------------------------------------------

func fixturesURL() -> URL {
    // <repo>/test/runners/swift/Sources/kylinlogger-conformance/main.swift
    return URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent() // .../Sources/kylinlogger-conformance
        .deletingLastPathComponent() // .../Sources
        .deletingLastPathComponent() // .../test/runners/swift
        .deletingLastPathComponent() // .../test/runners
        .deletingLastPathComponent() // .../test
        .appendingPathComponent("fixtures")
        .appendingPathComponent("conformance.json")
}

func loadFixtures() -> [String: Any] {
    let url = fixturesURL()
    guard let data = try? Data(contentsOf: url),
          let obj = try? JSONSerialization.jsonObject(with: data),
          let dict = obj as? [String: Any] else {
        fatalError("cannot load conformance fixtures at \(url.path)")
    }
    return dict
}

func fixtureCase(_ f: [String: Any], _ group: String, _ idx: Int) -> [String: Any] {
    guard let cases = f["cases"] as? [String: Any],
          let list = cases[group] as? [Any],
          list.indices.contains(idx),
          let c = list[idx] as? [String: Any] else {
        fatalError("fixture case \(group)[\(idx)] missing")
    }
    return c
}

func parseJSON(_ s: String) -> Any? {
    guard let data = s.data(using: .utf8) else { return nil }
    return try? JSONSerialization.jsonObject(with: data)
}

func matchesTimestamp(_ s: String) -> Bool {
    // ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$
    let b = Array(s.utf8)
    guard b.count == 24 else { return false }
    let isDigit: (UInt8) -> Bool = { $0 >= 48 && $0 <= 57 }
    return isDigit(b[0]) && isDigit(b[1]) && isDigit(b[2]) && isDigit(b[3]) && b[4] == 45
        && isDigit(b[5]) && isDigit(b[6]) && b[7] == 45 && isDigit(b[8]) && isDigit(b[9]) && b[10] == 84
        && isDigit(b[11]) && isDigit(b[12]) && b[13] == 58 && isDigit(b[14]) && isDigit(b[15]) && b[16] == 58
        && isDigit(b[17]) && isDigit(b[18]) && b[19] == 46 && isDigit(b[20]) && isDigit(b[21]) && isDigit(b[22]) && b[23] == 90
}

func matchesDeviceId(_ s: String) -> Bool {
    s.count == 16 && s.allSatisfy { $0.isHexDigit }
}

func isLogFile(_ name: String) -> Bool {
    if name.hasSuffix(".log") {
        return true
    }
    guard let r = name.range(of: ".log.", options: .backwards) else { return false }
    return name[r.upperBound...].allSatisfy { $0.isNumber }
}

/// Walk every rotating log file under `dir` (never config records such as
/// device_id.json) and hand its raw text to `visit`.
func walkLogFiles(_ dir: URL, _ visit: (String) throws -> Void) rethrows {
    guard let enumerator = FileManager.default.enumerator(at: dir, includingPropertiesForKeys: nil) else { return }
    for case let fileURL as URL in enumerator {
        var isDir: ObjCBool = false
        FileManager.default.fileExists(atPath: fileURL.path, isDirectory: &isDir)
        if isDir.boolValue { continue }
        guard isLogFile(fileURL.lastPathComponent) else { continue }
        guard let text = try? String(contentsOf: fileURL, encoding: .utf8) else { continue }
        try visit(text)
    }
}

/// Recursively read all JSON envelope lines from every rotating log file under
/// `dir`, oldest first.
func readAllLines(_ dir: URL) -> [[String: Any]] {
    var lines: [[String: Any]] = []
    walkLogFiles(dir) { text in
        for raw in text.components(separatedBy: "\n") {
            let t = raw.trimmingCharacters(in: .whitespaces)
            if t.isEmpty { continue }
            if let obj = parseJSON(t) as? [String: Any] {
                lines.append(obj)
            }
        }
    }
    lines.sort { ($0["timestamp"] as? String ?? "") < ($1["timestamp"] as? String ?? "") }
    return lines
}

/// All raw text of every rotating log file under `dir` (joined).
func readAllText(_ dir: URL) -> String {
    var parts: [String] = []
    walkLogFiles(dir) { text in
        parts.append(text)
    }
    return parts.joined(separator: "\n")
}

func jsonEq(_ a: Any?, _ b: Any?) -> Bool {
    switch (a, b) {
    case let (x as String, y as String):
        return x == y
    case let (x as NSNumber, y as NSNumber):
        return x.isEqual(to: y) || x.doubleValue == y.doubleValue
    case (is NSNull, is NSNull):
        return true
    case let (x as [String: Any], y as [String: Any]):
        guard x.count == y.count else { return false }
        for (k, v) in x {
            guard let w = y[k], jsonEq(v, w) else { return false }
        }
        return true
    case let (x as [Any], y as [Any]):
        guard x.count == y.count else { return false }
        return zip(x, y).allSatisfy { jsonEq($0, $1) }
    default:
        return false
    }
}

func assertEnvelope(_ actual: [String: Any], _ expected: [String: Any]) throws {
    for (k, ev) in expected {
        guard let av = actual[k] else { throw fail("missing envelope field \(k)") }
        if k == "timestamp", let s = ev as? String, s == "<TS>" {
            guard let t = av as? String, matchesTimestamp(t) else {
                throw fail("timestamp format: \(String(describing: av))")
            }
            continue
        }
        if k == "device_id", let s = ev as? String, s == "<DEVICE_ID>" {
            guard let d = av as? String, matchesDeviceId(d) else {
                throw fail("device_id pattern: \(String(describing: av))")
            }
            continue
        }
        if !jsonEq(av, ev) {
            throw fail("envelope field \(k): got \(String(describing: av)), want \(String(describing: ev))")
        }
    }
    let keys = actual.keys.sorted()
    let want = ENVELOPE_FIELDS.sorted()
    guard keys.count == want.count else {
        throw fail("envelope has \(keys.count) fields, want \(want.count)")
    }
    for (a, w) in zip(keys, want) where a != w {
        throw fail("unexpected envelope key \(a)")
    }
}

func noRaw(_ text: String, _ values: [String], _ label: String) throws {
    for v in values {
        if text.contains(v) {
            throw fail("\(label): raw value leaked -> \(String(v.prefix(32)))")
        }
    }
}

// ---------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------

var failures: [String] = []

struct RunError: Error, CustomStringConvertible {
    let message: String
    var description: String { message }
}

func fail(_ what: String) -> RunError { RunError(message: what) }

func expectEq<T: Equatable>(_ a: T, _ b: T, _ what: String) throws {
    if a != b { throw fail("\(what): \(a) != \(b)") }
}

func expectTrue(_ c: Bool, _ what: String) throws {
    if !c { throw fail(what) }
}

func expectJSONEq(_ a: Any?, _ b: Any?, _ what: String) throws {
    if !jsonEq(a, b) {
        throw fail("\(what): \(String(describing: a)) != \(String(describing: b))")
    }
}

func check(_ name: String, _ body: () throws -> Void) {
    do {
        try body()
        print("  PASS \(name)")
    } catch let e as RunError {
        print("  FAIL \(name): \(e.message)")
        failures.append("\(name): \(e.message)")
    } catch {
        print("  FAIL \(name): \(error)")
        failures.append("\(name): \(error)")
    }
}

// ---------------------------------------------------------------------------
// Run workspace + env handling
// ---------------------------------------------------------------------------

var runCounter = 0

/// Fresh run-scoped workspace; sets KYLIN_CONFIG_DIR + KYLIN_TEST_MODE=0.
func workspace() -> URL {
    let n = runCounter
    runCounter += 1
    let ms = Int64(Date().timeIntervalSince1970 * 1000)
    let pid = getpid()
    let runId = "run-\(ms)-\(pid)-\(n)"
    let root = FileManager.default.temporaryDirectory
        .appendingPathComponent("kylinlogger")
        .appendingPathComponent(runId)
    try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    setEnv("KYLIN_CONFIG_DIR", root.appendingPathComponent("config").path)
    setEnv("KYLIN_TEST_MODE", "0")
    return root
}

/// Set/restore env vars around `body` (sequential runner; guards restore always).
func withEnv(_ pairs: [(String, String?)], _ body: () throws -> Void) throws {
    var saved: [(String, String?)] = []
    for (k, _) in pairs {
        saved.append((k, envVar(k)))
    }
    for (k, v) in pairs {
        setEnv(k, v)
    }
    defer {
        for (k, v) in saved {
            setEnv(k, v)
        }
    }
    try body()
}

// ---------------------------------------------------------------------------
// Child-mode entry points (cross-process checks: device stability, container
// stdout capture — the runner cannot redirect its own stdout in-process).
// ---------------------------------------------------------------------------

func childMain(_ mode: String) {
    switch mode {
    case "device_probe":
        print("DEVICE:\(DeviceId.current())")
    case "ctn_console":
        let ws = URL(fileURLWithPath: envVar("KYLIN_CTN_DIR") ?? "")
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        logger.info("app", "container line", nil)
        logger.flush()
    case "ctn_fallback":
        let ws = URL(fileURLWithPath: envVar("KYLIN_CTN_DIR") ?? "")
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        logger.info("app", "fallback line", nil)
        logger.flush()
    default:
        exit(2)
    }
    exit(0)
}

func spawnChild(_ mode: String, _ extra: [(String, String?)]) -> String {
    let exe = CommandLine.arguments[0]
    let p = Process()
    p.executableURL = URL(fileURLWithPath: exe)
    var env = currentEnvironment()
    env["KYLIN_CONFORM_CHILD"] = mode
    env["KYLIN_TEST_MODE"] = "0"
    for (k, v) in extra {
        if let v = v {
            env[k] = v
        } else {
            env.removeValue(forKey: k)
        }
    }
    p.environment = env
    let outPipe = Pipe()
    let errPipe = Pipe()
    p.standardOutput = outPipe
    p.standardError = errPipe
    do {
        try p.run()
    } catch {
        return ""
    }
    let outData = outPipe.fileHandleForReading.readDataToEndOfFile()
    _ = errPipe.fileHandleForReading.readDataToEndOfFile()
    p.waitUntilExit()
    return String(data: outData, encoding: .utf8) ?? ""
}

// ---------------------------------------------------------------------------
// The suite
// ---------------------------------------------------------------------------

func runSuite() -> Int32 {
    let f = loadFixtures()

    // The whole suite runs against the real KylinMask engine (SC8).
    let kmDir = envVar("KYLINMASK_DIR") ?? DEFAULT_KM_DIR
    setEnv("KYLINMASK_DIR", kmDir)

    // ----------------------------------------------------------------- E1
    check("E2E-ENV-1 [core]") {
        let c = fixtureCase(f, "envelope", 0)
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        logger.info(c["component"] as! String, c["message"] as! String, nil)
        logger.flush()
        let lines = readAllLines(ws)
        try expectEq(lines.count, 1, "one envelope line")
        try assertEnvelope(lines[0], c["expected"] as! [String: Any])
    }

    check("E2E-ENV-2 [full]") {
        let c = fixtureCase(f, "envelope", 1)
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        let fields = (c["fields"] as? [String: Any]) ?? [:]
        logger.warn(c["component"] as! String, c["message"] as! String, fields)
        logger.flush()
        let lines = readAllLines(ws)
        try expectEq(lines.count, 1, "one envelope line")
        try assertEnvelope(lines[0], c["expected"] as! [String: Any])
        try expectJSONEq(
            (lines[0]["fields"] as? [String: Any])?["nested"],
            ["region": "cn-east", "attempts": 3],
            "nested fields preserved")
        try expectTrue(matchesTimestamp((lines[0]["timestamp"] as? String) ?? ""), "timestamp pattern")
    }

    // ----------------------------------------------------------------- E2
    check("E2E-LVL-1 [core]") {
        let c = fixtureCase(f, "level-gate", 0)
        let ws = workspace()
        try withEnv([("KYLIN_LOG_LEVEL", "info")]) {
            let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
            let calls = c["calls"] as! [[String: Any]]
            for call in calls {
                logger.log(call["level"] as! String, call["component"] as! String, call["message"] as! String, nil)
            }
            logger.flush()
            let lines = readAllLines(ws)
            for call in calls {
                let msg = call["message"] as! String
                let present = lines.contains { ($0["message"] as? String) == msg }
                let emitted = call["emitted"] as! Bool
                try expectEq(present, emitted, "\(msg) emitted=\(emitted)")
            }
        }
    }

    check("E2E-LVL-2 [full]") {
        let c = fixtureCase(f, "level-gate", 1)
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, level: "warn", dest: "file", logDir: ws, testMode: false))
        let calls = c["calls"] as! [[String: Any]]
        logger.debug(calls[0]["component"] as! String, calls[0]["message"] as! String, nil)
        logger.flush()
        try expectEq(readAllLines(ws).count, 0, "debug dropped under warn gate")
        logger.setLevel("debug")
        logger.debug(calls[0]["component"] as! String, calls[0]["message"] as! String, nil)
        logger.trace(calls[1]["component"] as! String, calls[1]["message"] as! String, nil)
        logger.flush()
        let lines = readAllLines(ws)
        let m0 = calls[0]["message"] as! String
        let m1 = calls[1]["message"] as! String
        try expectTrue(lines.contains { ($0["message"] as? String) == m0 }, "debug emitted after set_level")
        try expectTrue(!lines.contains { ($0["message"] as? String) == m1 }, "trace still dropped")
    }

    check("E2E-LVL-3 [full]") {
        let c = fixtureCase(f, "level-gate", 2)
        let mapped = LevelGate.mapNative(c["unknown_level"] as! String)
        try expectEq(mapped, c["expect_maps_to"] as! String, "map_native")
        let levels = (f["envelope_levels"] as! [Any]).compactMap { $0 as? String }
        try expectTrue(levels.contains(mapped), "no invented level")
    }

    // ----------------------------------------------------------------- E3
    check("E2E-TRC-1 [core]") {
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        let tid = String(repeating: "a", count: 32)
        logger.withTrace(tid, nil) { logger.info("app", "inside", nil) }
        logger.info("app", "outside", nil)
        logger.flush()
        let lines = readAllLines(ws)
        guard let inside = lines.first(where: { ($0["message"] as? String) == "inside" }) else {
            throw fail("inside line present")
        }
        guard let outside = lines.first(where: { ($0["message"] as? String) == "outside" }) else {
            throw fail("outside line present")
        }
        try expectJSONEq(inside["trace_id"], tid, "inside trace_id")
        try expectJSONEq(inside["span_id"], NSNull(), "inside span_id")
        try expectJSONEq(outside["trace_id"], NSNull(), "outside trace_id")
        try expectJSONEq(outside["span_id"], NSNull(), "outside span_id")
    }

    check("E2E-TRC-2 [full]") {
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        try expectEq(TraceContext.propagationHeader, "X-Trace-Id", "single-sourced header name")
        let tid = String(repeating: "b", count: 32)
        let span = String(repeating: "c", count: 16)
        logger.withTrace(tid, span) { logger.info("server", "handled request", nil) }
        logger.flush()
        guard let line = readAllLines(ws).first(where: { ($0["message"] as? String) == "handled request" }) else {
            throw fail("server line present")
        }
        try expectJSONEq(line["trace_id"], tid, "server trace_id")
        try expectJSONEq(line["span_id"], span, "server span_id")
    }

    check("E2E-TRC-3 [full]") {
        let c = fixtureCase(f, "trace-context", 1)
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        let tid = String(repeating: "d", count: 32)
        let childSpan = c["child_span_id"] as! String
        logger.withTrace(tid, nil) {
            logger.withTrace(tid, childSpan) { logger.info("app", "nested", nil) }
        }
        logger.flush()
        guard let line = readAllLines(ws).first(where: { ($0["message"] as? String) == "nested" }) else {
            throw fail("nested line present")
        }
        try expectJSONEq(line["trace_id"], tid, "nested trace_id")
        try expectJSONEq(line["span_id"], childSpan, "nested span_id")
    }

    // ----------------------------------------------------------------- E4
    check("E2E-DEV-1 [core]") {
        let ws = workspace()
        let configDir = ws.appendingPathComponent("config")
        func probe() throws -> String {
            let stdout = spawnChild("device_probe", [("KYLIN_CONFIG_DIR", configDir.path)])
            let marker = "DEVICE:"
            guard let range = stdout.range(of: marker) else { throw fail("device probe output") }
            return String(stdout[range.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
        }
        let id1 = try probe()
        let id2 = try probe()
        try expectTrue(matchesDeviceId(id1), "device_id pattern")
        try expectEq(id2, id1, "same persisted device_id across processes")
    }

    check("E2E-DEV-2 [full]") {
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        logger.info("app", "hello", nil)
        logger.flush()
        let lines = readAllLines(ws)
        guard let line = lines.first else { throw fail("line present") }
        try expectTrue(matchesDeviceId((line["device_id"] as? String) ?? ""), "device_id pattern")
        // ProcessInfo is the reliable cross-platform hostname source; the
        // HOSTNAME env var is a *shell* variable that is not exported on macOS
        // and on most non-bash shells, so it resolves to "" and every string
        // contains "" — an unguarded check reports a false leak. Assert only
        // when the machine name is actually known.
        let host = ProcessInfo.processInfo.hostName
        if !host.isEmpty {
            try noRaw(readAllText(ws), [host], "device-id")
        }
    }

    // ----------------------------------------------------------------- E5
    check("E2E-RED-1 [core]") {
        let c = fixtureCase(f, "redaction", 0)
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        let fields = (c["fields"] as? [String: Any]) ?? [:]
        logger.info(c["component"] as! String, c["message"] as! String, fields)
        logger.flush()
        let lines = readAllLines(ws)
        try expectEq(lines.count, 1, "one line")
        try assertEnvelope(lines[0], c["expected"] as! [String: Any])
        let forbidden = (c["forbidden_raw_values"] as! [Any]).compactMap { $0 as? String }
        try noRaw(readAllText(ws), forbidden, "redaction")
    }

    check("E2E-RED-2 [core]") {
        let c = fixtureCase(f, "redaction", 1)
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        let fields = (c["fields"] as? [String: Any]) ?? [:]
        logger.error(c["component"] as! String, c["message"] as! String, fields)
        logger.flush()
        let forbidden = (c["forbidden_raw_values"] as! [Any]).compactMap { $0 as? String }
        try noRaw(readAllText(ws), forbidden, "no-leak")
    }

    check("E2E-RED-3 [full]") {
        let c = fixtureCase(f, "redaction", 2)
        let ws = workspace()
        try withEnv([("KYLINMASK_DIR", nil), ("KYLINMASK_PROFILE", nil)]) {
            let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
            let fields = (c["fields"] as? [String: Any]) ?? [:]
            logger.info(c["component"] as! String, c["message"] as! String, fields)
            logger.flush()
            let lines = readAllLines(ws)
            try noRaw(readAllText(ws), ["raw-secret-xyz"], "fail-closed")
            for l in lines {
                if let tok = (l["fields"] as? [String: Any])?["token"] as? String {
                    try expectEq(tok, "***", "fail-closed placeholder")
                }
            }
        }
    }

    // ----------------------------------------------------------------- E10
    check("E2E-QUE-1 [core]") {
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        let burst = 200
        let t0 = Date()
        for i in 0..<burst {
            logger.info("app", "burst-\(i)", nil)
        }
        let elapsedMs = Date().timeIntervalSince(t0) * 1000
        try expectTrue(elapsedMs < 2000, "enqueue never blocks")
        logger.flush()
        let stats = logger.queueStats()
        let lines = readAllLines(ws)
        try expectEq(lines.count, burst - Int(stats.dropped), "oldest dropped counted")
        try expectEq(stats.dropped, stats.overflowCount, "dropped == overflow_count")
    }

    check("E2E-QUE-2 [full]") {
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        for i in 0..<25 {
            logger.info("app", "flush-\(i)", nil)
        }
        logger.flush()
        try expectEq(readAllLines(ws).count, 25, "all flushed lines reached destination")
    }

    // ----------------------------------------------------------------- E6
    check("E2E-ROT-1 [core]") {
        let c = fixtureCase(f, "destinations-rotation", 0)
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: c["dest"] as! String, logDir: ws, testMode: false))
        for i in 0..<20 {
            logger.info("app", "rot-\(i)", nil)
        }
        logger.flush()
        let keep = (c["keep"] as! NSNumber).intValue
        let files = (try? FileManager.default.contentsOfDirectory(atPath: ws.path))?.filter { isLogFile($0) } ?? []
        try expectTrue(!files.isEmpty, "daily log file created")
        try expectTrue(files.count <= keep, "keep <= \(keep)")
        try expectTrue(readAllLines(ws).count >= 20, "all 20 lines landed")
    }

    check("E2E-ROT-2 [full]") {
        let ws = workspace()
        let custom = ws.appendingPathComponent("custom-logs")
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: custom, testMode: false))
        logger.info("app", "custom dir", nil)
        logger.flush()
        let today = isoDateNow()
        let expected = custom.appendingPathComponent("\(SERVICE)-\(today).log")
        try expectTrue(FileManager.default.fileExists(atPath: expected.path), "override dir used")
    }

    // ----------------------------------------------------------------- E7
    check("E2E-CTN-1 [core]") {
        let ws = workspace()
        let stdout = spawnChild("ctn_console", [("KYLIN_CONTAINER", "1"), ("KYLIN_CTN_DIR", ws.path)])
        let envelopes = stdout.components(separatedBy: "\n")
            .compactMap { parseJSON($0) as? [String: Any] }
            .filter { ($0["message"] as? String) == "container line" }
        try expectTrue(!envelopes.isEmpty, "envelope line on stdout")
        let files = (try? FileManager.default.contentsOfDirectory(atPath: ws.path))?.filter { isLogFile($0) } ?? []
        try expectTrue(files.isEmpty, "no log file created in container")
    }

    check("E2E-CTN-2 [full]") {
        let ws = workspace()
        let stdout = spawnChild("ctn_fallback", [
            ("KYLIN_CONTAINER", "1"),
            ("KYLIN_LOG_DEST", "file"),
            ("KYLIN_CTN_DIR", ws.path),
        ])
        let envelopes = stdout.components(separatedBy: "\n")
            .compactMap { parseJSON($0) as? [String: Any] }
            .filter { ($0["message"] as? String) == "fallback line" }
        try expectTrue(!envelopes.isEmpty, "record not lost — console fallback")
    }

    // ----------------------------------------------------------------- E8
    check("E2E-TST-1 [core]") {
        let ws = workspace()
        let runId = "tst-\(getpid())"
        let realDir = ws.appendingPathComponent("real-dir")
        let runRoot = FileManager.default.temporaryDirectory
            .appendingPathComponent("kylinlogger").appendingPathComponent(runId)
        try? FileManager.default.removeItem(at: runRoot)
        try withEnv([("KYLIN_TEST_MODE", "1"), ("KYLIN_TEST_RUN_ID", runId)]) {
            let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: realDir, testMode: true))
            logger.info("app", "test mode line", nil)
            logger.flush()
        }
        try expectTrue(!FileManager.default.fileExists(atPath: realDir.path), "real log dir untouched")
        try expectTrue(FileManager.default.fileExists(atPath: runRoot.path), "temp run dir exists under {temp}/kylinlogger/")
    }

    check("E2E-TST-2 [full]") {
        let c = fixtureCase(f, "test-mode", 1)
        let runId = "tst-\(getpid())"
        let runRoot = FileManager.default.temporaryDirectory
            .appendingPathComponent("kylinlogger").appendingPathComponent(runId)
        try? FileManager.default.removeItem(at: runRoot)
        try withEnv([("KYLIN_TEST_MODE", "1"), ("KYLIN_TEST_RUN_ID", runId)]) {
            let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", testMode: true))
            let fields = (c["fields"] as? [String: Any]) ?? [:]
            logger.info("app", "masked in test", fields)
            logger.flush()
        }
        try noRaw(readAllText(runRoot), ["test-secret-1", "13800000000"], "test-mode redaction")
    }

    // ----------------------------------------------------------------- E11
    check("E2E-BST-1 [core]") {
        let ws = workspace()
        let logger = makeLogger(InitOptions(service: SERVICE, dest: "file", logDir: ws, testMode: false))
        // exactly the app's pre-existing statements — only init changed (ACR-9)
        logger.info("app", "user updated", nil)
        logger.error("app", "boom", ["code": 500])
        logger.flush()
        let lines = readAllLines(ws)
        try expectEq(lines.count, 2, "two lines")
        try expectEq(lines[0]["message"] as? String ?? "", "user updated", "line 0 message")
        try expectEq(lines[1]["message"] as? String ?? "", "boom", "line 1 message")
        try expectJSONEq((lines[1]["fields"] as? [String: Any])?["code"], 500, "fields.code")
        for l in lines {
            for field in ENVELOPE_FIELDS {
                try expectTrue(l[field] != nil, "line has field \(field)")
            }
        }
    }

    check("E2E-BST-2 [full]") {
        let runId = "tst-\(getpid())"
        let runRoot = FileManager.default.temporaryDirectory
            .appendingPathComponent("kylinlogger").appendingPathComponent(runId)
        try? FileManager.default.removeItem(at: runRoot)
        try withEnv([
            ("KYLIN_TEST_MODE", "1"),
            ("KYLIN_TEST_RUN_ID", runId),
            ("KYLIN_LOG_LEVEL", nil),
            ("KYLIN_LOG_DEST", nil),
        ]) {
            let logger = makeLogger(InitOptions(service: SERVICE))
            logger.info("app", "defaults work", nil)
            logger.debug("app", "dropped at info gate", nil)
            logger.flush()
        }
        let lines = readAllLines(runRoot)
        guard let hit = lines.first(where: { ($0["message"] as? String) == "defaults work" }) else {
            throw fail("default init logs via env-derived dest")
        }
        try expectEq(hit["level"] as? String ?? "", "INFO", "default level = info")
        try expectTrue(!lines.contains { ($0["message"] as? String) == "dropped at info gate" }, "info gate default")
    }

    check("E2E-BST-3 [full]") {
        // one-way dependency: KylinLogger imports KylinMask; no reverse import.
        guard let kmRoot = envVar("KYLINMASK_DIR") else { throw fail("KYLINMASK_DIR unset") }
        let root = URL(fileURLWithPath: kmRoot)
        let skip = Set(["target", "node_modules", ".git"])
        let exts = Set(["rs", "toml", "go", "py", "ts", "js", "json"])
        var scanned = 0
        var stack = [root]
        while let d = stack.popLast() {
            if scanned > 300 { break }
            guard let entries = try? FileManager.default.contentsOfDirectory(
                at: d, includingPropertiesForKeys: nil) else { continue }
            for e in entries {
                var isDir: ObjCBool = false
                FileManager.default.fileExists(atPath: e.path, isDirectory: &isDir)
                if isDir.boolValue {
                    if skip.contains(e.lastPathComponent) { continue }
                    stack.append(e)
                } else if exts.contains(e.pathExtension) {
                    if let text = try? String(contentsOf: e, encoding: .utf8) {
                        if text.lowercased().contains("kylinlogger") {
                            throw fail("reverse import in \(e.path)")
                        }
                        scanned += 1
                    }
                }
            }
        }
        try expectTrue(scanned > 0, "KylinMask sources scanned")
    }

    // -----------------------------------------------------------------
    print()
    if failures.isEmpty {
        print("SWIFT CONFORMANCE: ALL GREEN")
        return 0
    } else {
        print("SWIFT CONFORMANCE: \(failures.count) FAILED")
        for f in failures {
            print("  - \(f)")
        }
        return 1
    }
}

// ---------------------------------------------------------------------------
// Entry point
// ---------------------------------------------------------------------------

if let mode = envVar("KYLIN_CONFORM_CHILD") {
    childMain(mode)
}
let code = runSuite()
exit(code)
