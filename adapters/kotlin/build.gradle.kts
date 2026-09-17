// KylinLogger — Kotlin/JVM adapter build.
//
// kotlin("jvm") 1.9+; NO external deps beyond kotlin-stdlib. Redaction is
// delegated to KylinMask `logger-v1` at RUNTIME via reflection (optional
// class `ai.kylinlab.kylinmask.MaskEngine`) — see RedactionSink.kt — so this
// module builds standalone. Fail-closed when the engine is absent.
//
// Build:  gradle build            (produces build/libs/kylinlogger-kotlin.jar)
plugins {
    kotlin("jvm") version "1.9.24"
}

// SDK version (shared across all KylinLogger adapters; must match tag core, e.g.
// v0.1.0-rc1 -> 0.1.0). Parsed by scripts/build.py's version gate.
version = "0.1.0"

repositories {
    mavenCentral()
}

dependencies {
    // kotlin-stdlib only — intentionally no other compile-time deps.
}

kotlin {
    jvmToolchain(21)
}

java {
    withSourcesJar()
}