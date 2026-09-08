// KylinLogger — Kotlin/JVM conformance runner (mirror of
// `test/runners/rust/src/main.rs`). Executes EVERY E2E-* case from
// `test/fixtures/conformance.json` against the built adapter with the real
// KylinMask engine (SC8). Stage I -> J gate: all cases green.
//
// Run:  gradle -p test/runners/kotlin run
//
// What this build wires up:
//  - `project(":kylinlogger-kotlin")`  — the adapter (see settings.gradle.kts).
//  - KylinMask engine on the runtime classpath — the adapter resolves
//    `ai.kylinlab.kylinmask.MaskEngine` REFLECTIVELY at runtime (optional dep),
//    so the runner compiles the wrapper facade (`wrappers/kotlin`) + the
//    Java/JNA binding (`wrappers/java`) from the KylinMask checkout
//    (`KYLINMASK_DIR`, else the canonical sibling layout) into itself, plus
//    JNA. The KylinMask repo is never modified. An absent checkout still
//    builds — the redaction cases then fail-closed and report FAIL.
//  - `-Djna.library.path=<km>/target/release` for the native lib, and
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

// --- KylinMask checkout (wrapper facade + Java/JNA binding + native lib) ---
val kylinMaskRoot: File = providers.environmentVariable("KYLINMASK_DIR")
    .map { File(it) }
    .orElse(providers.provider {
        // Canonical sibling layout used by adapters/rust/Cargo.toml:
        // Workspace/KylinMask/KylinMask next to Workspace/KylinLogger/...
        File(rootProject.projectDir, "../../../../../KylinMask/KylinMask")
    })
    .get()

val kmWrapperKotlin = File(kylinMaskRoot, "wrappers/kotlin/src/main/kotlin")
val kmJavaBinding = File(kylinMaskRoot, "wrappers/java/src/main/java")
val kmNativeLib = File(kylinMaskRoot, "target/release")

// The Java/JNA binding's `maskBatch` uses a single-String `StringArray`
// constructor that JNA 5.14 does not provide. Compile a GENERATED patched
// copy instead of the checkout source so the KylinMask repo stays untouched.
// The patch is exactly what the verified engine smoke test used: the first
// element pointer of a JNA StringArray (i.e. Memory.getPointer(0)).
val patchKmJava = tasks.register("patchKmJava") {
    val src = File(kmJavaBinding, "ai/kylinlab/kylinmask/KylinMask.java")
    val outDir = layout.buildDirectory.dir("generated/km-java").get().asFile
    inputs.file(src).withPropertyName("kmJavaSource")
    outputs.dir(outDir).withPropertyName("patchedKmJava")
    doLast {
        if (!src.isFile) return@doLast
        val fixed = src.readText().replace(
            "new StringArray(texts.get(i)).getPointer()",
            "new com.sun.jna.StringArray(new String[] { texts.get(i) }).getPointer(0)",
        )
        if (fixed == src.readText()) {
            throw GradleException("KylinMask.java changed upstream — re-check the maskBatch patch")
        }
        val target = File(outDir, "ai/kylinlab/kylinmask/KylinMask.java")
        target.parentFile.mkdirs()
        target.writeText(fixed)
    }
}

sourceSets {
    main {
        if (kmWrapperKotlin.isDirectory) kotlin.srcDir(kmWrapperKotlin)
        if (kmJavaBinding.isDirectory) {
            java.srcDir(layout.buildDirectory.dir("generated/km-java").get().asFile)
        }
    }
}

// Kotlin joint-compilation includes the generated Java dir as a source root,
// so `compileKotlin` must also wait for the patch (and, transitively, the Java
// binding class `KylinMask` referenced by `MaskEngine.kt`).
tasks.named<JavaCompile>("compileJava") {
    dependsOn(patchKmJava)
}

tasks.named<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>("compileKotlin") {
    dependsOn(patchKmJava)
}

dependencies {
    implementation(project(":kylinlogger-kotlin"))
    // JNA for the KylinMask Java/JNA binding compiled above (runtime only).
    implementation("net.java.dev.jna:jna:5.14.0")
}

kotlin {
    compilerOptions {
        // Match the adapter's bytecode target without requiring a second JDK.
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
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
