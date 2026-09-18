// swift-tools-version:5.9
import PackageDescription

// KylinLogger — thin Swift wrapper over the core C ABI.
// The C ABI (include/kylinlogger.h) is exposed via the `KylinLoggerC` system
// library target (see Sources/KylinLoggerC/module.modulemap).
let package = Package(
    name: "KylinLogger",
    products: [
        .library(name: "KylinLogger", targets: ["KylinLogger"]),
    ],
    targets: [
        .systemLibrary(name: "KylinLoggerC", path: "Sources/KylinLoggerC"),
        .target(
            name: "KylinLogger",
            dependencies: ["KylinLoggerC"],
            path: "Sources/KylinLogger"
        ),
    ]
)
