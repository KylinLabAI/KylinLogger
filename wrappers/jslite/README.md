# wrappers/jslite — BLOCKED (no WASM core yet)

`js-lite` (browser / any JS engine, zero-dependency) requires the core to run
**inside** the JS engine. The current core is a native Rust `cdylib` that:

- spawns a drain **thread** (`core/src/async_queue.rs`), and
- uses OS threads + filesystem I/O — neither exists in a browser.

To ship `jslite`, the core must first be built for **WebAssembly**
(`wasm32-*`) with a threading-free async path (no `std::thread`, no direct fs).
That is a core change, tracked as a follow-up.

Until then there is no `jslite` wrapper; `scripts/build-script test` reports the
suite as a **loud SKIP** (never a silent pass).

Status: **blocked** — see the migration plan §11.2.
