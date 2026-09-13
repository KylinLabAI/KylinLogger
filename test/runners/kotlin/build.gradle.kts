// KylinLogger — Kotlin/JVM conformance runner (mirror of
// `test/runners/rust/src/main.rs`). Executes EVERY E2E-* case from
// `test/fixtures/conformance.json` against the built adapter with the real
// KylinMask engine (SC8).
//
// Run:  gradle -p test/runners/kotlin run
//
// What this build wires up:
//  - `project(":kylinlogger-kotlin")`  — the adapter (see settings.gradle.kts).
//  - KylinMask engine on the runtime classpath — the adapter resolves
//    `ai.kylinlab.kylinmask.MaskEngine` REFLECTIVELY at runtime (optional dep),
//    so the runner carries the engine facade itself under
//    src/main/java/ai/kylinlab/kylinmask/: MaskEngine (the class the adapter
//    looks up) + KylinMask (a minimal JNA binding over the stable C ABI).
//    NO KylinMask source is compiled — the native lib is the published binary
//    package from the gitignored vendor cache (provisioned by
//    `tools/build.py kylinmask-pull`). An absent package still builds; the
//    redaction cases then fail-closed and report FAIL.
//  - `-Djna.library.path=<KylinMask package>/lib` for the packaged cdylib, and
//    `--add-opens java.base/java.lang=ALL-UNNAMED` because the runner mutates
//    process env (withEnv/workspace) and re-spawns itself for the child
//    probes (device stability / container stdout).

plugins {
    kotlin("jvm") version "1.9.24"
    application
}

repositories {
    mavenCentral()
}

// --- KylinMask binary package (vendor cache; KYLINMASK_DIR overrides) -------
val kylinMaskRoot: File = providers.environmentVariable("KYLINMASK_DIR")
    .map { File(it) }
    .orElse(providers.provider {
        // Repo root is three levels up from test/runners/kotlin.
        File(rootProject.projectDir, "../../../vendor/kylinmask")
    })
    .get()

val kmNativeLib = File(kylinMaskRoot, "lib")

dependencies {
    implementation(project(":kylinlogger-kotlin"))
    // JNA for the repo-owned KylinMask facade compiled from src/main/java.
    implementation("net.java.dev.jna:jna:5.14.0")
}

// Pin the JDK: JDK 25 changed ProcessEnvironment internals and breaks the
// child-probe env mirroring (String -> ProcessEnvironment$Variable CCE), and
// the adapter emits Java 17 bytecode. Set on the `java` toolchain so the
// application `run` launcher also uses it (KGP follows this toolchain too).
java {
    toolchain {
        languageVersion.set(JavaLanguageVersion.of(17))
    }
}

application {
    mainClass.set("MainKt")
}

tasks.named<JavaExec>("run") {
    if (kmNativeLib.isDirectory) {
        systemProperty("jna.library.path", kmNativeLib.absolutePath)
    }
    // Env mutation (workspace/withEnv) pokes the JDK's private env map
    // (`System.getenv()` unmodifiable wrapper → field `m` lives in java.util;
    // its backing `theEnvironment` map in java.lang). Both modules must be open.
    jvmArgs(
        "--add-opens", "java.base/java.lang=ALL-UNNAMED",
        "--add-opens", "java.base/java.util=ALL-UNNAMED",
    )
}
