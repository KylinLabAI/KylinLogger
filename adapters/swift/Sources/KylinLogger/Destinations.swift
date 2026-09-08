// destinations — routes masked envelopes to rotating file / console sinks
// (ACR-6/7, tech_design §2.4/§5.3). Auto-fallback to console when a
// destination is unavailable; test-mode redirects via path-resolver (temp).
// Thread-safe: `write` may be called from the async-queue drain worker.

import Foundation

public struct RotationConfig {
    public var sizeBytes: UInt64
    public var daily: Bool
    public var keep: Int

    public init(sizeBytes: UInt64, daily: Bool, keep: Int) {
        self.sizeBytes = sizeBytes
        self.daily = daily
        self.keep = keep
    }
}

public let DEFAULT_ROTATION = RotationConfig(sizeBytes: 10 * 1024 * 1024, daily: true, keep: 20)

public struct DestConfig {
    /// 'file' | 'console' | 'file,console' | 'oslog' | 'logcat'
    public var dest: String
    public var service: String
    public var logDir: URL?
    public var testMode: Bool
    public var containerMode: Bool
    public var rotation: RotationConfig

    public init(dest: String, service: String, logDir: URL?, testMode: Bool,
                containerMode: Bool, rotation: RotationConfig) {
        self.dest = dest
        self.service = service
        self.logDir = logDir
        self.testMode = testMode
        self.containerMode = containerMode
        self.rotation = rotation
    }
}

/// Fan-out one masked envelope to every configured sink.
public final class Destinations {
    private let service: String
    private let logDirPath: URL
    private let rotation: RotationConfig
    private let dests: [String]
    private let fallbackLock = NSLock()
    private var fileFallback = false

    public init(cfg: DestConfig) {
        // Test-mode redirect wins over any explicit logDir: file sinks go to
        // the run-scoped temp dir, never a real log dir (ACR-6/SC5).
        let logDirPath: URL
        if cfg.testMode {
            logDirPath = PathResolver.logDir(cfg.service)
        } else {
            logDirPath = cfg.logDir ?? PathResolver.logDir(cfg.service)
        }
        // Container mode forces stdout/console (contract §11).
        let dests: [String]
        if cfg.containerMode {
            dests = ["console"]
        } else {
            dests = cfg.dest.split(separator: ",")
                .map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty }
            if dests.isEmpty {
                dests = ["file"]
            }
        }
        self.service = cfg.service
        self.logDirPath = logDirPath
        self.rotation = cfg.rotation
        self.dests = dests
    }

    /// Fan-out one masked envelope to every configured sink.
    public func write(_ masked: Envelope) {
        let line = toLine(masked)
        for d in dests {
            if d == "file" {
                writeFile(line)
            } else {
                // console / oslog / logcat echo — stdout/JSON (ACR-6/7)
                print(line)
            }
        }
    }

    private func writeFile(_ line: String) {
        fallbackLock.lock()
        let fb = fileFallback
        fallbackLock.unlock()
        if fb {
            print(line) // ACR-7 fallback; never silently lost
            return
        }
        if !tryWriteFile(line) {
            fallbackLock.lock()
            fileFallback = true
            fallbackLock.unlock()
            print(line) // dest unavailable -> console fallback (ACR-7)
        }
    }

    @discardableResult
    private func tryWriteFile(_ line: String) -> Bool {
        PathResolver.ensureDir(logDirPath)
        let today = isoDateNow()
        let base = "\(service)-\(today).log"
        let filePath = logDirPath.appendingPathComponent(base)
        do {
            if !FileManager.default.fileExists(atPath: filePath.path) {
                FileManager.default.createFile(atPath: filePath.path, contents: nil)
            }
            let handle = try FileHandle(forWritingTo: filePath)
            defer { try? handle.close() }
            try handle.seekToEnd()
            guard let data = (line + "\n").data(using: .utf8) else { return false }
            try handle.write(contentsOf: data)
            rotateIfNeeded(filePath)
            return true
        } catch {
            return false
        }
    }

    /// Size rotation (10 MB split) + daily keep (<= 20 files). Best-effort —
    /// rotation never breaks the log path.
    private func rotateIfNeeded(_ filePath: URL) {
        do {
            let attrs = try FileManager.default.attributesOfItem(atPath: filePath.path)
            let size = (attrs[.size] as? NSNumber)?.uint64Value ?? 0
            if size >= rotation.sizeBytes {
                for n in stride(from: rotation.keep - 1, through: 1, by: -1) {
                    let from = numbered(filePath, n)
                    let to = numbered(filePath, n + 1)
                    if FileManager.default.fileExists(atPath: from.path) {
                        try? FileManager.default.moveItem(at: from, to: to)
                    }
                }
                try? FileManager.default.moveItem(at: filePath, to: numbered(filePath, 1))
            }
            if rotation.daily {
                let entries = try FileManager.default.contentsOfDirectory(
                    at: logDirPath, includingPropertiesForKeys: [.contentModificationDateKey])
                var rotating: [(URL, Date)] = []
                for e in entries {
                    let name = e.lastPathComponent
                    guard isRotatingLog(name, service) else { continue }
                    let mtime = (try? e.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate ?? .distantPast
                    rotating.append((e, mtime))
                }
                rotating.sort { $0.1 > $1.1 } // newest first
                if rotating.count > rotation.keep {
                    for (p, _) in rotating.dropFirst(rotation.keep) {
                        try? FileManager.default.removeItem(at: p)
                    }
                }
            }
        } catch {
            // best-effort — rotation never breaks the log path
        }
    }
}

func numbered(_ filePath: URL, _ n: Int) -> URL {
    URL(fileURLWithPath: "\(filePath.path).\(n)")
}

/// `true` for `<service>-YYYY-MM-DD.log[.N]` rotating-log names only (never
/// config records such as device_id.json).
func isRotatingLog(_ name: String, _ service: String) -> Bool {
    let prefix = service + "-"
    guard name.hasPrefix(prefix) else { return false }
    let rest = String(name.dropFirst(prefix.count))
    guard rest.count >= 10 else { return false }
    let chars = Array(rest.prefix(10))
    guard chars[4] == "-", chars[7] == "-" else { return false }
    guard chars[0...3].allSatisfy({ $0.isNumber }),
          chars[5...6].allSatisfy({ $0.isNumber }),
          chars[8...9].allSatisfy({ $0.isNumber }) else { return false }
    let tail = String(rest.dropFirst(10))
    if tail == ".log" { return true }
    if tail.hasPrefix(".log.") {
        return String(tail.dropFirst(5)).allSatisfy { $0.isNumber }
    }
    return false
}
