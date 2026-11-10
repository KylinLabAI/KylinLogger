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
| L5 | `sampleMacWasmTest` | macOS headless browser | JS-Lite / WASM |

Architecture variants are extra **runs** of the same app, not new apps. Both
the `node` and the `browser` branch of the dual-target TS asset must be exercised.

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
  `sampleMacNodeTest` (macOS/Node), P3 `sampleLinuxCppTest` (Linux/C++), P4
  `sampleIOSSwiftTest` (iOS: TODO-005) and P6 `sampleOhosArkTSTest`
  (OHOS: TODO-006). P1 (Windows/Go) and P5 (Android/Kotlin) have harness samples
  today but still resolve local build bytes rather than published artifacts.
- Language-primary cells missing: L1 Python, L2 Rust, L3 Java, L4 Dart and L5
  `sampleMacWasmTest` (browser/WASM: TODO-003). The browser cell is a
  language-primary omission, not a platform-primary one.
- The shared C01..C09 case spec, independent goldens, canonical result payload,
  separate environment report and negative missing-library mode are not yet
  committed; the current `cases/catalog.json` and `lib/runner.py` are the
  in-repo cross-language conformance harness, not the external-consumer case set.
- `test/performance/` is intentionally omitted — no SDK load/soak SLO is defined.

Running the current in-repo E2E comparator:

```bash
test/e2e/run-core.sh --parity build/e2e/*.json
```

`baseline.md` records the measured platform × language matrix and the known
runner defect tracked by TODO-007.
