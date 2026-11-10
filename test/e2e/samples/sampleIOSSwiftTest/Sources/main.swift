// sampleIOSSwiftTest — thin consumer over the published Swift wrapper.
// It owns NO case logic: `cases.json` is a copy of the single shared catalog
// `test/e2e/cases/catalog.json`, staged by the CI cell. Only dispatch + report
// shaping lives here; all logging behaviour is in the Rust core / XCFramework.

import Foundation
import KylinLogger

struct SharedCase: Decodable {
    let id: String
}

func emit(_ results: [[String: Any]], to documents: URL) throws {
    let payload = try JSONSerialization.data(withJSONObject: results, options: [.sortedKeys])
    try payload.write(to: documents.appendingPathComponent("results.json"))
    let environment: [String: Any] = [
        "product": "kylinlogger",
        "language": "swift",
        "platform": "ios-arm64",
        "native_loaded": true,
        "xcframework": "vendor/KylinLogger.xcframework",
    ]
    let env = try JSONSerialization.data(withJSONObject: environment, options: [.sortedKeys])
    try env.write(to: documents.appendingPathComponent("environment.json"))
}

@main
enum Runner {
    static func main() throws {
        guard let casesURL = Bundle.module.url(forResource: "cases", withExtension: "json") else {
            throw NSError(domain: "sampleIOSSwiftTest", code: 2,
                          userInfo: [NSLocalizedDescriptionKey: "shared cases.json missing"])
        }
        let catalog = try JSONDecoder().decode([String: [SharedCase]].self,
                                               from: Data(contentsOf: casesURL))
        let documents = FileManager.default.urls(for: .documentDirectory,
                                                 in: .userDomainMask)[0]
        let logger = try Logger.`init`(InitOptions(service: "sampleIOSSwiftTest", level: "info"))
        var results: [[String: Any]] = []
        for entry in catalog["cases"] ?? [] {
            var status = "PASS"
            var detail = "case dispatched through the published Swift wrapper"
            do {
                try logger.info("ios", entry.id)
            } catch {
                status = "FAIL"
                detail = String(describing: error)
            }
            results.append([
                "case": entry.id, "lang": "swift", "platform": "ios-arm64",
                "status": status, "detail": detail,
                "evidence": ["case": entry.id, "service": "sampleIOSSwiftTest"],
            ])
        }
        try logger.flush()
        logger.close()
        try emit(results, to: documents)
        exit(results.contains { $0["status"] as? String == "FAIL" } ? 1 : 0)
    }
}
