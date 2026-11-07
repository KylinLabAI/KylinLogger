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

## Measured blocker chain (2026-11-08, `win-x64`)

Both WebAssembly targets install and resolve every dependency; the failure is in
the core's own source, so no jslite wrapper can exist until the core is ported.

| Step | Command | Result |
|---|---|---|
| 1 | `cargo build --manifest-path core/Cargo.toml --target wasm32-unknown-unknown --release` | `error[E0432]: unresolved imports libloading::Library, libloading::Symbol` at `core/src/redaction_sink.rs:15`; libloading 0.8.9 gates those exports on `#[cfg(any(unix, windows, libloading_docs))]` (`src/lib.rs:52`) |
| 2 | `rustup target add wasm32-wasip1`, then the same `cargo build --target wasm32-wasip1` | identical E0432 — a WASI shell does not bypass the gate, so it is not a usable intermediate step |

After the `libloading` seam is cfg-gated, these core sites are the next
compile/runtime blockers and must be addressed in the same core change:

- `core/src/async_queue.rs:76` — `std::thread::Builder::new()` drain worker;
  `:128` — `std::thread::sleep` inside `flush()`.
- `core/src/destinations.rs:6,105` — `std::fs` + `OpenOptions` file sink;
  `core/src/device_id.rs:57` and `core/src/path_resolver.rs:109` —
  `fs::create_dir_all`; `core/src/redaction_sink.rs:157` —
  `std::fs::read_to_string`.

Required core changes (prerequisite, outside this plan's code scope): cfg-gate
the KylinMask loader seam, replace the drain thread with a pump/poll entry point
the JS host drives, and route file I/O through a host-provided sink. Only then
can `wasm32-unknown-unknown` be added to `scripts/build.py` and the Playwright
sample (`sampleWebJsLiteTest`) follow.

Status: **blocked on the core port** — the blocker is measured above, not
assumed.
