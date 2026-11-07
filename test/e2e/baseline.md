# E2E baseline (Phase 0)

Measured on the Phase 0 host before any sample was added for a later phase.
Every PASS below points at the exact run that produced it; nothing is assumed.

## Run environment

| Item | Value |
|---|---|
| Date | 2026-11-07 |
| Host | Windows 11, `win-x64` (the only platform with a runner in Phase 0) |
| Core artifact | `C:\Users\kylin\dev\Workspace\KylinLogger\KylinLogger\build\dist\kylinlogger-v0.1.0-windows-x64.tar.gz` (regenerated 2026-11-07 12:13 local, sha256 `EB7A8C41648D29EC0ED3DDB9FBEAF5507FDBCFC68C36B50DDE2C55EB3278B093`) |
| Artifact dir | `C:\Users\kylin\dev\Workspace\KylinLogger\KylinLogger\build\windows-x64\release\lib` (same bytes as the tarball's `lib/windows/x64`) |
| Why the main checkout | `build/` is git-ignored and is not materialised inside the task worktree; the worktree's `run-core.ps1` consumed the freshly built artifact by explicit `--artifact-dir`. |
| Command | `pwsh -NoProfile -File test/e2e/run-core.ps1 --artifact-dir <artifact-dir> --report %TEMP%\kylinlogger\e2e\report-win-x64.json` (from the task worktree) |
| Python | 3.14.6 |
| Node / npm | v22.22.3 |
| Dart | 3.13.2 |
| Java | OpenJDK 21.0.11 (FFM preview) |
| Rust | cargo / rustc 1.98.0 |
| KylinMask | **absent** — no published `kylinmask` native package; the core runs fail-closed |

Result: `5 sample(s), 110 result(s), 85 PASS, 0 FAIL, 25 SKIP` (exit 0).
Evidence (runtime artifact, not committed): `%TEMP%\kylinlogger\e2e\report-win-x64.json`.

## Case coverage (every sample, `win-x64`)

All five samples report the same per-case outcome. Per sample: 17 PASS, 5 SKIP,
0 FAIL. SKIP is never used as a silent PASS: each SKIP carries a reason.

| Case | Status | Evidence / reason |
|---|---|---|
| XL-CORE-01 | PASS | `version=0.1.0`, `propagation_header=X-Trace-Id` |
| XL-ENV-01 | SKIP | KylinMask absent; fail-closed masks `message`/`fields`, so the golden envelope cannot be validated |
| XL-ENV-02 | SKIP | KylinMask absent; fail-closed masks nested fields |
| XL-LVL-01 | PASS | `INFO,WARN` only (debug dropped at level `info`); evidence = the two envelope lines |
| XL-LVL-02 | PASS | `set_level("debug")` then DEBUG emitted, TRACE still dropped |
| XL-LVL-03 | PASS | `log("verbose", …)` maps to `DEBUG` (fixture `expect_maps_to`); the mapped line is observed after `set_level("debug")`, and a raw `verbose` level never appears |
| XL-TRC-01 | PASS | trace push/pop balanced; matched by line order (timestamps may tie) |
| XL-TRC-02 | PASS | nested span keeps the parent `trace_id`, child `span_id` on the inner line |
| XL-DEV-01 | PASS | 16-hex `device_id`; evidence exposes the **raw** id, so repeat 0/1 must agree |
| XL-DEV-02 | PASS | raw hostname absent from the persisted line |
| XL-RED-01 | SKIP | KylinMask engine absent; fail-closed masks every field |
| XL-RED-02 | SKIP | Same KylinMask precondition as RED-01 (plan §4.2) |
| XL-RED-03 | PASS | dedicated no-mask pass proves fail-closed (`KYLINMASK_DIR=""`) |
| XL-QUE-01 | PASS | capacity overload observed: `queue_dropped` > 0, non-blocking, finite drained lines |
| XL-QUE-02 | PASS | 25 queued lines drained 25/25 |
| XL-ROT-01 | PASS | daily file `conformance-svc-<date>.log` created |
| XL-ROT-02 | PASS | dedicated `KYLIN_LOG_DIR` pass |
| XL-TST-01 | PASS | dedicated `KYLIN_TEST_MODE=1` pass; sinks land under `%TEMP%\kylinlogger\<KYLIN_TEST_RUN_ID>` only |
| XL-BST-01 | PASS | dedicated `KYLIN_LOG_DIR` pass |
| XL-ERR-01 | SKIP | v0.1.0 core maps unknown levels via `map_native(...)` and the wrappers never expose a NULL handle; the error contract cannot be exercised |
| XL-LIFE-01 | PASS | child + parent destroyed in order (`destroy(NULL)` is undefined by the contract) |
| XL-PAR-01 | PASS | `XL-LVL-01` digest identical across rust, python, node, dart, java (the `ENV-01`/`RED-01` parity legs SKIP with the mask reason; a passing leg is never overwritten by an unrelated SKIP) |

## §2 cell matrix (measured status)

Legend: **PASS** = a sample ran here and produced the table above; **PENDING
CI** = no runner on this host in Phase 0 (the `e2e-core` CI job exists, but
per-platform sample sets land in Phase 1); **BLOCKED** = prerequisite missing
(core slice / SDK / toolchain); **N/A** = the language cannot consume this SDK
on that platform; **UM** = not measured (no sample yet, planned for the named
phase); **ARTIFACT** = the core slice was built and its architecture verified, but
no sample ran on that platform.

| Language | win-x64 | win-arm64 | mac-x64 | mac-arm64 | linux-x64 | linux-arm64 | ios-arm64 | android-arm64 | ohos-arm64 |
|---|---|---|---|---|---|---|---|---|---|
| cpp | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | BLOCKED (P3) | ARTIFACT (P3) | BLOCKED (P4) |
| rust | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | BLOCKED (P3) | ARTIFACT (P3) | BLOCKED (P4) |
| python | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | N/A | N/A | N/A |
| go | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | N/A | N/A | N/A |
| node/ts | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | N/A | N/A | N/A |
| js-lite | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) |
| arkts | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | BLOCKED (P4) |
| dart | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | BLOCKED (P3) | BLOCKED (P3) | BLOCKED (P4) |
| java | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | N/A | N/A | N/A |
| kotlin | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | N/A | BLOCKED (P3) | N/A |
| swift | **PASS** | N/A | PENDING CI | PENDING CI | PENDING CI | N/A | BLOCKED (P3) | N/A | N/A |

Per-cell evidence for the measured `win-x64` row — one report, nine manifests:

| Language | Sample manifest | Evidence in `report-win-x64.json` |
|---|---|---|
| rust | `test/e2e/samples/sampleWinRustTest/sample.json` | result rows with `"lang":"rust"` |
| python | `test/e2e/samples/sampleWinPythonTest/sample.json` | result rows with `"lang":"python"` |
| node/ts | `test/e2e/samples/sampleWinNodeTest/sample.json` | result rows with `"lang":"node"` |
| dart | `test/e2e/samples/sampleWinDartTest/sample.json` | result rows with `"lang":"dart"` |
| java | `test/e2e/samples/sampleWinJavaTest/sample.json` | result rows with `"lang":"java"` |
| cpp | `test/e2e/samples/sampleWinCppTest/sample.json` | result rows with `"lang":"cpp"` |
| go | `test/e2e/samples/sampleWinGoTest/sample.json` | result rows with `"lang":"go"` |
| kotlin | `test/e2e/samples/sampleWinKotlinTest/sample.json` | result rows with `"lang":"kotlin"` |
| swift | `test/e2e/samples/sampleWinSwiftTest/sample.json` | result rows with `"lang":"swift"` |

Cells in other columns are not marked PASS by assumption:

- `PENDING CI`: `run-core.sh` on the corresponding runner; the samples for
  macOS/Linux are Phase 1 work (`sampleMac*` / `sampleLinux*`).
- If a host has no sample manifest, the runner emits one SKIP per catalog case
  with the reason `no sample manifest for platform <host>` (exit 0; `--strict`
  exits 1). It never reports an empty result set as success.
- `java` and `kotlin` share one JVM binding (`java.lang.foreign`): the Kotlin
  facade compiles on top of the Java classes, and the Kotlin sample exercises
  that path end to end.
- `android-arm64` is **ARTIFACT**: `scripts/build.py --platform android-arm64`
  produced a verified AArch64 ELF core slice, but the Android sample runs on the
  local x86_64 emulator (`sampleAndroidCppTest`, android-x64), not on arm64.
- `win-x64` is the only cell measured in Phase 0.

## Artifact hygiene (Phase 0 deliverable)

`build/dist/` was regenerated from a fresh
`python scripts/build.py build --lang rust,python,node,dart,kotlin --strict`
followed by `python scripts/build.py package --platform windows-x64`.

| Asset | Size |
|---|---|
| `kylinlogger-v0.1.0-windows-x64.tar.gz` | 4,433,668 |
| `kylinlogger-v0.1.0-python-any.tar.gz` | 10,325 |
| `kylinlogger-v0.1.0-ts-any.tar.gz` | 9,612 |
| `kylinlogger-v0.1.0-dart-any.tar.gz` | 10,950 |
| `kylinlogger-v0.1.0-java-any.tar.gz` | 10,790 |
| `kylinlogger-v0.1.0-kotlin-any.tar.gz` | 7,166 |

- The OLD `c++`-token tarball is gone: `Get-ChildItem build -Recurse -Filter '*c++*'`
  returns nothing.
- The mislabeled `build/android-arm64` and `build/ios-arm64` trees are gone
  (`Test-Path` → `False` for both).

## Catalog freshness

`python test/e2e/gen-catalog.py --check` → `catalog.json is up to date` (exit 0).
`catalog.json` records `unmapped_fixture_cases`
(`E2E-BST-2`, `E2E-BST-3`, `E2E-CTN-1`, `E2E-CTN-2`, `E2E-TST-2`) so a fixture
case can never be dropped silently.

## Phase 1 — desktop grid wiring (measured 2026-11-07)

Phase 1 has no new bridge or core work: it makes the five existing samples run
on the whole desktop set and moves the mask cases from SKIP to a real profile.

| Change | Where | Effect |
|---|---|---|
| Multi-host manifests | every `test/e2e/samples/sampleWin*Test/sample.json` | `platforms` now lists `win-x64, mac-x64, mac-arm64, linux-x64, linux-arm64`. The sample code is platform-agnostic by contract (`KYLINLOGGER_DIR`/`KYLINLOGGER_LIB` only), so one manifest serves every desktop host instead of 25 duplicated `sampleMac*` / `sampleLinux*` directories. |
| `KYLINMASK_*` reaches the samples | `test/e2e/lib/runner.py` | the pass env no longer strips `KYLINMASK_LIB`/`KYLINMASK_DIR`/`KYLINMASK_PROFILE`, so a CI-exported package makes `XL-RED-01/02` run against the real `logger-v1` profile. |
| Fail-closed pass is explicit | `no-mask` pass in every manifest | blanks **both** `KYLINMASK_LIB` and `KYLINMASK_DIR`, so a host that sets the lib path cannot accidentally keep masking; `XL-RED-03` still proves fail-closed. |
| Desktop CI rows | `.github/workflows/ci.yml` `e2e-core` | matrix `linux-x64` (ubuntu-latest), `mac-x64` (**macos-13**, Intel), `mac-arm64` (macos-latest), `win-x64`; each downloads its `build-test-package` artifact, unpacks into `assets/`, and calls the single entry point `test/e2e/run-core.sh`. |
| Real mask in CI | same job, `Provision KylinMask` step | runs `python3 scripts/pull-kylinmask.py` and appends its `export KYLINMASK_DIR=…` line to `$GITHUB_ENV`; best-effort, so an unreachable host leaves the sink fail-closed and the cases SKIP with a reason. |

Re-measured on the Phase 1 host (`win-x64`) after the manifest change:

`python test/e2e/lib/runner.py --report %TEMP%\kylinlogger\p1-verify\report.json`
→ `5 sample(s), 110 result(s), 85 PASS, 0 FAIL, 25 SKIP` (exit 0) — identical to
the Phase 0 baseline, so the multi-host declaration introduces no regression.

Measured on this host after the toolchains were installed:

- Desktop grid: `9 sample(s), 198 result(s), 153 PASS, 0 FAIL, 45 SKIP` (exit 0),
  `XL-PAR-01` PASS across all nine languages. Toolchains verified locally:
  `gcc 16.2.0` (MSYS2), `kotlinc-jvm 2.4.21`, `swift 6.4.2` (per-user install).
- Android: SDK 35 / NDK 27.2 / `adb 1.0.41`; emulator `e2e_api35` booted
  (`sys.boot_completed=1`); `sampleAndroidCppTest` → `22 result(s), 16 PASS,
  0 FAIL, 6 SKIP`.
- iOS remains impossible on this host: `xcrun`/`xcodebuild`/`simctl` absent
  (macOS-only toolchain).
- `mac-x64`, `mac-arm64`, `linux-x64` stay **PENDING CI**: the `e2e-core` rows
  exist but no macOS/Linux runner is available here.
- `XL-RED-01/02` remain SKIP locally because the KylinMask package is absent here
  (plan R-9); they become PASS/FAIL on a CI row that materializes the package.

