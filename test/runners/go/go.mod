// Go conformance suite — every E2E-* case from ta_plan.md, run against the
// BUILT adapter with the real KylinMask engine (SC8). Mirrors
// test/runners/rust/src/main.rs and reads the SAME shared fixtures
// (test/fixtures/conformance.json).
//
// Run: go run ./test/runners/go

module kylinlogger-conformance

go 1.21

require (
	ai.kylinlab/kylinlogger v0.0.0
	ai.kylinlab/kylinmask v0.0.0
)

replace ai.kylinlab/kylinlogger => ../../../adapters/go/kylinlogger

// One-way dependency (KylinLogger -> KylinMask): the published Go binding
// module from the vendor cache (same module as the adapter consumes — see
// adapters/go/kylinlogger/go.mod). Provision via `tools/build.py kylinmask-pull`.
replace ai.kylinlab/kylinmask => ../../../vendor/kylinmask/go