# wrappers/ — thin per-language bindings

Per `kylin-sdk-architecture.md` §2/§4, each directory here is an independently
publishable **thin** package. Wrappers do **type conversion + lifecycle +
error-code mapping only** — no business logic, no caching, no thread
management. All behavior lives in [`../core`](../core) and is reached through
[`../include/kylinlogger.h`](../include/kylinlogger.h).

| Wrapper | Binding mechanism | Status |
|---|---|---|
| [`python/`](python/) | `ctypes` (stdlib, zero-dependency) | ✅ implemented + smoke-green |
| [`rust/`](rust/) | thin FFI crate (`libloading`; runtime binary load) | ✅ implemented + smoke-green |
| [`cpp/`](cpp/) | header-only RAII + direct link to the C ABI | ✅ source provided (build skipped without a C/C++ toolchain) |

## Rules

- A wrapper's public API follows its language's conventions, but semantics are
  **exactly** the core's — no wrapper-private features (§4 rule 3).
- The core binary is **not embedded**; it is loaded at runtime by
  "product+version+platform" (env: `KYLINLOGGER_LIB` / `KYLINLOGGER_DIR`, else
  the repo build tree, else the OS loader path) — §4 rule 2.
- The wrapper never re-implements redaction, envelope, levels, trace, device id,
  destinations, or rotation.

## Testing

Each wrapper ships a smoke test that exercises the **real** core binary:

```bash
python wrappers/python/smoke.py                     # ctypes wrapper
cargo run --example smoke --manifest-path wrappers/rust/Cargo.toml
```

or run them all through the single engine:

```bash
scripts/build-script test --require py,rust
```

Remaining wrappers (ts, go, dart, swift, kotlin, java, jslite) follow the same
pattern and are added wave-by-wave (see the migration plan).
