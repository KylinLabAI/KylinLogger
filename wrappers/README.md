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
| [`java/`](java/) | `java.lang.foreign` (FFM, JDK 21 preview) | ✅ verified |
| [`cpp/`](cpp/) | header-only RAII + direct link to the C ABI | source (needs a C/C++ toolchain) |
| [`go/`](go/) | `cgo` | source (needs a Go toolchain) |
| [`kotlin/`](kotlin/) | Kotlin/JVM facade over the Java wrapper | source only (needs `kotlinc`) |
| [`swift/`](swift/) | C interop (SwiftPM `KylinLoggerC` module) | source only (needs Swift) |
| [`jslite/`](jslite/) | — | **blocked**: needs a WASM core build (see its README) |

> Directory names follow the repo's legacy naming: `ts` ≡ standard `wrappers/node`,
> `jslite` ≡ standard `wrappers/js-lite`.

## Rules

- A wrapper's public API follows its language's conventions, but semantics are
  **exactly** the core's — no wrapper-private features (§4 rule 3).
- The core binary is **not embedded**; it is loaded at runtime by
  "product+version+platform" (env: `KYLINLOGGER_LIB` / `KYLINLOGGER_DIR`, else
  the repo build tree, else the OS loader path) — §4 rule 2.
- The wrapper never re-implements redaction, envelope, levels, trace, device id,
  destinations, or rotation.

## Testing

Each verified wrapper ships a smoke test that exercises the **real** core binary;
run them all through the single engine:

```bash
scripts/build-script test --require core,py,rust,ts,dart,java,cpp
```

Every smoke is driven by the shared fixture `test/fixtures/conformance.json`
(the engine injects it as `KYLIN_CONF_*`), so the contract is defined once and
validated identically across languages.

A wrapper whose toolchain is missing SKIPs **loudly** (never a silent pass);
`--require` makes a chosen set fatal.
