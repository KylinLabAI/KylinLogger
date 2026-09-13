// redaction-sink — delegates masking of the final envelope to KylinMask
// `logger-v1` (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no
// raw fallback exist here: the profile (incl. key_denylist) is read from the
// KylinMask binary package (`KYLINMASK_DIR` — the vendored package pulled from
// KylinArtifacts, or a dev override), and the engine is KylinMask's published
// Go binding (cgo over the packaged native lib, kylinmask.Engine). Fail-closed:
// on any engine/parse error the caller writes a safe `***` placeholder — never
// the raw envelope.

package kylinlogger

import (
	"encoding/json"
	"os"
	"path/filepath"

	kylinmask "ai.kylinlab/kylinmask/kylinmask"
)

// profileCandidates returns candidate logger-v1 profile locations, in
// priority order. The deny-list lives in the KylinMask package, never here
// (AGENTS.md core-module rule).
func profileCandidates() []string {
	var out []string
	if dir := os.Getenv("KYLINMASK_DIR"); dir != "" {
		out = append(out, filepath.Join(dir, "configs", "profiles", "logger-v1.json"))
	}
	if p := os.Getenv("KYLINMASK_PROFILE"); p != "" {
		out = append(out, p)
	}
	return out
}

// loadEngine builds a KylinMask engine from the first readable logger-v1
// profile. Returns nil when unavailable OR the engine rejects the config —
// both cases are fail-closed (never a raw passthrough).
func loadEngine() *kylinmask.Engine {
	for _, p := range profileCandidates() {
		data, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		eng, err := kylinmask.New(string(data))
		if err != nil {
			continue
		}
		return eng
	}
	return nil
}

// Redactor owns the resolved masking engine for one Logger instance. It is
// resolved at Init() time so each Logger honors the env state it was created
// under (deterministic for tests; the logger-v1 profile compiles no regex).
type Redactor struct {
	engine *kylinmask.Engine
}

// NewRedactor resolves the engine now (env state at call time decides
// fail-closed behavior deterministically).
func NewRedactor() *Redactor {
	return &Redactor{engine: loadEngine()}
}

// Available reports whether a usable structured engine is present.
func (r *Redactor) Available() bool {
	return r.engine != nil
}

// Mask masks the whole envelope (fixed fields + nested fields) via KylinMask
// `logger-v1`. Returns false on any engine/parse error — the caller writes
// the fail-closed placeholder, never the raw envelope.
func (r *Redactor) Mask(env Envelope) (Envelope, bool) {
	if r.engine == nil {
		return Envelope{}, false
	}
	raw, err := json.Marshal(env)
	if err != nil {
		return Envelope{}, false
	}
	masked, err := r.engine.MaskJson(string(raw))
	if err != nil {
		return Envelope{}, false
	}
	var out Envelope
	if err := json.Unmarshal([]byte(masked), &out); err != nil {
		return Envelope{}, false
	}
	return out, true
}

// FailClosed returns the fail-closed placeholder (ACR-5/SC8): every sensitive
// surface replaced with `***`, never raw.
func FailClosed(env Envelope) Envelope {
	fields := make(map[string]any, len(env.Fields))
	for k := range env.Fields {
		fields[k] = "***"
	}
	return Envelope{
		Timestamp: env.Timestamp,
		Level:     env.Level,
		Service:   env.Service,
		TraceID:   env.TraceID,
		SpanID:    env.SpanID,
		DeviceID:  env.DeviceID,
		Logger:    env.Logger,
		Message:   "***",
		Fields:    fields,
	}
}