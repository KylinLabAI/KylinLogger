# scripts/

## `build-script` — the single build engine

Per `kylin-sdk-architecture.md` §5/§6, `scripts/build-script` is the **only**
build entry point shared by local and CI. CI workflow YAML must only orchestrate
(call subcommands) — it must never inline `cargo` / per-language commands.

Six verbs (SSoT §6/§9 + the one-way dependency):

| Command | Purpose |
|---|---|
| `scripts/build-script kylinmask-pull [--version v] [--force]` | provision the KylinMask binary dependency into the gitignored `vendor/kylinmask/` cache |
| `scripts/build-script build [--release]` | build the Rust core (`core/`) |
| `scripts/build-script test [--require core,py,rust,ts,dart,java,cpp]` | core tests + wrapper smokes (missing toolchain ⇒ loud `!! SKIPPED`) |
| `scripts/build-script clean [--all]` | remove build output (`--all` also removes `dist/`, `vendor/`) |
| `scripts/build-script package [--version v]` | build + stage `dist/packages/kylinlogger-v<ver>-<os>-<arch>.<ext>` |
| `scripts/build-script publish --version v0.1.0` | publish the artifact to KylinArtifacts |

Notes:

- **Arch is canonical `x64`** (never `amd64`/`x86_64`); the platform slug is
  `<os>-<arch>` (e.g. `windows-x64`, `darwin-arm64`).
- **Mac OS slug is `darwin`**, not `mac`/`macos`.
- `package` stages the SSoT §5 layout: `lib/<os>/<arch>/` + `include/` +
  `kylinlogger.json`.
- Missing toolchains are **skipped loudly**, never a silent pass (SSoT §6);
  `--require` makes a chosen subset fatal for CI.

Run `scripts/build-script --list` for the current matrix.
