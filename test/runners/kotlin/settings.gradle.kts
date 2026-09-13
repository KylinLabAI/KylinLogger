// KylinLogger — Kotlin/JVM conformance runner build.
//
// Mirror of `test/runners/rust` (the verified reference): the Gradle
// equivalent of the Rust runner's path dependency
// `kylinlogger = { path = "../../../adapters/rust" }` — this build includes the
// Kotlin adapter (`adapters/kotlin`) as a subproject and runs every E2E-* case
// from `test/fixtures/conformance.json` against it with the real KylinMask
// engine (SC8).
//
// The KylinMask engine used by the runner is resolved REFLECTIVELY at runtime:
// the repo-owned `ai.kylinlab.kylinmask.MaskEngine` + minimal JNA facade
// (compiled from `src/main/java`) loads the published BINARY package that
// `tools/build.py kylinmask-pull` stages into the gitignored vendor cache
// (`KYLINMASK_DIR`, else `<repo>/vendor/kylinmask`). NO KylinMask source is
// consumed.

rootProject.name = "kylinlogger-conformance"

pluginManagement {
    repositories {
        gradlePluginPortal()
        mavenCentral()
    }
}

plugins {
    // Toolchain auto-provisioning: `adapters/kotlin` pins `jvmToolchain(17)`.
    // On a machine without a JDK 17 Gradle downloads one; CI usually has it.
    id("org.gradle.toolchains.foojay-resolver-convention") version "0.8.0"
}

include(":kylinlogger-kotlin")
project(":kylinlogger-kotlin").projectDir = file("../../../adapters/kotlin")

dependencyResolutionManagement {
    repositories {
        mavenCentral()
    }
}
