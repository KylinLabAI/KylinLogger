// swift-tools-version: 5.9
// KylinLogger — brand-agnostic logging SDK (Swift adapter).
//
// The log pipeline is:
//   gate -> envelope -> async-queue -> redaction-sink -> destinations
//
// Every failure on the log path is fail-closed: a safe placeholder (`***`) or
// a drop — never raw sensitive data, never a crash. Sink redaction is always
// delegated to KylinMask `logger-v1` (one-way dependency KylinLogger →
// KylinMask; no local deny-list, no reverse import).
//
// The only dependency is the KylinMask Swift wrapper (a path dependency to the
// canonical sibling checkout `Workspace/KylinMask/KylinMask`, matching how CI
// provisions the SDKs and mirroring the Rust adapter's path dependency on the
// KylinMask core crate). There are NO third-party dependencies; everything
// else uses Foundation (and a pure-Swift SHA-256, no CryptoKit required).
import PackageDescription

let package = Package(
    name: "kylinlogger",
    platforms: [
        .macOS(.v12),
    ],
    products: [
        .library(name: "KylinLogger", targets: ["KylinLogger"]),
    ],
    dependencies: [
        // One-way dependency (KylinLogger -> KylinMask). The path assumes the
        // canonical sibling checkout layout
        // (`Workspace/KylinMask/KylinMask` next to `Workspace/KylinLogger/KylinLogger`),
        // matching how CI provisions the SDKs. For a standalone checkout,
        // point this at a local KylinMask clone
        // (e.g. `git = "https://gitee.com/KylinLab/KylinMask.git", tag = "v1.2.0"`).
        .package(path: "../../../../KylinMask/KylinMask/wrappers/swift"),
    ],
    targets: [
        .target(
            name: "KylinLogger",
            dependencies: [
                .product(name: "KylinMask", package: "KylinMask"),
            ],
            path: "Sources/KylinLogger"
        ),
    ]
)
