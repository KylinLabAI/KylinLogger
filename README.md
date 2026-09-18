# KylinLogger

Unified logging component for KylinLab products, version **0.1.0**.

KylinLogger wraps each product's existing logger so every log record follows
one standard structure, sensitive data is hidden automatically and guaranteed
by construction, one user action can be tracked end-to-end, and logs land in
the correct destination per environment — while products keep their existing
log statements working unchanged.

## Overview

Every KylinLab product historically built its own logging machinery, leading
to divergent log formats, device identities, and hand-written redaction
lists. KylinLogger is the single shared logging component: it implements the
[Unified Logging Contract](docs/engineering/unified-logging-contract.md) as
**one Rust core** (all logic, once) exposed through a stable C ABI, with thin
per-language glue wrappers. Redaction is delegated to the KylinMask SDK
(`logger-v1` profile) at a single sink chokepoint — no local deny-lists,
fail-closed by construction.

One-way dependency: `app → KylinLogger → KylinMask`.

## Legacy adapters (being retired)

> **Deprecated** — superseded by the `core/` + `wrappers/` architecture below.
> These per-language packages re-implemented the modules locally; each is being
> replaced wave-by-wave by a thin wrapper over the single core. **Do not add new
> logic here.** Redaction in every adapter is always delegated to the KylinMask
> SDK `logger-v1` profile (fail-closed).

| Adapter | Wraps | Runtime |
|---|---|---|
| [adapters/ts](adapters/ts/) | pino 9.x | Node.js 20/22 LTS, Electron |
| [adapters/python](adapters/python/) | loguru 0.7.x | CPython 3.11/3.12 |
| [adapters/rust](adapters/rust/) | — | Rust 2021 (edition) |
| [adapters/jslite](adapters/jslite/) | — | Any JS engine (zero-dep) |
| [adapters/dart](adapters/dart/) | — | Dart ≥3.0 |
| [adapters/swift](adapters/swift/) | — | Swift 5.9 (macOS 12+) |
| [adapters/cpp](adapters/cpp/) | — | C++17 (header-only) |
| [adapters/java](adapters/java/) | — | JDK 21 (zero deps) |
| [adapters/go](adapters/go/) | — | Go 1.21 (cgo→KylinMask) |
| [adapters/kotlin](adapters/kotlin/) | — | Kotlin/JVM 17 (Gradle) |

## Getting Started

The core binary + thin wrappers are consumed as **build artifacts from
KylinArtifacts** (or the local `dist/packages/` staging); each wrapper loads the
core at runtime (`KYLINLOGGER_LIB` / `KYLINLOGGER_DIR`, else the build tree).

```bash
# Local: build the core, then exercise a thin wrapper
scripts/build-script build --release
python wrappers/python/smoke.py

# Published: declare + pull the version-pinned binary artifact
artifact-cli add kylinlogger --version v0.1.0
artifact-cli pull
```

Adoption is one bootstrap change — existing log statements keep compiling:

```python
# Python wrapper (thin glue over the core C ABI)
from kylinlogger import init
logger = init(service="my-service", level="info")
logger.info("component", "user updated", {"user_id": 42})
```

```rust
// Rust wrapper
use kylinlogger::{init, InitOptions};
let logger = init(InitOptions { service: "my-service".into(), ..Default::default() })?;
logger.info("component", "user updated", None)?;
```

## Architecture (SSoT: `kylin-sdk-architecture.md`)

KylinLogger follows the Kylin SDK standard: **one Rust core + a C ABI + thin
per-language glue wrappers**.

```
wrappers/<lang>/   thin glue only (type ↔ C ABI, lifecycle, error mapping)
        │
include/kylinlogger.h   the stable C ABI (the SDK's API contract)
        │
core/             the SINGLE implementation (Rust): envelope, level-gate,
                  trace-context, device-id, async-queue, redaction-sink,
                  destinations, path-resolver → delegates redaction to the
                  KylinMask core (binary, over its C ABI)
```

- **All computation lives in `core/`**; wrappers contain no business logic.
- The core ships `cdylib` + `staticlib` + the C header; **source is never published**.
- Cross-language behavior is guaranteed by the one core plus conformance tests.

### Project Structure

- `core/` — the single Rust implementation (see [`core/README.md`](core/README.md))
- `include/kylinlogger.h` — the stable C ABI every wrapper depends on
- `wrappers/` — thin per-language bindings (python, rust, ts, dart, java ✅ verified; cpp/go/kotlin/swift source-only; jslite blocked — see [`wrappers/README.md`](wrappers/README.md))
- `scripts/build-script` — the **single** build engine (`build`/`test`/`clean`/`package`/`publish`)
- `test/` — centralized conformance suite (canonical fixtures + runners)
- `vendor/kylinmask/` — gitignored cache of the published KylinMask **binary packages** from KylinArtifacts (node_modules analogy — never source, never committed)
- `docs/` — engineering docs via symlinks into `kylin_app` (see `docs/references.md`)
- `dist/` — distribution root (`packages/` / `build/`; gitignored)
- `examples/` — integration demos
- `adapters/` — **legacy** per-language adapters, being retired as their wrappers land (superseded by the `core/` + `wrappers/` layout above)

## Configuration

Environment-driven, all keys optional:

| Key | Default | Meaning |
|---|---|---|
| `KYLIN_LOG_LEVEL` | `info` | severity gate (trace/debug/info/warn/error/fatal) |
| `KYLIN_LOG_DEST` | env-derived | `file`, `console` (comma-combined); `oslog`/`logcat` currently echo to stdout (reserved); set the dir via `KYLIN_LOG_DIR` |
| `KYLIN_LOG_DIR` | unified per-OS path | log **root** override (a per-service subdir is appended) |
| `KYLIN_TEST_MODE` | unset | redirect all writes to temp |

KylinMask dependency (set automatically by the conformance tooling):
`KYLINMASK_DIR` (binary package root; defaults to the gitignored
`vendor/kylinmask/` cache), `KYLINMASK_LIB` (explicit native lib path),
`KYLINMASK_PROFILE` (alternate `logger-v1.json`).

## Development

The single build engine is `scripts/build-script` (SSoT §6):

```bash
# Build the Rust core (cdylib + staticlib) and its C ABI header
scripts/build-script build --release

# Core tests + every wrapper smoke against the REAL core binary
# (missing toolchains SKIP with a loud !! warning — never a silent pass)
scripts/build-script test
scripts/build-script test --require core,py,rust,ts,dart,java,cpp   # CI gate

# Stage the release-shaped artifact: lib/<os>/<arch>/ + include/ + kylinlogger.json
scripts/build-script package

# Publish to KylinArtifacts (needs GITEE_RELEASE_TOKEN)
scripts/build-script publish --version v0.1.0
```

Direct wrapper smokes:

```bash
python wrappers/python/smoke.py
cargo run --example smoke --manifest-path wrappers/rust/Cargo.toml
```

Legacy adapters (being retired) still use `tools/build.py` during the migration.

## Contributing

See [AGENTS.md](AGENTS.md) for agent rules. Follow the workflow in
`docs/engineering/`; every change must keep the conformance suite green.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
