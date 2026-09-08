// KylinLogger — Kotlin/JVM adapter (standalone Gradle module).
//
// Mirror of `adapters/rust` (the verified reference). Self-contained: the
// only compile-time dependency is kotlin-stdlib. The KylinMask engine is an
// OPTIONAL runtime dependency resolved reflectively by `RedactionSink` (see
// `RedactionSink.kt`) — when it is absent or errors, every record is
// fail-closed (`***`), never raw.
rootProject.name = "kylinlogger-kotlin"