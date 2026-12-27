# core/ — the single KylinLogger implementation

Per `kylin-sdk-architecture.md` §2 (the SSoT), **all** KylinLogger logic lives
here, once. Every language wrapper (`wrappers/<lang>/`) is thin glue over the C
ABI declared in [`../include/kylinlogger.h`](../include/kylinlogger.h).

## Modules (each owns one functional requirement)

| Module | Responsibility | ACR |
|---|---|---|
| `adapter.rs` | orchestrator: `init` → gate → envelope → queue → sink → destinations | — |
| `envelope.rs` | 9-field JSON envelope assembly | ACR-1 |
| `level_gate.rs` | six-tier severity vocabulary + gates | ACR-2 |
| `trace_context.rs` | `trace_id`/`span_id` thread-local carrier + `X-Trace-Id` | ACR-3 |
| `device_id.rs` | `SHA-256(stable_id)[:16]`, persisted | ACR-4 |
| `redaction_sink.rs` | delegate masking to KylinMask `logger-v1` (fail-closed) | ACR-5 |
| `destinations.rs` | rotating file / console sinks, per-OS paths | ACR-6/7 |
| `async_queue.rs` | bounded non-blocking queue, drop-oldest + counter | ACR-8 |
| `path_resolver.rs` | unified per-OS log/config dirs | §12 |

## Artifacts & C ABI

`crate-type = ["cdylib", "staticlib", "rlib"]` → `kylinlogger.{dll|so|dylib}`
(dynamic), the static lib, and the `include/kylinlogger.h` C ABI (the stable
boundary). Handle pattern + `i32` error codes; panics never cross the boundary.

## Build & test

```bash
python scripts/build.py build --lang rust --strict   # cargo build (cdylib + staticlib)
python scripts/build.py test --lang rust --strict    # core unit tests + Rust binding smoke
```

## wasm32 target

The same core also compiles for `wasm32-unknown-unknown`:

```bash
python scripts/build.py build --platform wasm32 --lang rust --strict --allow-cross
python scripts/build.py package --platform wasm32 --strict --allow-cross
```

Host-only code is isolated by `#[cfg(not(target_arch = "wasm32"))]` in exactly
two places: the `libloading`-based KylinMask loader (`redaction_sink.rs`, moved
into a `native` module) and the async drain worker thread (`async_queue.rs`).
`libloading` is a target-scoped dependency in `Cargo.toml` because it does not
export `Library` / `Symbol` on wasm32.

On wasm32 the queue is driven synchronously by the host from `enqueue`/`flush`
(no `std::thread`), and the redactor is permanently **fail-closed** (`***`) —
there is no local deny-list and no raw fallback. Both keep the native path
**behaviourally unchanged** (semantics and control flow are the same; the loader
was moved into a cfg-gated module and reformatted), so this is still one
implementation, not a parallel browser core. The produced asset is platform-independent (`...-any.tar.gz`,
with `lib/wasm32/kylinlogger.wasm` inside); `wasm32` remains a build-stage slug
and never enters an asset name.

Not covered here (TODO-003): the browser wrapper, a host-provided clock/sink,
and the headless-browser E2E cell. `std::fs` and `SystemTime` compile for
`wasm32-unknown-unknown` but have no browser backing yet; their **runtime**
behaviour (clock, file destinations) has NOT been verified inside a browser
engine by this task and is treated as a no-op until that host sink exists. The
acceptance here is a compiling, packaged WASM core artifact — nothing more.

## One-way dependency

`KylinLogger core → KylinMask core` (binary only, over KylinMask's C ABI; never
source). The `logger-v1` redaction profile is this app's own consumer config
(`configs/profiles/logger-v1.json`), staged into the bundle beside the KylinMask
native engine; KylinMask ships only the engine binary.
