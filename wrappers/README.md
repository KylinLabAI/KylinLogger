# wrappers/ — thin per-language bindings

Per `kylin-sdk-architecture.md` §2/§4, each directory here is an independently
publishable **thin** package. Wrappers do **type conversion + lifecycle +
error-code mapping only** — no business logic, no caching, no thread
management. All behavior lives in [`../core`](../core) and is reached through
[`../include/kylinlogger.h`](../include/kylinlogger.h).

| Wrapper | Binding mechanism | Status |
|---|---|---|
| [`python/`](python/) | `ctypes` (stdlib, zero-dependency) | ✅ verified |
| [`rust/`](rust/) | thin FFI crate (`libloading`; runtime binary load) | ✅ verified |
| [`ts/`](ts/) | `koffi` (Node FFI, no compile) | ✅ verified |
| [`dart/`](dart/) | `dart:ffi` | ✅ verified |
| [`java/`](java/) | `java.lang.foreign` (FFM, JDK 21) on desktop; JNI backend (`src/android`) on Android, where FFM does not exist | ✅ verified (`sampleWinJavaTest`, `sampleAndroidKotlinTest`) |
| [`cpp/`](cpp/) | header-only RAII + direct link to the C ABI | ✅ verified (`sampleWinCppTest`) |
| [`go/`](go/) | `cgo` | ✅ verified (`sampleWinGoTest`) |
| [`kotlin/`](kotlin/) | Kotlin/JVM facade over the Java wrapper (FFM on desktop, JNI on Android) | ✅ verified (`sampleWinKotlinTest`, `sampleAndroidKotlinTest`) |
| [`swift/`](swift/) | C interop (SwiftPM `KylinLoggerC` module) | ✅ verified (`sampleWinSwiftTest`) |
| [`arkts/`](arkts/) | NAPI bridge + ArkTS facade, packaged as an `.har` | 📦 HAR build verified; runtime pending a HarmonyOS device |
| [`jslite/`](jslite/) | WASM linear-memory glue over the C ABI (`WebAssembly.instantiate`) | ✅ offline E2E green (`build.py test --lang js-lite --strict`); headless-browser run pending provisioning |

> Directory names follow the repo's legacy naming: `ts` ≡ standard `wrappers/node`,
> `jslite` ≡ standard `wrappers/js-lite`.

`wrappers/java` carries a second source set, `src/android`, for the JVM host
without FFM (`java.lang.foreign` does not exist on Android): same FQCN and public
API as the FFM backend, backed by a C++ JNI shim over the same C ABI. The desktop
package still compiles `src/main` only; `test/e2e/samples/sampleAndroidKotlinTest`
compiles the Android set with `javac`/`d8` and runs the Kotlin facade unchanged.

## Rules

- A wrapper's public API follows its language's conventions, but semantics are
  **exactly** the core's — no wrapper-private features (§4 rule 3).
- The core binary is **not embedded**; it is loaded at runtime by
  "product+version+platform": `KYLINLOGGER_LIB` (the library FILE) →
  `KYLINLOGGER_DIR[/lib]` → the OS loader path. There is deliberately **no**
  in-tree fallback, because the single artifact root `build/` is host-dependent;
  `scripts/build.py` prints both after `build` and exports both for every `test`
  smoke — §4 rule 2.
- The wrapper never re-implements redaction, envelope, levels, trace, device id,
  destinations, or rotation.
- ABI limitation: strings cross the boundary as UTF-8, NUL-terminated
  ([`../include/kylinlogger.h`](../include/kylinlogger.h)), so a value containing
  an embedded NUL truncates at that byte. No wrapper may pass one to the core.

## Testing

Each verified wrapper ships a smoke test that exercises the **real** core binary;
run them all through the single entry point:

```bash
python scripts/build.py test --lang rust,python,node,dart,kotlin --strict
```

Every smoke is driven by the shared fixture `test/fixtures/conformance.json`
(the engine injects it as `KYLIN_CONF_*`), so the contract is defined once and
validated identically across languages.

A wrapper whose toolchain is missing SKIPs **loudly** (never a silent pass);
`--strict` makes both a missing toolchain and any un-verifiable declared piece
fatal, which is why every CI call carries it.

Verification level per binding: every wrapper above now runs against the REAL
core binary — the per-language smokes plus the cross-language E2E samples in
[`../test/e2e/samples/`](../test/e2e/samples/) (`sampleWinRustTest`,
`sampleWinPythonTest`, `sampleWinNodeTest`, `sampleWinDartTest`,
`sampleWinJavaTest`, `sampleWinCppTest`, `sampleWinGoTest`,
`sampleWinKotlinTest`, `sampleWinSwiftTest`). The measured per-platform matrix
is [`../test/e2e/baseline.md`](../test/e2e/baseline.md).
