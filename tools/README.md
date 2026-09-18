# tools/ — Local build (LEGACY)

> **DEPRECATED** — the single build engine is now `scripts/build-script`
> (`build`/`test`/`clean`/`package`/`publish`). `tools/build.py` is the pre-SSoT
> engine for the **legacy** `adapters/` and is retained only during the migration
> (see the migration plan §11.2). Do not add new behavior here.

This directory holds the pre-SSoT local build engine `build.py` for the legacy
`adapters/`. It is retained only while those adapters are being retired; it is
**no longer** the CI parity source — the workflows now call `scripts/build-script`.

> The former "CI-parity contract" section was removed: CI no longer invokes this
> script (the CI workflows call `scripts/build-script`). See `scripts/README.md`
> for the single engine and the migration plan §11.2 for the retirement steps.

## Component matrix

| Component | Location | Produces | KylinArtifacts platform |
|-----------|----------|----------|--------------------------|
| TS/Node adapter | `adapters/ts/` | `dist/packages/kylinlogger-<ver>.tgz` | `any` |
| Python adapter  | `adapters/python/` | `dist/packages/kylinlogger-<ver>-py3-none-any.whl` (+ `.tar.gz`) | `py3-none` |

Both packages are platform-independent (`any`), so there is no OS/arch
matrix — unlike binary SDKs. This legacy engine is **local-only** now; CI uses
`scripts/build-script`.

## Usage

```bash
# Show the component matrix
python tools/build.py --list

# Version gate — the tag must match both adapter manifests
python tools/build.py check-version --tag v0.1.0
python tools/build.py check-version --tag v0.1.0-rc1

# Static checks (TS: tsc --noEmit; Python: compileall)
python tools/build.py lint

# Provision the KylinMask one-way dependency as published BINARY packages
# from KylinArtifacts -> gitignored vendor/kylinmask/ cache (sha256-verified;
# never a source checkout). Re-run as needed; --force re-downloads,
# --version <v> pins a release (default: latest published).
python tools/build.py kylinmask-pull

# Unit + conformance on the host (provision KylinMask with the command above first)
python tools/build.py test
python tools/build.py test --require ts,python   # local gate: named suites must PASS

# Build both packages into dist/packages/ (+ .sha256 checksums)
python tools/build.py package

# Install the BUILT packages into clean envs and run a conformance smoke
# against the real distributables (validates the artifact QA installs)
python tools/build.py e2e

# Publish packages to KylinArtifacts (product kylinlogger)
python tools/build.py publish --version v0.1.0 --notes "KylinLogger v0.1.0"
```

## Artifacts

Packages land in `dist/packages/` (gitignored):

```
dist/packages/
  kylinlogger-0.1.0.tgz                  # npm tarball (TS adapter)
  kylinlogger-0.1.0-py3-none-any.whl     # Python wheel
  kylinlogger-0.1.0.tar.gz               # Python sdist
  <artifact>.sha256                      # checksum per artifact
```

`package` writes a `.sha256` file per artifact. `e2e` installs the tarball
via `npm install` and the wheel via `pip install` into clean temp
directories, then asserts envelope shape (9 fields) and that no raw secret
leaks into the output.

## KylinMask binary dependency

KylinLogger has a strict one-way dependency `KylinLogger → KylinMask`,
consumed **binary-only from KylinArtifacts** — no source checkout, no source
build. `kylinmask-pull` downloads the published, sha256-verified packages for
the host platform into the gitignored `vendor/kylinmask/` cache (the
node_modules analogy; see `.gitignore`).

Per-adapter bindings to the pulled package:

| Suite(s) | Consumes from `vendor/kylinmask/` |
|----------|-----------------------------------|
| ts, jslite | `wrappers/js-lite/lib/engine.js` (published js-any) |
| python | `wrappers/python/` published ctypes binding + native `lib/` |
| rust, swift, cpp, kotlin, go | native `include/kylinmask.h` + `lib/` over the stable C ABI (dlopen / cgo / JNA facade) |
| dart | `dart/` package (dart-any) + native `lib/` via dart:ffi |
| java | `java/` (java-any; not yet published) + native `lib/` |

Environment contract (exported by `build.py`; overridable by developers):

- `KYLINMASK_DIR` — package root (defaults to `vendor/kylinmask/`).
- `KYLINMASK_LIB` — explicit native library path (otherwise `<dir>/lib/`).
- `KYLINMASK_PROFILE` — alternate `logger-v1.json` (otherwise
  `<dir>/configs/profiles/logger-v1.json`).

Loud-skip policy: a suite whose package asset, profile, or toolchain is
missing issues a `!! <suite> SKIPPED (...)` line and is reported `SKIPPED` in
the matrix — it never silently passes and never falls back to KylinMask
source. `--require a,b` promotes named suites to must-`PASS`.

Known external prerequisites in KylinMask v0.1.0-rc1 (track upstream; the
required gate stays red until rc2 republishes):

- the rc1 native packages omit `configs/profiles/logger-v1.json` — every
  redaction suite SKIPS until rc2;
- no `java-any` asset is published yet (java suite also has a Windows-only
  runner today);
- the rc1 Go binding does not compile (`**C.char` / indexing errors) — the
  go suite SKIPS as an upstream defect;
- the rc1 darwin `libkylinmask.a` is a GNU/SysV archive Apple ld64 cannot
  read — the C++ runner links the packaged `.dylib` instead.

## Environment requirements

- Python 3.8+ (stdlib only; `test` creates a gitignored `.venv/` with pytest,
  `package` auto-installs the `build` module when missing).
- Node.js 20+ with npm on `$PATH` (the TS adapter).
- The KylinMask binary package provisioned via `kylinmask-pull` (see above);
  when it is unavailable the affected suites SKIP with a loud warning.
