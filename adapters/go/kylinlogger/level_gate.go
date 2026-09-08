// level-gate — six-tier severity vocabulary + per-environment gates (ACR-2).

package kylinlogger

import (
	"os"
	"strings"
)

// Levels is the canonical six-tier vocabulary (contract §2.1), most-verbose
// first.
var Levels = [...]string{"TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"}

// nativeSynonyms mirrors the Rust SYNONYMS table (checked before the
// contains-fallbacks, and in the same order).
var nativeSynonyms = [...]struct{ syn, std string }{
	{"TRACE", "TRACE"},
	{"DBG", "DEBUG"},
	{"VERBOSE", "DEBUG"},
	{"NOTICE", "INFO"},
	{"ERR", "ERROR"},
	{"CRIT", "FATAL"},
}

func rank(level string) int {
	up := strings.ToUpper(level)
	for i, l := range Levels {
		if l == up {
			return i
		}
	}
	return 2 // INFO
}

// MapNative maps a native level string to the nearest six-tier level; never
// invents a tier (unknown levels map to INFO).
func MapNative(native string) string {
	up := strings.ToUpper(native)
	for _, l := range Levels {
		if l == up {
			return l
		}
	}
	for _, s := range nativeSynonyms {
		if strings.Contains(up, s.syn) {
			return s.std
		}
	}
	if strings.Contains(up, "DEBUG") || strings.Contains(up, "VERBOSE") {
		return "DEBUG"
	}
	if strings.Contains(up, "INFO") || strings.Contains(up, "NOTICE") {
		return "INFO"
	}
	if strings.Contains(up, "WARN") {
		return "WARN"
	}
	if strings.Contains(up, "ERROR") || strings.Contains(up, "ERR") {
		return "ERROR"
	}
	if strings.Contains(up, "FATAL") || strings.Contains(up, "CRIT") {
		return "FATAL"
	}
	return "INFO"
}

// Passes reports whether level passes the effective gate.
func Passes(level, effective string) bool {
	return rank(level) >= rank(effective)
}

// EnvDefault returns the per-environment default gate (dev=TRACE, test=DEBUG,
// prod=INFO).
func EnvDefault(env string) string {
	switch strings.ToLower(env) {
	case "dev", "development":
		return "TRACE"
	case "test":
		return "DEBUG"
	default:
		return "INFO"
	}
}

// ResolveEffective resolves the effective gate: env > explicit > env-derived
// default. An empty string means "not provided".
func ResolveEffective(envLevel, explicit string) string {
	if v := strings.TrimSpace(envLevel); v != "" {
		return MapNative(v)
	}
	if v := strings.TrimSpace(explicit); v != "" {
		return MapNative(v)
	}
	return EnvDefault(os.Getenv("KYLIN_ENV"))
}