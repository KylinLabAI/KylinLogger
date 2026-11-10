// swift-tools-version:5.9
// Thin consumer of the PUBLISHED assets only. The XCFramework is resolved by
// the CI cell from `kylinlogger-<version>-ios-arm64.tar.gz`, and the Swift glue
// from `kylinlogger-<version>-swift-any.tar.gz`; neither is a repo path.
import PackageDescription

let package = Package(
    name: "KylinLoggerIOSSwift",
    platforms: [.iOS(.v15)],
    products: [
        .executable(name: "KylinLoggerIOSSwift", targets: ["KylinLoggerIOSSwift"]),
    ],
    targets: [
        .binaryTarget(
            name: "KylinLoggerCore",
            // Matches the published asset's `xcframework/KylinLogger.xcframework`.
            path: "vendor/xcframework/KylinLogger.xcframework"
        ),
        .target(
            name: "KylinLoggerIOSSwift",
            dependencies: ["KylinLoggerCore"],
            path: "Sources",
            // The CI cell copies the single shared catalog here.
            resources: [.copy("cases.json")]
        ),
    ]
)
