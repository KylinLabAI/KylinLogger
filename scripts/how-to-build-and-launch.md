# How to Build and Launch KylinLogger

This guide explains how to build, test and consume the KylinLogger SDK locally.

KylinLogger is a **library / SDK**, not an application: one Rust core (`core/`) exported through the stable C ABI in `include/kylinlogger.h`, plus thin per-language wrappers. There is **no runnable app and no server/daemon**, and the repo deliberately has **no `dev` subcommand** — the "launch" step is a wrapper smoke test that loads the built core.

All commands are run from the repository root. The single entry point is `python3 scripts/build.py` (use `python scripts/build.py` where `python3` is not on PATH).

---

## Prerequisites

| Component | Requirement |
|-----------|-------------|
| Build entry point | Python 3 |
| Core / Rust binding | Rust stable (`cargo`, `rustc`) |
| Optional wrappers | Node.js 20+ (`npm`), Dart, Go 1.22+ + a C compiler, C++17 compiler + `cmake`, Swift toolchain, JDK 21+ (`javac`/`java`, run with `--enable-preview`); `kotlinc` is optional and only compile-checks the Kotlin facade |

Missing toolchains are reported as `skip [lang]` locally; under `--strict` any skip is fatal.

---

## 1. Provision the KylinMask dependency (one-way binary dependency)

Redaction is delegated to the published KylinMask cdylib. Populate the gitignored vendor cache first:

```bash
python scripts/build.py deps --kylinartifacts-dir <KylinArtifacts checkout>   # dev + CI
python scripts/build.py deps --strict --kylinartifacts-dir <checkout>         # offline CI: this host's lock row must exist
```

`deps` is ALWAYS `kyart install --frozen`: the committed `kylinartifacts.lock` is the source of truth (a locked version is restored, never auto-latest) and each entry is verified against `platforms[<os-arch>].sha256`; a platform the lock does not cover yet is appended and verified by that OS. The package is installed into the gitignored `vendor/kylinmask/`; there is no separate `pull-<sdk>.py` helper. The core loader reads `KYLINMASK_DIR` (package root, default `vendor/kylinmask/`), `KYLINMASK_LIB` (explicit native lib path) and `KYLINMASK_PROFILE` (alternate `logger-v1.json`).

If the package is absent the build still succeeds, but redaction stays **FAIL-CLOSED** (all denylisted values become `***`) — the build log prints a loud warning, which is why CI runs `deps` before its first `test`/`build`.

---

## 2. Build the core (most common)

```bash
python scripts/build.py build --lang rust --version v0.1.0 --strict
```

This runs `cargo build` for the `cdylib` + `staticlib` + header package and prints the two consumption variables at the end:

```
KYLINLOGGER_LIB=build/<platform>/release/lib/libkylinlogger.<ext>
KYLINLOGGER_DIR=build/<platform>/release
```

The native extension varies per platform — see **Platform notes**.

Artifacts land under the single root `build/<platform>/<config>/` (`{bin,lib,pkg,stage,obj,...}`), and a `kylinlogger-<version>-<platform>.tar.gz` is staged into `build/dist/`. `--config` (default `release`) is a global option and must precede the subcommand.

Optional language bindings are built with `--lang` (comma-separated), e.g. `--lang rust,node,kotlin`; the full declared set is `rust,python,node,cpp,dart,kotlin,go,swift` and `rust` is built first (`BUILD_ORDER`). `kotlin` also produces the `java` asset (`java.lang.foreign` binding).

---

## 3. Test / exercise the SDK

Routine gate (core tests + every available binding smoke against the **real** core binary):

```bash
python scripts/build.py test --version v0.1.0
python scripts/build.py test --lang rust,python,node,dart,kotlin --strict
```

What each `test` proves:

| `--lang` | Verification |
|----------|--------------|
| `rust` | `cargo test` on the core + the Rust binding's runtime `--example smoke` |
| `python`, `node`, `dart` | a runtime smoke against the real core library |
| `kotlin` | the Java binding's smoke; Kotlin facade compile-checked when `kotlinc` exists (absence is a `notice`, not a pass) |
| `cpp`, `go` | a compiled smoke (`cmake` + compiler / `go` + cgo) |
| `swift` | a compile check (`swift build`) — no Swift smoke runner yet |

The conformance contract is `test/fixtures/conformance.json` (`logger-v1` profile, 9-field envelope, denylist, rotation and queue limits); the build script injects it as `KYLIN_CONF_*` for every smoke.

Direct wrapper smokes (diagnostic only — `test` wraps these). Export the `KYLINLOGGER_DIR` printed by `build` first; there is no in-tree fallback:

```bash
KYLINLOGGER_DIR=build/<platform>/release python wrappers/python/smoke.py

KYLINLOGGER_DIR=build/<platform>/release \
  CARGO_TARGET_DIR=build/<platform>/release/obj/cargo \
  cargo run --example smoke --manifest-path wrappers/rust/Cargo.toml
```

The variable-assignment syntax above is POSIX-style; the PowerShell equivalent is in **Platform notes**.

Consuming the SDK from application code (bootstrap only; existing log calls stay unchanged):

```python
from kylinlogger import init
logger = init(service="my-service", level="info")
logger.info("component", "user updated", {"user_id": 42})
```

```rust
use kylinlogger::{init, InitOptions};
let logger = init(InitOptions { service: "my-service".into(), ..Default::default() })?;
logger.info("component", "user updated", None)?;
```

---

## 4. Package and publish

```bash
python scripts/build.py package --version v0.1.0 --strict
python scripts/build.py publish --version v0.1.0 --strict     # network step
python scripts/build.py clean:artifact                        # graded cleanup
```

`package` collects the named deliverables into `build/dist/`: the native core `kylinlogger-<version>-<platform>.tar.gz` and per-binding `kylinlogger-<version>-<language>-any.tar.gz` (`python`, `ts`, `cplusplus`, `dart`, `kotlin`, `java`, `go`, `swift`). `publish` reads only that directory and needs the KylinArtifacts CLI plus a release token (see `scripts/README.md`).

---

## Platform notes

- **Native library name**: `libkylinlogger.dylib` (macOS), `libkylinlogger.so` (Linux), `kylinlogger.dll` (Windows); use the file name printed in `KYLINLOGGER_LIB`.
- **Environment assignment**: POSIX shells use `VAR=value command`; Windows PowerShell sets `$env:KYLINLOGGER_DIR = "<build root>"` and `$env:CARGO_TARGET_DIR = "<build root>/obj/cargo"` first, then runs the command.
- **Default log roots**: Windows `%LOCALAPPDATA%\kylinlogger\logs\<service>`; macOS `<home>/Library/Logs/kylinlogger/<service>`; Linux `<home>/.kylinlogger/logs/<service>`. File names are `<service>-YYYY-MM-DD.log` (daily rotation, 10 MiB size cap, keep 20 — per the conformance fixture).
- **Toolchain gates** are checked on `PATH`; a wrapper whose toolchain is missing is skipped locally and is fatal under `--strict`.

---

## Key notes

- **Runtime environment variables** (all optional): `KYLIN_LOG_LEVEL` (`trace`/`debug`/`info`/`warn`/`error`/`fatal`; default `info`), `KYLIN_LOG_DEST` (`file`, `console`, or both; `oslog`/`logcat` currently echo to stdout), `KYLIN_LOG_DIR` (log root override; a per-service subdir is appended), `KYLIN_TEST_MODE` (redirect all writes to a temporary root), `KYLIN_CONFIG_DIR` (device-id persistence).
- **No network service**: no ports, no listener, no config-file endpoint. The only network step in the whole repo is `publish`.
- **`examples/` contains no runnable demo** (only a placeholder file); the executable "launch" path is the wrapper smoke tests above. The Rust binding's runnable example is `wrappers/rust/examples/smoke.rs`.
- **Version drift in prose**: the committed `kylinartifacts.json` + `kylinartifacts.lock` are the single authority for the KylinMask version (`v0.1.0-rc4`); prose in older notes may lag, and `deps` always restores the locked version.
- **Redaction profile not yet published**: the core expects `logger-v1.json` from the KylinMask package, so until that profile ships redaction stays fail-closed by design.
