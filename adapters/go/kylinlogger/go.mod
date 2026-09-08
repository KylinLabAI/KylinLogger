// KylinLogger — brand-agnostic logging SDK (Go adapter).
//
// One-way dependency (KylinLogger -> KylinMask): the redaction sink delegates
// structured masking to the KylinMask Go wrapper (kylinmask.Engine.MaskJson
// with the logger-v1 profile). The wrapper dir is a local Go module whose
// source lives in the canonical sibling checkout layout
// (`Workspace/KylinMask/KylinMask` next to `Workspace/KylinLogger/KylinLogger`),
// matching how CI provisions the SDK — the same layout the Rust adapter uses
// (`path = "../../../../KylinMask/KylinMask/core"`).
//
// PREREQUISITE (KylinMask repo, out of scope of this adapter):
//   `wrappers/go/go.mod` must declare `module ai.kylinlab/kylinmask` so the
//   package `ai.kylinlab/kylinmask/kylinmask` resolves through the replace
//   below. The wrapper itself builds against the built native core
//   (`cargo build --release` in the KylinMask checkout -> target/release).
//   Without it, `go build` of this module fails at module resolution — the
//   adapter imports the real engine, never a local reimplementation.
//
// For a standalone checkout, point the replace at a local KylinMask clone
// (or a tagged release: `replace ai.kylinlab/kylinmask => kylinlab/kylinmask v1.2.0`).

module ai.kylinlab/kylinlogger

go 1.21

require ai.kylinlab/kylinmask v0.0.0

replace ai.kylinlab/kylinmask => ../../../../../KylinMask/KylinMask/wrappers/go