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
thin per-language adapters over each product's existing logger (wrap,
don't-rewrite). Redaction is delegated to the KylinMask SDK (`logger-v1`
profile) at a single sink chokepoint — no local deny-lists, fail-closed by
construction.

One-way dependency: `app → KylinLogger → KylinMask`.

## Adapters

Each adapter is a standalone package implementing the 9 core modules
(adapter, envelope, level-gate, trace-context, device-id, async-queue,
redaction-sink, destinations, path-resolver) with redaction always delegated
to the KylinMask SDK `logger-v1` profile (fail-closed).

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

```bash
# TS adapter
npm install @kylinlab/kylinlogger-ts    # published from dist/packages/

# Python adapter
pip install kylinlogger-python          # published from dist/packages/
```

Adoption is one bootstrap change — existing log statements keep compiling:

```ts
// TS
import { init } from '@kylinlab/kylinlogger-ts';
const logger = init({ service: 'my-service', level: 'info' });
logger.info('component', 'user updated', { user_id: 42 });
```

```python
# Python
from kylinlogger_python import init
logger = init(service="my-service", level="info")
logger.info("component", "user updated", {"user_id": 42})
```

## Project Structure

- `adapters/` — per-language adapters (ts, python, rust, jslite, dart, swift, cpp, java, go, kotlin), each a standalone package
- `test/` — centralized conformance suite (canonical fixtures + per-language runners)
- `vendor/kylinmask/` — gitignored cache of the published KylinMask **binary packages** from KylinArtifacts (provisioned by `tools/build.py kylinmask-pull`; node_modules analogy — never source, never committed)
- `docs/` — engineering docs via symlinks into `kylin_app` (see `docs/references.md`)
- `dist/` — centralized distribution root (packages / build / out; gitignored)
- `examples/` — integration demos per adapter
- `scripts/` — build, conformance, package scripts

## Configuration

Environment-driven, all keys optional:

| Key | Default | Meaning |
|---|---|---|
| `KYLIN_LOG_LEVEL` | `info` | severity gate (trace/debug/info/warn/error/fatal) |
| `KYLIN_LOG_DEST` | env-derived | `file[:dir]`, `console`, `oslog`, `logcat`, comma-combined |
| `KYLIN_LOG_DIR` | unified per-OS path | log directory override |
| `KYLIN_TEST_MODE` | unset | redirect all writes to temp |

KylinMask dependency (set automatically by the conformance tooling):
`KYLINMASK_DIR` (binary package root; defaults to the gitignored
`vendor/kylinmask/` cache), `KYLINMASK_LIB` (explicit native lib path),
`KYLINMASK_PROFILE` (alternate `logger-v1.json`).

## Development

```bash
# TS adapter: install, build, test
cd adapters/ts && npm install && npm run build && npm test

# Python adapter
cd adapters/python && pip install -e . && pytest

# Conformance suite — ALL adapters against the SAME shared fixtures
# (test/fixtures/conformance.json). First provision the one-way dependency as
# published BINARY packages from KylinArtifacts (gitignored vendor cache,
# sha256-verified — never a KylinMask source checkout):
python tools/build.py kylinmask-pull
python tools/build.py test                 # suites missing a package/profile/toolchain SKIP with a loud !! warning
python tools/build.py test --require ts,python   # CI gate: ts+python must PASS (red pre-rc2 until KylinMask ships logger-v1.json in-package)

## Contributing

See [AGENTS.md](AGENTS.md) for agent rules. Follow the workflow in
`docs/engineering/`; every change must keep the conformance suite green.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
