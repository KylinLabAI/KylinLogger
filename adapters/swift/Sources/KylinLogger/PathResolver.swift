// path-resolver — unified per-OS log/config dir resolution (contract §12).
// No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR override.

import Foundation

#if canImport(Darwin)
import Darwin
#elseif canImport(Glibc)
import Glibc
#endif

/// Unified per-OS log/config dir resolution (contract §12).
public enum PathResolver {
    private static var cachedRunId: String?

    /// Deterministic per-process run id for test-mode redirects.
    static func testModeRunId() -> String {
        if let rid = cachedRunId {
            return rid
        }
        let rid = envVar("KYLIN_TEST_RUN_ID") ?? "run-\(nowMillis())-\(processID())"
        cachedRunId = rid
        return rid
    }

    /// Best-effort home directory.
    static func homeDir() -> URL {
        if let h = envVar("USERPROFILE") {
            return URL(fileURLWithPath: h)
        }
        if let h = envVar("HOME") {
            return URL(fileURLWithPath: h)
        }
        return URL(fileURLWithPath: ".")
    }

    /// Root directory for all kylinlogger log output.
    public static func defaultLogRoot() -> URL {
        // Test-mode redirect has the highest priority (contract §6.7): all
        // writes go to a run-scoped temp dir, never a real log dir.
        if envVar("KYLIN_TEST_MODE") == "1" {
            return FileManager.default.temporaryDirectory
                .appendingPathComponent("kylinlogger")
                .appendingPathComponent(testModeRunId())
        }
        if let dir = envVar("KYLIN_LOG_DIR"), !dir.trimmingCharacters(in: .whitespaces).isEmpty {
            return URL(fileURLWithPath: dir)
        }
        #if os(Windows)
        let base = envVar("LOCALAPPDATA").map { URL(fileURLWithPath: $0) } ?? homeDir()
        return base.appendingPathComponent("kylinlogger").appendingPathComponent("logs")
        #elseif os(macOS)
        return homeDir()
            .appendingPathComponent("Library").appendingPathComponent("Logs")
            .appendingPathComponent("kylinlogger")
        #else
        return homeDir().appendingPathComponent(".kylinlogger").appendingPathComponent("logs")
        #endif
    }

    /// Per-service log directory.
    public static func logDir(_ service: String) -> URL {
        defaultLogRoot().appendingPathComponent(service)
    }

    /// Config directory (device_id persistence, etc.).
    public static func configDir() -> URL {
        if let dir = envVar("KYLIN_CONFIG_DIR"), !dir.trimmingCharacters(in: .whitespaces).isEmpty {
            return URL(fileURLWithPath: dir)
        }
        #if os(Windows)
        let base = envVar("LOCALAPPDATA").map { URL(fileURLWithPath: $0) } ?? homeDir()
        return base.appendingPathComponent("kylinlogger").appendingPathComponent("config")
        #else
        return homeDir().appendingPathComponent(".kylinlogger")
        #endif
    }

    /// Ensure a directory exists (best-effort; never crashes).
    @discardableResult
    public static func ensureDir(_ dir: URL) -> Bool {
        (try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)) != nil
    }

    static func nowMillis() -> Int64 {
        Int64(Date().timeIntervalSince1970 * 1000)
    }

    static func processID() -> Int32 {
        getpid()
    }
}
