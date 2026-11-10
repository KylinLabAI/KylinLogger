# OHOS sample apps — shared case and report contract

The three OHOS consumer apps (`sampleOhosArktsTest`, `sampleOhosCppTest`,
`sampleOhosRustTest`, named in `sdk-wrapper-e2e-plan.md` §3.2) are **thin
consumers of published assets only**:

- `kylinlogger-<version>-ohos-arm64.tar.gz` → `lib/ohos/arm64/libkylinlogger.so`,
- the published `arkts-ohos-arm64` `.har`, `cplusplus-any` and `rust-any` thin
  wrappers.

None copies `core/`, repo wrapper sources, internal `include/` headers or a
`build/` tree. Each app's build copies the **single shared case spec**
`test/e2e/cases/catalog.json` into its bundle as `cases.json`; no app owns a
private copy of case logic or goldens.

## Result contract

Each app writes `results.json` containing rows in the same shape the in-repo
harness consumes (`{case, lang, platform, status, detail, evidence}`), plus a
separate `environment.json`. `collect.py` delegates row validation and digest
computation to the SHARED harness (`lib/runner.py::_valid_result` /
`_digest_of`), emits the flat row list that `_write_report` writes and
`compare_reports` consumes, and fails closed on an empty, invalid, missing-app
or non-PASS run. Exit codes: `0` every row PASS, `1` any non-PASS row,
`2` a setup/invalid-input failure.

## Runner status

`e2e-ohos-arm64` is the strict **asset + contract** gate: it builds the
published `ohos-arm64` asset through `build.py`, verifies the three app
definitions and the shared case/report contract, and proves `collect.py`
rejects an empty run. The plan §5.1 requires a self-hosted runner with DevEco
Studio / OHOS SDK API 12 / Hvigor / ohpm and an attached OHOS device; that
provisioning, running the three ArkUI/NAPI apps, triggering CI and publishing
are `Scope → OUT` for this task. Every `sample.json` therefore marks
`"device_runner": "pending-provisioning"` — no device run is claimed here.
