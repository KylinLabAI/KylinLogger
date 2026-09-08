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

repositories {
    mavenCentral()
}

dependencies {
    // kotlin-stdlib only — intentionally no other compile-time deps.
}

kotlin {
    jvmToolchain(17)
}

java {
    withSourcesJar()
}