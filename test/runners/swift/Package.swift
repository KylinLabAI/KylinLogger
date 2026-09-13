// swift-tools-version: 5.9
// KylinLogger conformance runner (Swift) — executes every E2E-* case from
// `test/fixtures/conformance.json` against the BUILT Swift adapter with the
// real KylinMask engine (SC8).
//
// Run (on macOS/Linux with a Swift toolchain):
//   swift run          # inside test/runners/swift
//
// The adapter is linked through `.deps/kylinlogger`, a gitignored relative
// symlink materialized by `tools/build.py` (-> ../../../../adapters/swift). The
// leaf gives the path package a non-colliding identity ("kylinlogger" vs the
// runner's own dir-derived identity "swift"); a direct ../../../adapters/swift
// reference would make BOTH packages identity "swift" and fail resolution.
import PackageDescription

let package = Package(
    name: "kylinlogger-conformance",
    platforms: [
        .macOS(.v12),
    ],
    dependencies: [
        .package(path: ".deps/kylinlogger"),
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
