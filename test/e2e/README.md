# test/e2e — consumer-side verification

This subtree is the **top layer** of the test pyramid. Its "user" is another
program: a tiny sample app that declares the SDK, pulls the **published**
artifact, loads the real native core through a published thin wrapper and runs a
shared case set. By design it **must be** a strict external consumer even though
it is colocated in the SDK repo (`sdk-e2e-sample-app-matrix.md` §5.1 / §7).
The current sample tree does **not** yet satisfy that rule — see
"Current state and justified omissions" below.

## Target matrix (11 apps = 6 platform-primary + 5 language-primary)

| Cell | App | Platform | Language |
|---|---|---|---|
| P1 | `sampleWinGoTest` | `windows-x64` | Go |
| P2 | `sampleMacNodeTest` | `darwin-arm64` + `darwin-x64` | Node/TS |
| P3 | `sampleLinuxCppTest` | `linux-x64` | C++ (public C ABI header) |
| P4 | `sampleIOSSwiftTest` | `ios-arm64` device + simulator | Swift |
| P5 | `sampleAndroidKotlinTest` | `android-arm64` | Kotlin |
| P6 | `sampleOhosArkTSTest` | `ohos-arm64` | ArkTS |
| L1 | `sampleMacPythonTest` | macOS | Python |
| L2 | `sampleMacRustTest` | macOS | Rust |
| L3 | `sampleMacJavaTest` | macOS | Java |
| L4 | `sampleAndroidDartTest` | Android | Dart |
| L5 | `sampleMacWasmTest` | web (headless-browser runner host) | JS-Lite / WASM |

Architecture variants are extra **runs** of the same app, not new apps. This
repo ships the Node `ts-any` binding and the browser `jslite-any` asset as two
separate packages, so P2 and L5 are two distinct cells (Architecture §4 allows
either the merged dual-target form or two assets; the latter is used here).

## Hard rules

1. **Published bytes only.** Each app declares `kylinlogger` by version in its
   own dependency manifest + committed lock and restores with
   `kyart install --frozen` in CI. No `-dev` link, no locally staged bytes as
   release evidence.
2. **No repository paths.** No app may reference `core/`, the internal
   `include/`, `wrappers/` sources, or this repo's `build/` tree.
3. **Public API only**, except the C++ cell whose public surface *is* the C ABI
   header.
4. **No pure-language fallback.** A missing native core is a hard error; the
   negative C08 mode asserts that, and `native_loaded: true` is asserted in the
   separate environment report.
5. Results payload is canonical JSON (sorted keys, no timestamps/paths/host
   names); environment metadata lives in a **separate** report. Exit codes:
   `0` pass, `1` functional failure, `2` environment/setup failure.

### Dependency bootstrap contract

`build`, `test`, `deps` and bootstrap entries prove the committed
`kylinartifacts.lock` from local bytes before restoring anything. A ready tree
prints `==> deps already satisfy kylinlogger kylinartifacts.lock; skip kyart install`, and makes **no KyArt or Git invocation**. A missing, malformed,
wrong-version, wrong-sha or wrong-slot tree restores with
`kyart install --frozen` under a process-scoped empty Git credential helper;
`--force-install` restores even when ready, `--skip-install` is a hard
no-readiness-gate skip, and the two flags together fail closed. A private mirror
that genuinely needs a configured helper may set `KYLIN_ALLOW_GUI_CRED=1`, which
only removes static empty helpers (token rewrites are preserved).

The shared rationale is recorded in the
[non-interactive dependency bootstrap best practice](../../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/non-interactive-dependency-bootstrap-keychain-popups.md);
CI jobs that restore or publish dependencies pin system temp per step and upload sanitized failure artifacts from
`${{ runner.temp }}/kylinlogger/bootstrap-logs/`; jobs that create no such log (checkout/setup, browser/js-lite) have
no upload step.

## Current state and justified omissions

The existing `samples/` tree holds Windows and Android sample apps that still
copy wrapper sources / internal headers and resolve the core from the local
`build/` tree. They are **internal harness evidence**, not proof of the published
delivery chain. Replacing them with the 11 strict external-consumer projects is
tracked as follow-up work (TODO-001 Part 1 / `sdk-e2e-sample-app-matrix.md` §4)
and requires a published candidate plus CI runner cells, which are outside this
repo-only standards task's `Scope → OUT` (no CI triggering, no release publishing).

Omissions recorded here so no cell is silently dropped:

- Platform-primary cells missing as independent consumer projects: P2
  `sampleMacNodeTest` (macOS/Node) and P3 `sampleLinuxCppTest` (Linux/C++).
  P1 (Windows/Go) and P5 (Android/Kotlin) have harness samples today but still
  resolve local build bytes rather than published artifacts.
- P6 now has all three OHOS consumer app definitions (TODO-006):
  `sampleOhosArktsTest`, `sampleOhosCppTest` and `sampleOhosRustTest`. They
  consume only published OHOS/wrapper assets, reuse the single shared case
  catalog and emit the same flat shared report rows (with digests) through
  `ohos-shared/collect.py`. `e2e-ohos-arm64` is the strict asset + contract
  cell on the self-hosted OHOS agent; each `sample.json` marks
  `"device_runner": "pending-provisioning"` because running them needs an
  attached HarmonyOS device plus DevEco/Hvigor/ohpm provisioning. No device
  run is claimed.
- P4 now has all three iOS consumer app definitions (TODO-005):
  `sampleIOSSwiftTest`, `sampleIOSCppTest` and `sampleIOSDartTest`. They resolve
  only published assets, reuse the single shared case catalog and emit rows in
  the shared `{case, lang, platform, status, detail, evidence, digest}` shape;
  `ios-shared/collect.py` merges them into one flat shared report. They are
  driven by the `e2e-ios-arm64` cell (strict asset + contract gate), not by the
  desktop `discover_samples()` path. Each `sample.json` marks
  `"simulator_runner": "pending-provisioning"`: booting a simulator and running
  the three XCTest/Flutter destinations is still an open follow-up, not a
  claimed result.
- Language-primary cells missing: L1 Python, L2 Rust, L3 Java and L4 Dart.
  L5 `sampleMacWasmTest` is now present (TODO-003): a CLI-first browser sample
  with an offline Node host, a `KYLIN_E2E_NEGATIVE=1` no-fallback mode
  (case C08), fixed reviewed goldens for C01/C05, byte-identical comparison of
  the canonical `results` payload, a separate environment report, exit codes
  0/1/2 and a script-owned strict `e2e-web` CI cell. Its full Playwright
  three-engine browser run remains pending browser provisioning.
- `sampleMacWasmTest/sample.json` declares `platforms: ["web"]` on purpose: the
  in-repo `lib/runner.py` harness discovers samples by desktop slug and expects
  `XL-*` case IDs, so this external-consumer app must NOT be auto-discovered by
  `e2e-desktop`. Only the `e2e-web` job drives it.
- The shared **C01..C09** case set is still incomplete: only C01, C05 and C08
  are committed (in `sampleMacWasmTest/golden.mjs`), and that golden is local to
  this app rather than a cross-app shared spec. The existing `cases/catalog.json`
  and `lib/runner.py` remain the in-repo cross-language conformance harness, not
  the external-consumer case set. A `log()` case cannot run yet: the bare
  `wasm32-unknown-unknown` core traps without a host-provided clock/sink.
- `test/performance/` is intentionally omitted — no SDK load/soak SLO is defined.

Running the current in-repo E2E comparator:

```bash
test/e2e/run-core.sh --parity build/e2e/*.json
```

`baseline.md` records the measured platform × language matrix and the known
runner defect fixed by TODO-007 (the synthesized `XL-PAR-01` row is now only
given to languages with a measured parity leg, and a zero-measured run fails
the gate).
