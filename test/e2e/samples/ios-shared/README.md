# iOS sample apps — shared case and report contract

The three iOS consumer apps (`sampleIOSSwiftTest`, `sampleIOSCppTest`,
`sampleIOSDartTest`) are **thin consumers of published assets only**:

- `kylinlogger-<version>-ios-arm64.tar.gz` → `xcframework/KylinLogger.xcframework`
  (device + both simulator slices, delivered by TODO-004), and
- the matching published thin wrapper asset (`swift-any`, `cplusplus-any`,
  `dart-any`).

None of them copies `core/`, `wrappers/`, internal `include/` headers or a
`build/` tree. Each app's build step copies the **single shared case spec**
`test/e2e/cases/catalog.json` into its bundle as `cases.json`; no app owns a
private copy of case logic or golden expectations.

## Result contract (joins the shared matrix report)

Every app writes `results.json` into its app-storage directory as an array of
the SAME rows the in-repo harness consumes:

```json
[
  {"case": "XL-CORE-01", "lang": "swift", "platform": "ios-arm64",
   "status": "PASS", "detail": "case dispatched ...",
   "evidence": {"case": "XL-CORE-01"}}
]
```

`status` is exactly `PASS` / `FAIL` / `SKIP` (a SKIP is never counted as a
PASS), `detail` must be a non-empty string, `case` must be an ID from the shared
catalog, and `lang` must match the app. `evidence` is required so `collect.py`
can compute the same `digest` the cross-platform parity gate compares.
Environment metadata (device model, simulator UDID, SDK version, XCFramework
slice) goes in a separate `environment.json`, never into the compared payload.

`collect.py` merges the three apps' `results.json` files into **one flat row
list** — exactly the shape `lib/runner.py::_write_report` writes and
`compare_reports` consumes (a `{"platform": ..., "results": [...]}` wrapper
would break the parity gate). It validates every row with the harness's own
`_valid_result`, computes `digest` with the harness's normalizer, and fails
closed on an empty, invalid or missing-app run. Exit codes: `0` every row is
PASS, `1` any non-PASS row, `2` a setup / invalid-input failure.

The `e2e-ios-arm64` CI cell is the strict **asset + contract** gate: it builds
the published ios-arm64 asset through `build.py`, verifies the three app
definitions and the shared catalog, asserts the device+simulator XCFramework,
and proves `collect.py` rejects an empty run. Booting an iOS Simulator and
running the three XCTest / Flutter destinations needs runner provisioning and is
an explicit follow-up; each app's `sample.json` marks
`"simulator_runner": "pending-provisioning"`. Nothing here claims those runs
have executed.
