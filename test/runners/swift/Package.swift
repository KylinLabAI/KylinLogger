// swift-tools-version: 5.9
// KylinLogger conformance runner (Swift) — executes every E2E-* case from
// `test/fixtures/conformance.json` against the BUILT Swift adapter with the
// real KylinMask engine (SC8).
//
// Run (on macOS/Linux with a Swift toolchain):
//   swift run          # inside test/runners/swift
import PackageDescription

let package = Package(
    name: "kylinlogger-conformance",
    platforms: [
        .macOS(.v12),
    ],
    dependencies: [
        .package(path: "../../../adapters/swift"),
    ],
    targets: [
        .executableTarget(
            name: "kylinlogger-conformance",
            dependencies: [
                .product(name: "KylinLogger", package: "kylinlogger"),
            ],
            path: "Sources/kylinlogger-conformance"
        ),
    ]
)
