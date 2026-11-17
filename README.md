# KylinLogger

Unified logging component for KylinLab products.

> The version is declared once and gated: `core/Cargo.toml` (canonical) + the root
> `VERSION` file + every per-language wrapper manifest — see
> [`scripts/README.md`](scripts/README.md). This README deliberately carries no
> version literal, because it is copied into every published package.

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

## Getting Started

The core binary + thin wrappers are consumed as **build artifacts from
KylinArtifacts** (or the local `build/dist/` staging). Each wrapper loads the core
at runtime in the order `KYLINLOGGER_LIB` (the library file) → `KYLINLOGGER_DIR[/lib]`
→ the OS loader — there is deliberately **no** in-tree fallback, because the single
artifact root is `build/` and its path is host-dependent. `scripts/build.py` prints
that pair after `build` and exports both for every `test` smoke.

```bash
# Local: build the core, then exercise a thin wrapper through the single entry point
python scripts/build.py build --lang rust --strict
python scripts/build.py test --lang python --strict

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
- `wrappers/` — thin per-language bindings (python, rust, ts, dart, java ✅ verified; cpp/go/kotlin/swift source-only; `jslite` is a WASM-backed browser wrapper with an offline E2E gate — see [`wrappers/README.md`](wrappers/README.md))
- `scripts/build.py` — the **single** build entry point (`build`/`test`/`clean`/`package`/`publish`; see [`scripts/README.md`](scripts/README.md))
- `test/` — canonical conformance fixtures (`fixtures/`)
- `vendor/kylinmask/` — gitignored cache of the published KylinMask **binary packages** from KylinArtifacts (node_modules analogy — never source, never committed)
- `docs/` — engineering docs via symlinks into `kylin_app` (see `docs/references.md`)
- `build/` — the **single** artifact root (gitignored): `build/<platform>/<config>/` intermediates + `build/dist/` delivery staging
- `examples/` — integration demos

## Configuration

Environment-driven, all keys optional:

| Key | Default | Meaning |
|---|---|---|
| `KYLIN_LOG_LEVEL` | `info` | severity gate (trace/debug/info/warn/error/fatal) |
| `KYLIN_LOG_DEST` | env-derived | `file`, `console` (comma-combined); `oslog`/`logcat` currently echo to stdout (reserved); set the dir via `KYLIN_LOG_DIR` |
| `KYLIN_LOG_DIR` | unified per-OS path | log **root** override (a per-service subdir is appended) |
| `KYLIN_TEST_MODE` | unset | redirect all writes to temp |

KylinMask dependency (consumed as a published binary, never source):
populate it with `python scripts/build.py deps --kylinartifacts-dir <KylinArtifacts checkout>`
(`kylinmask@v0.1.0-rc4` is declared in `kylinartifacts.json` and pinned by
`kylinartifacts.lock`; `deps` is `kyart install --frozen`, which installs the locked
package into the gitignored `vendor/kylinmask/` cache). The loader reads `KYLINMASK_DIR`
(binary package root; defaults to `vendor/kylinmask/`), `KYLINMASK_LIB` (explicit native
lib path), `KYLINMASK_PROFILE` (alternate `logger-v1.json`). When the package is absent,
redaction stays FAIL-CLOSED (`***`).

That is a **direct** declaration — `kylinartifacts.json` lists only what this repo uses
directly. The published packages declare it for themselves as well: that declaration drives
`dependencies` in each package's in-package `kylinlogger.json`, so a **downstream consumer
declares only `kylinlogger`** and `kyart install` resolves the whole closure (linking
`vendor/kylinmask` beside `vendor/kylinlogger`) — no hop has to be named by hand.

## Development

The single build entry point is `scripts/build.py` (owned by the
`app-release-build-script-creator` contract; the workflows only orchestrate):

```bash
# Build the Rust core (cdylib + staticlib) and stage
# kylinlogger-<version>-<platform>.tar.gz into build/dist/.
# `--platform` omitted = the host-native target (CI pins it in its build/package
# steps; `test` runs host-native and `publish` reads the staged `build/dist/`).
python scripts/build.py build --lang rust --version v0.1.0 --strict
python scripts/build.py package --version v0.1.0 --strict

# Core tests + every binding's smoke against the REAL core binary
# (a missing toolchain prints `skip`; under --strict it is FATAL).
# CI runs one row per OS (see .github/workflows/ci.yml); locally use what you have:
python scripts/build.py test --version v0.1.0
python scripts/build.py test --lang rust,python,node,dart,kotlin --strict

# Graded cleanup (the default never touches build/.cache)
python scripts/build.py clean:artifact

# Publish to KylinArtifacts (needs GITEE_RELEASE_TOKEN)
python scripts/build.py publish --version v0.1.0 --strict
```

Local builds and CI run **the same command**: the platform defaults to host-native locally while CI pins it in its
`build`/`package` steps, and both pass the same exact `--version` — so a local artifact is byte-shaped exactly like the
released one (Engine §4.1).

Direct wrapper smokes — export the `KYLINLOGGER_DIR` that `build` printed first
(there is no in-tree fallback; `<root>` = `build/<os>-<arch>/<config>`). These are
diagnostic references only; routine gates run through `scripts/build.py test`
(which wraps these smokes internally — internals in [`scripts/README.md`](scripts/README.md)):

```bash
KYLINLOGGER_DIR=<root> python wrappers/python/smoke.py
KYLINLOGGER_DIR=<root> CARGO_TARGET_DIR=build/<os>-<arch>/<config>/obj/cargo \
  cargo run --example smoke --manifest-path wrappers/rust/Cargo.toml
```

## Contributing

See [AGENTS.md](AGENTS.md) for agent rules. Follow the workflow in
`docs/engineering/`; every change must keep the conformance suite green.

## License

Apache License 2.0 — see [LICENSE](LICENSE).

KylinLogger is a multi-language SDK library, so `dev` uses the `sdk` form: it
builds the Rust core (debug) and ends at the staged-artifact banner. There is no
app or service to launch, so `DEV_PLAN.launch` is `None` by declaration.
`python3 scripts/build.py dev --dry-run` prints the plan and executes nothing.
