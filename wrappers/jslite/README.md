# wrappers/jslite — core prerequisite delivered; wrapper = TODO-003

> Status update 2026-11-10 (TODO-002): the WebAssembly core port is delivered.
> `python scripts/build.py build --platform wasm32 --lang rust --strict --allow-cross`
> now produces `lib/wasm32/kylinlogger.wasm` inside the platform-independent
> `...-any.tar.gz` asset. The measured blocker chain below is kept as history.

`js-lite` (browser / any JS engine, zero-dependency) requires the core to run
**inside** the JS engine. The remaining work — a thin WASM-backed wrapper with no
pure-JS fallback, the browser sample app and the headless-browser CI cell — is
tracked by **TODO-003** and deliberately not added by the core-port task.

Until TODO-003 lands there is still no `jslite` wrapper and `js-lite` stays
**not declared** in `scripts/build.py`'s `LANGS` — a binding that can produce no
asset must never be reported as green.

## Measured blocker chain (2026-11-08, `win-x64`) — historical

Both WebAssembly targets installed and resolved every dependency; the failure
was in the core's own source, so no jslite wrapper could exist until the core
was ported.

| Step | Command | Result |
|---|---|---|
| 1 | `cargo build --manifest-path core/Cargo.toml --target wasm32-unknown-unknown --release` | `error[E0432]: unresolved imports libloading::Library, libloading::Symbol` at `core/src/redaction_sink.rs:15`; libloading 0.8.9 gates those exports on `#[cfg(any(unix, windows, libloading_docs))]` |
| 2 | `rustup target add wasm32-wasip1`, then the same `cargo build --target wasm32-wasip1` | identical E0432 — a WASI shell does not bypass the gate |

The core sites that needed isolating were:

- `core/src/async_queue.rs` — `std::thread::Builder` drain worker and
  `std::thread::sleep` inside `flush()`.
- `core/src/destinations.rs`, `core/src/device_id.rs`,
  `core/src/path_resolver.rs` — filesystem paths; `core/src/redaction_sink.rs`
  — `std::fs::read_to_string` for the profile.

## Resolution (TODO-002)

- `libloading` is now a `cfg(not(target_arch = "wasm32"))` dependency and the
  KylinMask loader lives in a cfg-gated `native` module; on wasm32 the redactor
  is permanently fail-closed (`***`), never a raw fallback.
- `async_queue.rs` keeps its native drain thread unchanged and adds a
  thread-free synchronous drain driven by the host on wasm32.
- `wasm32` is registered in `PRODUCIBLE_SLUGS` and mapped to
  `wasm32-unknown-unknown` in `scripts/build.py`; its asset is addressed as
  `any` per the Kylin SDK architecture §3.
- `std::fs` and `SystemTime` compile for wasm32 but have no browser backing:
  a host-provided clock/sink is part of TODO-003's wrapper work, not this port.

Status: **core port DONE (TODO-002); wrapper still absent (TODO-003)**. The
historical blocker was measured above, not assumed.
