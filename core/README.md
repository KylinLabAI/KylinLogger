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

## One-way dependency

`KylinLogger core → KylinMask core` (binary only, over KylinMask's C ABI; never
source). The redaction profile is expected from the KylinMask package
(`configs/profiles/logger-v1.json`) — **not yet published**, so redaction is
fail-closed until it is.
