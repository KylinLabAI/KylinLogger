# E2E baseline (Phase 0)

Measured on the Phase 0 host before any sample was added for a later phase.
Every PASS below points at the exact run that produced it; nothing is assumed.

> Historical snapshot: the module-location variables quoted in this record reflect
> Phase 0. TODO-008 replaced them with app-owned bundle resolution; the current
> contract is [`configs/module-contract.json`](../../configs/module-contract.json).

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
| XL-TRC-03 | PASS | two threads/isolates hold distinct trace ids at the same time; every line keeps its own thread's trace and post-pop lines carry none (R-2) |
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
no sample ran on that platform; **SKIP** = a sample manifest covers the host but
its toolchain is absent there, so every case SKIPs with the missing tool named
(the historical runs below show the runner-synthesized `XL-PAR-01` as PASS; since TODO-007 an unmeasured column SKIPs instead — see the aggregation row in the defect table).

| Language | win-x64 | win-arm64 | mac-x64 | mac-arm64 | linux-x64 | linux-arm64 | ios-arm64 | android-x64 | android-arm64 | ohos-arm64 |
|---|---|---|---|---|---|---|---|---|---|---|
| cpp | **PASS** | N/A | PENDING CI | PENDING CI | **PASS** | N/A | ARTIFACT (P3) | **PASS** | ARTIFACT (P3) | ARTIFACT (P4) |
| rust | **PASS** | N/A | PENDING CI | PENDING CI | **PASS** | N/A | ARTIFACT (P3) | **PASS** | ARTIFACT (P3) | ARTIFACT (P4) |
| python | **PASS** | N/A | PENDING CI | PENDING CI | **PASS** | N/A | N/A | N/A | N/A | N/A |
| go | **PASS** | N/A | PENDING CI | PENDING CI | **PASS** | N/A | N/A | N/A | N/A | N/A |
| node/ts | **PASS** | N/A | PENDING CI | PENDING CI | **PASS** | N/A | N/A | N/A | N/A | N/A |
| js-lite | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) | BLOCKED (P2) |
| arkts | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | ARTIFACT (P4) |
| dart | **PASS** | N/A | PENDING CI | PENDING CI | **PASS** | N/A | ARTIFACT (P3) | **PASS** | ARTIFACT (P3) | ARTIFACT (P4) |
| java | **PASS** | N/A | PENDING CI | PENDING CI | **PASS** | N/A | N/A | N/A | N/A | N/A |
| kotlin | **PASS** | N/A | PENDING CI | PENDING CI | **PASS** | N/A | N/A | **PASS** | ARTIFACT (P3) | N/A |
| swift | **PASS** | N/A | PENDING CI | PENDING CI | **SKIP** | N/A | ARTIFACT (P3) | N/A | N/A | N/A |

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

- `PENDING CI`: `run-core.sh` on the corresponding runner; macOS samples are
  still Phase 1 work. `linux-x64` was measured locally in WSL2 (see the last
  section); only `swift` is still SKIP there because the WSL image has no
  `swiftc`.
- If a host has no sample manifest, the runner emits one SKIP per catalog case
  with the reason `no sample manifest for platform <host>` (exit 0; `--strict`
  exits 1). It never reports an empty result set as success.
- `java` and `kotlin` share one JVM binding (`java.lang.foreign`): the Kotlin
  facade compiles on top of the Java classes, and the Kotlin sample exercises
  that path end to end.
- `android-arm64` is **ARTIFACT**: `scripts/build.py --platform android-arm64`
  produced a verified AArch64 ELF core slice, but no arm64 device exists here;
  every Android sample runs on the local x86_64 emulator (`android-x64`, see the
  measured section below).
- `ios-arm64` and `ohos-arm64` are **ARTIFACT**: the core slices were built and
  their architectures verified (Mach-O arm64 / arm64-sim / x86_64 archives, and an
  OHOS AArch64 `.so` plus the assembled `.har`), but no sample ran — there is no
  Apple toolchain here and `hdc list targets` is `[Empty]`. The iOS slices are
  built outside `build.py`, whose Windows host row excludes iOS (Engine §3).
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
| `KYLINMASK_*` reaches the samples | `test/e2e/lib/runner.py` | the pass env no longer strips `KYLINMASK_LIB`/`KYLINMASK_DIR`/`KYLINMASK_PROFILE`, so a CI-exported package reaches `XL-RED-01/02`. **Both are still SKIP today**: the package ships no `logger-v1` profile, so a masked run needs the `KYLINMASK_PROFILE` dev override (see "What a hosted pipeline cannot cover"). |
| Fail-closed pass is explicit | `no-mask` pass in every manifest | blanks **both** `KYLINMASK_LIB` and `KYLINMASK_DIR`, so a host that sets the lib path cannot accidentally keep masking; `XL-RED-03` still proves fail-closed. |
| Desktop CI rows | `.github/workflows/ci.yml` `e2e-core` | matrix `linux-x64` (ubuntu-latest), `mac-x64` (**macos-15-intel**, Intel), `mac-arm64` (macos-latest), `win-x64`; each downloads its `build-test-package` artifact, unpacks into `assets/`, and calls the single entry point `test/e2e/run-core.sh`. |
| Real mask in CI | same job, `Provision KylinMask` step | clones the private tooling with `GH_CI_PUBLIC_TOKEN`, runs the frozen consumer entry point `python3 scripts/build.py deps --kylinartifacts-dir <tooling>` (`kyart install --frozen` against the committed lock), and exports an absolute `KYLINMASK_DIR=$GITHUB_WORKSPACE/vendor/kylinmask` so the harness sees the package regardless of its cwd. A missing tooling checkout is now a hard failure (the closure cannot be restored from an absent store). |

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
- iOS: no sample can run here (`xcrun`/`xcodebuild`/`xcode-select`/`simctl` absent),
  but all three core static slices now build and are arch-verified on this host —
  see "Post-reboot re-verification (2026-11-08)" below.
- `linux-x64` is measured locally under WSL2 (PR !17, re-measured at 23 cases
  below); `mac-x64` and `mac-arm64` stay **PENDING CI** — the `e2e-core` rows
  exist but no macOS runner is available here.
- `XL-RED-01/02` and `XL-ENV-01/02` SKIPped while the KylinMask package was
  absent here (plan R-9). The package was materialized on 2026-11-08 and all four
  cases now PASS on `win-x64` and `linux-x64` — see "R-9 — mask cases (measured
  2026-11-08)" below.

## Post-reboot re-verification (2026-11-08)

The host was rebooted after the Phase 1 run. Two regressions appeared and were
repaired; the desktop grid and the Android sample were then re-run to prove no
drift.

| Item | Measured |
|---|---|
| Go sample regression | `runtime/cgo: gcc: exit status 1`. `C:\msys64\mingw64\x86_64-w64-mingw32\bin\as.exe` aborted (`0xC0000139` / DLL-not-found) because machine-PATH directories (Intel WiFi `zlib1.dll`, `android-sdk\platform-tools\libwinpthread-1.dll`) shadowed MSYS2's DLLs before MSYS2's PATH entry. Repaired by copying MSYS2's `libwinpthread-1.dll`, `libintl-8.dll`, `libiconv-2.dll`, `zlib1.dll`, `libgcc_s_seh-1.dll` into `x86_64-w64-mingw32\bin` (application-directory search wins over PATH); verified with `gcc -c` and `as --version` → `GNU assembler (GNU Binutils) 2.47`. |
| Rust sample regression | `build cargo: rc=101`, `failed to read ...\itoa-1.0.18\Cargo.toml` — a half-unpacked crate in `%TEMP%\kylinlogger\caches\cargo\registry` left by concurrent cargo runs. Repaired by deleting that registry cache and rebuilding (1m01s). |
| Desktop grid (re-run) | `9 sample(s), 198 result(s), 153 PASS, 0 FAIL, 45 SKIP` (exit 0); `XL-PAR-01` PASS across all nine languages — identical to Phase 1. |
| Android (re-run) | emulator `e2e_api35` booted headless, then `KYLIN_E2E_PLATFORM=android-x64 sampleAndroidCppTest` → `22 result(s), 16 PASS, 0 FAIL, 6 SKIP`. The later four-sample grid re-measures the same manifest at 17 PASS / 5 SKIP: `XL-DEV-02` PASSes once the device exposes a host name. |

### P2 — js-lite / WASM (blocker measured, not assumed)

Both WebAssembly targets fail in the core's own source, before any wrapper exists:

- `cargo build --manifest-path core/Cargo.toml --target wasm32-unknown-unknown --release`
  and the same command with `--target wasm32-wasip1` (`rustup target add
  wasm32-wasip1`) both report `error[E0432]` at `core/src/redaction_sink.rs:15`:
  libloading 0.8.9 exports `Library`/`Symbol` only under
  `#[cfg(any(unix, windows, libloading_docs))]` (`src/lib.rs:52`). A WASI shell does
  not bypass the gate.
- Next core sites that must move in the same change: `core/src/async_queue.rs:76`
  (`std::thread::Builder::new()`), `:128` (`thread::sleep`), `destinations.rs:6,105`
  (`std::fs`, `OpenOptions`), `device_id.rs:57` and `path_resolver.rs:109`
  (`fs::create_dir_all`), `redaction_sink.rs:157` (`std::fs::read_to_string`).

Evidence and the required core changes are recorded in `wrappers/jslite/README.md`
(PR !14). The WASM port stays outside this plan's code scope.

### P3 — iOS (core slices now build on Windows)

`cargo rustc --manifest-path core/Cargo.toml --release --crate-type staticlib`
succeeds for all three targets on this host:

| Target | `llvm-objdump -f` | Archive size |
|---|---|---|
| `aarch64-apple-ios` | `file format mach-o arm64` | 18,597,808 |
| `aarch64-apple-ios-sim` | `file format mach-o arm64` | 18,595,632 |
| `x86_64-apple-ios` | `file format mach-o 64-bit x86-64` | 18,553,960 |

`llvm-nm --defined-only` shows the exported `_kylinlogger_*` C ABI symbols. A full
`cargo build` (cdylib + staticlib) still fails only at link time: MSYS2 `cc` rejects
`-target arm64-apple-ios10.0.0`, i.e. there is no Darwin linker or Apple SDK.
Re-checked on this host: `xcrun`, `xcodebuild`, `xcode-select`, `simctl` → all
`NOT FOUND`.

Residual dependency: macOS + Xcode to build/link the Swift sample, to run it in a
simulator, and to assemble/validate the XCFramework. Producing the slices is
host-feasible; shipping them through `build.py` needs an Engine §3 matrix decision
because the Windows host row excludes iOS.

### P4 — OHOS / ArkTS (delivered to the device boundary)

- `python scripts/build.py --config release build --lang rust --platform ohos-arm64 --allow-cross`
  → exit 0, stages `kylinlogger-v0.1.0-ohos-arm64.tar.gz`; the staged core is
  ELF64 / DYN / AArch64 (~911 KB; the exact byte count varies with the embedded
  build path). On Windows the script drives DevEco's
  `native/llvm/bin/clang.exe` with `--target=aarch64-linux-ohos` and
  `--sysroot=<sdk>/native/sysroot` through `CARGO_ENCODED_RUSTFLAGS`, so SDK paths
  with spaces no longer split.
- `wrappers/arkts` (PR !15): NAPI bridge with 12 exports over the 13 C ABI
  functions (`free_string` stays internal because the bridge frees the only owned
  string it returns), ArkTS facade, and the DevEco HAR module. `hvigorw assembleHar`
  → `BUILD SUCCESSFUL`; the HAR (~762.6 KB, gzip timestamps shift the exact
  size) contains
  `package/libs/arm64-v8a/{libkylinlogger.so, libkylinlogger_napi.so,
  libc++_shared.so}`.
- `arkts` is not a `build.py` language: the HAR is assembled by `hvigorw`, matching
  the plan's ohpm packaging.
- Residual: `hdc list targets` → `[Empty]` — no HarmonyOS device/emulator, so the
  ArkTS sample run is device-bound.

## linux-x64 grid (measured 2026-11-08, WSL2)

The `linux-x64` column was measured with the same runner and the same nine
manifests; only the host changed.

| Item | Value |
|---|---|
| Host | WSL2 `Ubuntu 26.04 LTS`, kernel `6.18.33.1-microsoft-standard-WSL2`, `linux-x64` |
| Core artifact | built in WSL from `core/Cargo.toml` (`cargo build --release`), staged as `lib/linux/x64/libkylinlogger.so` (ELF 64-bit x86-64, ~832 KB) |
| Toolchains | cargo/rustc 1.98.1, python 3.14.4, node 22.22.2, dart 3.13.2, java 21.0.12.1, go 1.27.1, g++ 15, cmake 4.2.3; `kotlinc` = Kotlin 2.4.21 `kotlin-compiler.jar` driven by the Linux JDK; `swiftc` absent |
| Command | `python3 test/e2e/lib/runner.py --artifact-dir <staged dir> --report <temp>/report-linux-x64.json` |
| KylinMask | absent — the same four mask cases SKIP as on Windows |

Result: `9 sample(s), 198 result(s), 135 PASS, 0 FAIL, 63 SKIP` (exit 0).
Per language that is 17 PASS / 5 SKIP for dart, go, java, kotlin, node and
python; 16 PASS / 6 SKIP for cpp and rust; `swift` SKIPs all 21 real cases with
`missing toolchain: swiftc` (its only PASS is the synthesized `XL-PAR-01`).

Beyond `swift`, two PASS cells are narrower than the Windows row, recorded per
case rather than folded into a PASS: `rust` and `cpp` SKIP `XL-DEV-02` with
`hostname unavailable on this host` — those two samples only implement the
raw-hostname probe where the OS exposes it.

Reproduction notes for a Windows host:

- `run-core.sh` must be executed with LF endings; a stale CRLF checkout of a
  long-lived Windows worktree fails in bash before the runner starts
  (`git checkout -- test/e2e/run-core.sh` refreshes it). The committed blob is
  LF — `.gitattributes` pins `*.sh text eol=lf` — so CI clones are unaffected.
- The WSL image ships `python3`, not `python`; the Kotlin sample's build/run
  helper invokes `python`, so a `python → python3` shim on `PATH` is required
  (as is a `kotlinc` shim if the Kotlin install is the Windows one).
- Build the core inside WSL (`cargo build --release` in `core/`); a Windows
  `linux-x64` cross-build needs a Linux linker and is not what was measured.

## android-x64 grid (measured 2026-11-08)

Four samples cover `android-x64`; the three new ones close plan punch-list item 2.

| Item | Value |
|---|---|
| Host | Windows 11 `win-x64` driving `adb`; emulator `emulator-5554`, API 35, ABI `x86_64`, `dalvikvm` present on the device |
| Core artifact | built per sample from `core/Cargo.toml` with `--target x86_64-linux-android` and the NDK 27.2 `x86_64-linux-android21-clang` linker |
| Toolchains | Android SDK `build-tools 34.0.0` (`d8`), `platforms/android-34`, NDK `27.2.12479018`, platform-tools `adb 1.0.41`; JDK 21.0.11, Kotlin 2.4.21, cargo/rustc 1.98.0, Flutter 3.47.2 (Dart 3.13.2) |
| Command | `$env:KYLIN_E2E_PLATFORM="android-x64"; python test/e2e/lib/runner.py --report <temp>/report-android-all.json` |
| KylinMask | absent — the same four mask cases SKIP as on every other host |

Result: `4 sample(s), 88 result(s), 68 PASS, 0 FAIL, 20 SKIP` (exit 0) —
`XL-PAR-01` PASS across cpp, dart, kotlin and rust, i.e. the Android legs produce
identical digests. Per sample that is 17 PASS / 5 SKIP (`cpp`, `rust`, `dart`,
`kotlin`), matching the desktop profile case-for-case.

How each binding reaches the device:

| Sample | Binding mechanism on Android |
|---|---|
| `sampleAndroidCppTest` | direct link, native binary via `adb shell` |
| `sampleAndroidRustTest` | Cargo binary for `x86_64-linux-android`, single source shared with `sampleWinRustTest` via a `[[bin]] path` |
| `sampleAndroidKotlinTest` | **JNI backend of the Java wrapper** (`wrappers/java/src/android`), `javac` → `kotlinc` → `jar` → `d8` dex, run with `dalvikvm`; the Kotlin facade and public API are unchanged (no Kotlin/Native cinterop) |
| `sampleAndroidDartTest` | Flutter app (`dart:ffi` has no standalone Android runtime): `flutter build apk --debug --target-platform android-x64`, core `.so` in `jniLibs/x86_64`; results are read back from the `flutter` logcat tag |

Reproduction notes:

- The Flutter shell has no process environment of its own, so the runner passes
  its variables and CLI arguments as intent extras; `MainActivity` re-exports
  them with `Os.setenv` (the core reads the *process* environment) and forwards
  them to Dart over a `MethodChannel`. `TMPDIR` and `Directory.systemTemp` are
  pinned to the same app-private directory, because the `XL-TST-01` redirect
  compares both sides.
- Kotlin: `d8` rejects a directory as input and needs an existing `--output` dir,
  so `build.py` packs `jar`s first; `Files.readString(Path, Charset)` does not
  exist on Android, hence `Files.readAllBytes` + `String(bytes, UTF_8)` in the
  shared Kotlin sample.
- `flutter build apk` must run with the project directory as cwd; the
  `MethodChannel` config is delivered before `sample.main`, and result lines are
  written through `debugPrintSynchronously` because the queued variant loses
  them to the process exit.

## R-2 — cross-thread trace isolation (measured 2026-11-08)

Case `XL-TRC-03`. The core stores trace context in `thread_local!`, so the
contract to prove is *per thread*, not per handle: two threads must hold two
different trace ids **at the same time** without contaminating each other, and a
line emitted after the pop must carry no trace at all.

Construction (identical in eight of the nine bindings; Dart's language limit is
recorded below):

1. Two workers enter distinct trace ids (`1111…` / `2222…`) and log `inside` with
   distinct components (`trc3-a`, `trc3-b`).
2. A two-party barrier sits between *enter* and *log*, and a second barrier
   between *log* and *pop*, so both threads are provably inside their own trace
   simultaneously and neither pops before both have logged. Node uses the same
   two-phase `Atomics` barrier over a `SharedArrayBuffer`.
3. After the pop each thread logs `outside`.

Assertions: exactly 4 lines; per component, the `inside` line carries its own
`trace_id` with `span_id: null`, the `outside` line carries `trace_id: null` and
`span_id: null`, and no line in that component's group carries the other
thread's trace id.

Attribution is by the **`logger` component**, never the message: with no
KylinMask package the sink is fail-closed and masks `message` and `fields`, while
`logger`, `trace_id` and `span_id` survive. A message-based check would silently
prove nothing on this host.

Per-language binding, because not every runtime shares one handle across threads:

| Samples | How the two workers are bound | Directories |
|---|---|---|
| `rust`, `cpp`, `go`, `java`, `kotlin`, `swift`, `python` | one handle / one `Logger`, threads (Rust scoped threads, C++ `std::thread`, Go `WaitGroup` + `WithTrace` which pins with `LockOSThread`, Java/Kotlin `Thread`, Swift `Thread` + `DispatchGroup`) | one shared dir |
| `node` | one `Worker` per trace (`worker_threads`), `SharedArrayBuffer` + `Atomics` barrier; a native handle cannot be shared across V8 isolates | one dir per worker, same process, same `.so` |
| `dart` | one `Isolate` per trace, `ReceivePort` `ready`/`go` handshake; a `Logger` object cannot cross isolates | one dir per isolate, same process, same `.so` |

Dart is the narrow cell: isolates share no memory (no `SharedArrayBuffer`
equivalent) and `withTrace` is synchronous, so it cannot hold a trace open across
an asynchronous rendezvous. Both peers are made `ready` before either receives
`go`, and each then spins ~150 ms **inside** its trace before logging, so both
trace windows are open when the `inside` lines are emitted. That is
handshake-plus-overlap rather than a hard barrier; the limitation is Dart's, not
the core's, and it is recorded here instead of claimed as equivalent.

Measured after adding the case (the catalog moved from 22 to 23 cases per
sample, which is why every total below exceeds the 22-case numbers recorded
earlier in this file):

| Platform | Result | `XL-TRC-03` |
|---|---|---|
| `win-x64` | `9 sample(s), 207 result(s), 162 PASS, 0 FAIL, 45 SKIP` | PASS 9/9 |
| `android-x64` | `4 sample(s), 92 result(s), 72 PASS, 0 FAIL, 20 SKIP` | PASS 4/4 |
| `linux-x64` | `9 sample(s), 207 result(s), 143 PASS, 0 FAIL, 64 SKIP` | PASS 8/9 (`swift` SKIP: no `swiftc`) |

The `linux-x64` row is one run under WSL2 with the Linux `kotlinc`
(`2.4.21`) on `PATH`, so the Kotlin legs are included rather than SKIPped; the
only full-column SKIP is `swift`. Successful toolchains for that run:
`cargo`, `python3`, `node`, `dart`, `go`, `java 21`, `kotlinc`, `g++`, `cmake`.

Per-language detail observed (`isolated=true` in every passing row):

```text
cpp/dart/go/java/kotlin/node/python/rust  threads=2 lines=4 isolated=true      (dart: isolate=2)
node                                      threads=2 worker=2 isolated=true
```

After the Dart overlap fix the Dart row was re-run on all three platforms
(`XL-TRC-03` only): `win-x64` PASS, `android-x64` PASS, `linux-x64` PASS, each
reporting `threads=2 isolate=2 isolated=true`. The grid totals above are
unchanged because only that one row's internals changed.

Reproduction pitfalls found while measuring (not code changes):

- Rust failed `rc=101` with `os error 2` from a half-unpacked crate in
  `%TEMP%\kylinlogger\caches\cargo`; deleting that cache fixed it.
- WSL2 terminates an idle distro and `/tmp` is not preserved across separate
  `wsl` invocations, so the Linux core build, staging and runner must run in one
  shell invocation.
- The first Linux grid had 23 Dart FAILs because `dart` resolved to the Windows
  Flutter `shared.sh` shim (CRLF); an explicit Linux `PATH` fixed it.

## Cross-platform parity gate (R-14)

`test/e2e/lib/runner.py --parity <report...>` compares the per-language digest of
every catalog case marked `parity` (`XL-ENV-01`, `XL-LVL-01`, `XL-RED-01`) across
platform reports: one language must produce **one** digest. A case whose languages
appear on only one platform is printed as `NOT-COMPARED` (never a silent or
implied PASS), and a run where nothing was comparable exits non-zero, so the gate
can never pass vacuously.

CI wiring — one entry in both systems, never per-language commands:

| System | Row work | Gate |
|---|---|---|
| GitHub Actions (`ci.yml`) | `e2e-core` matrix writes `--report`, uploads `e2e-report-<platform>` | `e2e-parity` job downloads every report and runs `test/e2e/run-core.sh --parity` |
| Woodpecker | `ci-macos.yaml` / `ci-windows.yaml` run `test/e2e/run-core.sh` / `test/e2e/run-core.cmd --report` after packaging and push the report to the bridge | `ci-hub.yaml` fails when either builder's report is missing, then runs `--parity` before `publish` |

`test/e2e/run-core.cmd` is the cmd twin of `run-core.sh` (the Windows agent's
step shell is cmd); both call the same comparator.

Measured locally with three real reports (`win-x64`, `linux-x64`, `android-x64`):

```text
platforms: android-x64, linux-x64, win-x64
== cross-platform parity ==
  XL-ENV-01  NOT-COMPARED  no language on two platforms
  XL-LVL-01  PASS  cpp, dart, go, java, kotlin, node, python, rust
  XL-RED-01  NOT-COMPARED  no language on two platforms
summary: 3 platform(s), 8 language comparison(s), 0 FAIL
```

The two mask cases are not comparable on these hosts (no KylinMask package anywhere
here — see the residue list), so only `XL-LVL-01` carries the comparison. A
tampered copy of the Android report (digest prefixed with `00`) made the gate exit
1, so failure is reachable.

The runner also refuses a vacuous row: on a clean checkout with no resolved core
artifact it now exits 2 with `error: no core artifact ... the row would test
nothing` instead of printing 198 SKIPs and exiting 0. A row with the release
package in `assets/` (the CI layout) or in `build/dist/` runs normally.

## R-9 — mask cases (measured 2026-11-08)

`XL-ENV-01`, `XL-ENV-02`, `XL-RED-01` and `XL-RED-02` used to SKIP on every
host because no KylinMask native package was installed. The package is now
materialized with the canonical consumer flow, and the blocker turned out to be
two defects on the KylinLogger side, not the package's availability:

1. **Wrong ABI.** `core/src/redaction_sink.rs` bound the v1 signatures
   (`create(json)` / `mask_json(handle, json)` — NUL-terminated, no `err`).
   The published rc4 exports **v2**: `kylinmask_create(const char*, size_t,
   int32_t*)` and `kylinmask_mask_json(handle, const char*, size_t, int32_t*)`.
   Calling v1 against v2 passed garbage as the `err` out-pointer, so the library
   faulted (`access violation writing 0x8`) on **every** case, masking or not.
   The fix binds v2 and passes explicit byte lengths plus a real `&mut err`.
2. **Wrong library path.** The package lays native libs out as
   `lib/<platform-slot>/<name>` (e.g. `lib/windows-x64/kylinmask.dll`,
   `lib/linux-x64/libkylinmask.so`), while the loader only looked at the flat
   `<dir>/lib/<name>`. `platform_slot()` now maps `(OS, ARCH)` to the published
   slot and tries `lib/<slot>/<name>`, then `<slot>/lib/<name>`, then the legacy
   flat path; `KYLINMASK_LIB` still wins.

One test-side defect surfaced once masking actually ran: `XL-ENV-02` in the
node and dart samples compared the whole `fields` object with
`JSON.stringify`/`jsonEncode`, so a mask round-trip (which reorders keys) failed
the case. Both now assert the individual values (`latency_ms === 1200`,
`nested.region === 'cn-east'`, `nested.attempts === 3`), which is what the case
means.

Provenance of the package used for these runs:

| Item | Value |
|---|---|
| Declared version | `kylinartifacts.json` → `kylinmask v0.1.0-rc4` |
| Install path | `python scripts/build.py deps` (`kyart install --frozen`) → `kyart` store `%LOCALAPPDATA%\kylin\kylinartifacts-store\store\kylinmask\v0.1.0-rc4`, linked to `vendor/kylinmask/` |
| Slots installed | `windows-x64` (native), `ts-any`, `dart-any` |
| Profile | **not shipped in the package**; the run used the documented `KYLINMASK_PROFILE` dev override on the local KylinMask checkout (`configs/profiles/logger-v1.json`) |
| Env | `KYLINMASK_DIR=<worktree>/vendor/kylinmask`, `KYLINMASK_PROFILE=<KylinMask checkout>/configs/profiles/logger-v1.json`, `KYLINMASK_LIB` unset |

Measured after the fix (core rebuilt from the task branch; catalog unchanged at
23 cases):

| Platform | Result | `ENV-01` | `ENV-02` | `RED-01` | `RED-02` |
|---|---|---|---|---|---|
| `win-x64` | `9 sample(s), 207 result(s), 198 PASS, 0 FAIL, 9 SKIP` | PASS 9/9 | PASS 9/9 | PASS 9/9 | PASS 9/9 |
| `linux-x64` (WSL2) | `9 sample(s), 207 result(s), 175 PASS, 0 FAIL, 32 SKIP` | PASS 8/9 | PASS 8/9 | PASS 8/9 | PASS 8/9 |

The only `win-x64` SKIP is `XL-ERR-01` (9), which needs the error contract, not
KylinMask. On `linux-x64` the 32 SKIPs are `swift` 22 of 23 (no `swiftc`; the
synthesized `XL-PAR-01` row still reports PASS), `cpp`/`rust` `XL-DEV-02` (2),
and `XL-ERR-01` for the eight languages that ran (8). `XL-RED-03` (the dedicated
fail-closed pass) still PASSes on both, and `XL-PAR-01` now aggregates
`XL-ENV-01`, `XL-RED-01` and `XL-LVL-01` digests instead of only `XL-LVL-01`.

Observed `XL-RED-01` detail: every language reports the nested field masked
(eight report `nested=2`; `go` reports `nested=true`) and no raw value survived.
On `win-x64` six of the nine report the exact string `masked=9 nested=2 leak=0`,
while `cpp`/`python` report an empty `leak=[]` and `go` reports
`masked=true nested=true leak=[]`; `linux-x64` shows the same pattern for its
eight languages (`swift` SKIP). Because `XL-RED-01` is a parity case, the new
legs also prove the masked digest is identical across all languages that ran.

Still host-bound / not re-measured here: the Android emulator is `x86_64` while
the published package ships **only** `android-arm64`, so the four mask cases
would still SKIP on `android-x64` — that grid was measured before this fix and
was not re-run here, and the rest of its cases do not depend on KylinMask. No
Android `arm64` device exists here. One packaging gap is recorded for upstream,
not patched here: the package ships no `configs/profiles/logger-v1.json`, so the
run needs the `KYLINMASK_PROFILE` override. `kylinartifacts.json` + `kylinartifacts.lock`
(rc4) are the single authority for the version and the frozen `deps` entry point
restores exactly that. One pre-existing runner
behaviour is left as a follow-up: the synthesized `XL-PAR-01` row is assigned to
every language, so a fully-SKIP language column (e.g. `swift` on Linux) still
shows `PASS` even though it produced no digest.

## Pipeline-based verification (assessed and wired 2026-11-08)

The remaining §9.1 items are verification tasks, so the question is which
pipeline can carry them. This section records what the pipelines actually are
before anything was wired, and what the new dispatchable workflow proves.

### What exists (assessed)

| Pipeline | File | Verification jobs | Ever produced a result? |
|---|---|---|---|
| GitHub Actions CI | `.github/workflows/ci.yml` | `test` (3 OS), `e2e-core` (linux-x64, mac-x64, mac-arm64, win-x64), `e2e-parity`, `build-test-package` (4 rows), `publish-test-package` | **No.** `gh run list` on 2026-11-08 returns only the scheduled "Auto Cleanup Artifacts & Caches" workflow for the whole history; `CI — Internal Test Environment` and `Release` are active with **zero** runs. |
| GitHub Actions release | `.github/workflows/release.yml` | `build-libs` (4 rows), `publish-kylinartifacts` | No — same history. |
| Woodpecker macOS | `.woodpecker/ci-macos.yaml` | builds the darwin/ios/android slices, calls `run-core.sh --report build/e2e/mac-x64.json` | Unreadable at assessment time: the server (`192.168.3.158:8000`) did not answer a 5 s probe. Every §9.2 number in this file came from a local host run, not from pipeline output. |
| Woodpecker Windows | `.woodpecker/ci-windows.yaml` | builds the Windows slice, calls `run-core.sh --report build/e2e/win-x64.json` | Same — no pipeline output is recorded here. |
| Woodpecker hub | `.woodpecker/ci-hub.yaml` | parity gate + publish | Same. |

Three structural facts follow from the inventory:

- `ci.yml` / `release.yml` are **tag-driven** (`ci.yml` gates every job on
  `contains(inputs.RELEASE_TAG, '-rc')`; `release.yml` on a non-`-rc` `v*` tag),
  so neither can be dispatched for verification alone. Nothing triggerable
  existed before `e2e-verify.yml`.
- The Woodpecker fleet has **one macOS agent, `darwin/amd64`** (an Intel Mac).
  A workflow asking for `darwin/arm64` stays `pending` forever
  (`KylinAgents/user-config/woodpecker-info.md` §3), so `mac-arm64` can only
  ever be verified on a hosted macOS arm64 runner.
- `ci.yml`'s `e2e-core` mac-x64 row was pinned to **`macos-13`**, which GitHub
  retired (macOS 14 images retired on 2026-11-02). The row could not schedule
  even if the workflow had been dispatched, so it is now `macos-15-intel`,
  the current x64 macOS image.

### The dispatchable path (`.github/workflows/e2e-verify.yml`)

Trigger: `gh workflow run e2e-verify.yml -f REF=master` — event
`workflow_dispatch`, no tag input, no publish step.

| Job | Row | What it runs | What it proves |
|---|---|---|---|
| `e2e-desktop` | `linux-x64`, `win-x64` | `build.py build --lang rust --platform <row> --strict`, then `run-core.sh` | the desktop sample set on the two rows that already had local evidence — the parity control (`swift` SKIPs: no `swiftc` on either image) |
| `e2e-desktop` | `mac-x64` (`macos-15-intel`) | same | the same samples actually execute on Intel macOS, which no pipeline had ever shown |
| `e2e-desktop` | `mac-arm64` (`macos-latest`) | same | Apple-silicon macOS — a runner the fleet does not own |
| `e2e-parity` | all four | `run-core.sh --parity` over the four uploaded reports | one language emits ONE digest per parity case on every OS (R-14) |
| `ios-slices` | `ios-arm64` | `build.py build --platform ios-arm64 --allow-cross --strict`, `lipo -info`, `xcodebuild -create-xcframework` | §9.1 row 3, slice half: the device slice is a real arm64 archive and assembles into an XCFramework (no Apple toolchain exists on the dev host) |
| `e2e-android` | `android-x64` | `KYLIN_E2E_PLATFORM=android-x64 run-core.sh` on an API 35 **x86_64** emulator | §9.1 row 3, execution half: `cpp`, `rust` and `kotlin` run in a pipeline instead of by hand (`dart` SKIPs — the image has no Flutter); `XL-RED-01/02` SKIP with the missing-slot reason and the row exits 0 with zero FAIL |

Each row uploads its JSON report as a workflow artifact, so a PASS in the
report is traceable to the run that produced it — the same rule this file has
followed since Phase 0.

**Dispatch evidence (2026-11-08).** `gh workflow run e2e-verify.yml -f REF=master`
was accepted and created
[run 42462916160](https://github.com/KylinLabAI/KylinLogger/actions/runs/42462916160).
The workflow parsed, all six jobs were scheduled (`macos-15-intel` and
`macos-latest` both resolved — the only notes were a queue-time hint and the
`ubuntu-latest` → 26 migration notice), and `e2e-parity` queued behind them.
**No job executed.** Every job returned:

> The job was not started because recent account payments have failed or your
> spending limit needs to be increased.

`KylinLabAI/KylinLogger` is a **private** repository, so hosted runners draw on
the account's paid minutes. Until that billing block is cleared, a dispatch
proves *triggerability* only; the row results above will appear with no YAML
change once it is.

### What a hosted pipeline cannot cover (stated plainly)

| Item | Why it stays out of reach | Class |
|---|---|---|
| **every hosted row above** | `KylinLabAI/KylinLogger` is a **private** repo whose GitHub account is billing-blocked: run `42462916160` scheduled all six jobs and started none. A dispatched run can prove triggerability, never a measured row, until the payment method / spending limit is cleared. | **account** |
| §9.1 row 4 (OHOS samples) | `ohos-arm64` needs a HarmonyOS device or emulator image; hosted runners have neither (`hdc list targets` is `[Empty]` on the dev host). Needs a **self-hosted HarmonyOS runner**; otherwise the row stays open. | infrastructure |
| §9.1 row 3 (iOS **samples**) | `ios-sim-x64` / `ios-sim-arm64` are `BUILD_STAGE_ONLY` in `scripts/build.py` and absent from `PRODUCIBLE_SLUGS`, so no simulator-linked sample can be built. The device slice and its XCFramework are the furthest the current build goes. | code gap — not host capability |
| `android-x64` mask cases | the published KylinMask `v0.1.0-rc4` package ships `android-arm64` but **no `android-x64`** slot. On the x86_64 emulator `XL-RED-01/02` SKIP. A future package release that adds the slot **and** ships `logger-v1` flips them to PASS; until both exist the workflow cannot set `KYLINMASK_PROFILE` to anything real. | package gap |
| `configs/profiles/logger-v1.json` in the package | the package ships no profile, so every masked run depends on the `KYLINMASK_PROFILE` dev override — a packaging defect, not a verification gap. | code / packaging defect |
| `XL-PAR-01` aggregation | **Historical measurement (superseded).** The synthesized row used to be assigned to every language, so a fully-SKIP column (`swift` on Linux) reported PASS; the row was not a measurement there (see the R-9 section above). Fixed by TODO-007: the aggregate row is now only given to languages that produced a measured parity leg, and a run with zero measured legs SKIPs with a reason and FAILS the gate. The matrix rows above are point-in-time evidence and are intentionally left unchanged. | code defect in `test/e2e/lib/runner.py` — fixed |
| P2 `js-lite` | blocked on a WASM core; a pipeline can only run a port that exists. | core work |

