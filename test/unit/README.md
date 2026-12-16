# test/unit — published-contract regression suite

Fast, fully isolated, offline unit tests. No network, no KylinArtifacts access,
no toolchain and no shared state.

| Test | Contract it freezes |
|---|---|
| `test_sdk_contract.py :: AbiSurfaceTest` | the 13 full C ABI v1 prototypes (return type + parameters), `KYLOGGER_ABI_VERSION_MAJOR`, handle `Send` / concurrent-call documentation, explicit-byte-length rule (Architecture §2.2) |
| `test_sdk_contract.py :: ManifestContractTest` | the real `ensure_manifest()` consumer tolerates additive manifest fields and keeps the committed pin; the lock carries no `auto` and pins sha256 (Architecture §7.3 / §8) |
| `test_sdk_contract.py :: AssetSizeGateTest` | the single-asset 2 GiB guard refuses an oversized asset **on the `cmd_package` collection path** (Architecture §7.1) |
| `test_wasm_target.py` | freezes the wasm32 target registration, the `any` asset-name contract, the produced archive's `lib/wasm32/*.wasm` contents and metadata, the host-smoke guard, and the host-only cfg seams |
| `test_ios_slices.py` | freezes the two iOS simulator Rust triples, the no-standalone-asset rule, the slice-only build routing and the fail-closed XCFramework assembly gate |
| `test_ios_samples.py` | freezes the three iOS consumer apps' published-asset-only contract, shared-case reuse, harness non-discovery, the strict asset+contract CI cell, the flat shared report shape with digests and the fail-closed collector |
| `test_ohos_samples.py` | mirrors that contract for the three OHOS apps, including the real `compare_reports` compatibility check and the strict OHOS asset+contract CI cell |
| `test_parity_aggregation.py` | red-first regression for honest `XL-PAR-01` aggregation: zero measured parity legs never pass, a language without a measured leg is not marked PASS, divergence still FAILs, and `--case` runs do not gain a spurious gate failure |
| `test_non_interactive_git_env.py` | TODO-027 contract: scoped Git env + redaction, lock-verified ready/fail-closed decisions, force/skip conflict, real build/CI call sites, docs and wrapper wiring |

Runner (one entry for this suite):

```bash
python3 -m unittest discover -s test/unit -v
```

Core Rust unit tests still run through the single build entry
(`python3 scripts/build.py test --lang rust --strict`); this suite covers the
publish/consumption contracts that the core tests cannot see.
