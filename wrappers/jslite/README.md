# wrappers/jslite — BLOCKED (no WASM core yet)

`js-lite` (browser / any JS engine, zero-dependency) requires the core to run
**inside** the JS engine. The current core is a native Rust `cdylib` that:

- spawns a drain **thread** (`core/src/async_queue.rs`), and
- uses OS threads + filesystem I/O — neither exists in a browser.

To ship `jslite`, the core must first be built for **WebAssembly**
(`wasm32-*`) with a threading-free async path (no `std::thread`, no direct fs).
That is a core change, tracked as a follow-up.

Until then there is no `jslite` wrapper and `js-lite` is deliberately **not
declared** in `scripts/build.py`'s `LANGS` — a binding that can produce no asset
must never be reported as green.

Status: **blocked** — the WASM core build is tracked as a follow-up.
