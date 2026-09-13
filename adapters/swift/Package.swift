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
// KylinMask is consumed EXCLUSIVELY as the published binary package from
// KylinArtifacts (provisioned by `tools/build.py kylinmask-pull` into the
// gitignored vendor cache `vendor/kylinmask/`): the sink dlopens the packaged
// cdylib over the stable C ABI at runtime — NO Swift package dependency
// (policy: consume libraries, never source). There are NO third-party
// dependencies; everything else uses Foundation (and a pure-Swift SHA-256, no
// CryptoKit required).
import PackageDescription

let package = Package(
    name: "kylinlogger",
    platforms: [
        .macOS(.v12),
    ],
    products: [
        .library(name: "KylinLogger", targets: ["KylinLogger"]),
    ],
    targets: [
        .target(
            name: "KylinLogger",
            path: "Sources/KylinLogger"
        ),
    ]
)
