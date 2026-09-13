// KylinLogger — brand-agnostic logging SDK (Go adapter).
//
// One-way dependency (KylinLogger -> KylinMask): the redaction sink delegates
// structured masking to the KylinMask Go binding (kylinmask.Engine.MaskJson
// with the logger-v1 profile). The binding is consumed EXCLUSIVELY as the
// published Go module package from KylinArtifacts, pulled by
// `tools/build.py kylinmask-pull` into the gitignored vendor cache
// `vendor/kylinmask/go` (node_modules analogy: a vendored binary dependency —
// never a source checkout). `KYLINMASK_DIR` remains the dev escape hatch.
//
// The vendored module compiles against the packaged headers + native lib
// (CGO_CFLAGS/CGO_LDFLAGS exported by tools/build.py from <dir>/go/include and
// <dir>/go/lib). Without the vendor cache the module does not resolve and `go
// build` fails at module resolution — provision first with `kylinmask-pull`.

module ai.kylinlab/kylinlogger

go 1.21

require ai.kylinlab/kylinmask v0.0.0

replace ai.kylinlab/kylinmask => ../../../vendor/kylinmask/go
