// device-id — SHA-256(stable id)[:16], persisted (ACR-4).

package kylinlogger

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"sync"
)

// StableSource returns the stable per-device source, in priority order
// (env override -> hostname fallback).
func StableSource() string {
	for _, key := range []string{"KYLIN_STABLE_ID", "DEVICE_ID_SOURCE"} {
		if v := strings.TrimSpace(os.Getenv(key)); v != "" {
			return v
		}
	}
	if v := os.Getenv("COMPUTERNAME"); v != "" {
		return v
	}
	if v := os.Getenv("HOSTNAME"); v != "" {
		return v
	}
	return "unknown-device"
}

// Hash16 returns SHA-256(input)[:16] as lowercase hex — never reversible.
func Hash16(input string) string {
	sum := sha256.Sum256([]byte(input))
	return hex.EncodeToString(sum[:])[:16]
}

func isHex16(s string) bool {
	if len(s) != 16 {
		return false
	}
	for _, c := range s {
		if !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f' || c >= 'A' && c <= 'F') {
			return false
		}
	}
	return true
}

var (
	deviceIDOnce  sync.Once
	deviceIDCache string
)

func loadOrCreateDeviceID() string {
	deviceIDOnce.Do(func() {
		file := filepath.Join(ConfigDir(), "device_id.json")
		if data, err := os.ReadFile(file); err == nil {
			var parsed struct {
				DeviceID string `json:"device_id"`
			}
			if json.Unmarshal(data, &parsed) == nil && isHex16(parsed.DeviceID) {
				deviceIDCache = parsed.DeviceID
				return
			}
		}
		id := Hash16(StableSource())
		// Persist best-effort; a failure degrades to in-memory only (non-fatal).
		if os.MkdirAll(filepath.Dir(file), 0o755) == nil {
			payload := map[string]string{"device_id": id, "source": "env-or-hostname"}
			if b, err := json.Marshal(payload); err == nil {
				_ = os.WriteFile(file, b, 0o644)
			}
		}
		deviceIDCache = id
	})
	return deviceIDCache
}

// CurrentDeviceID returns the in-memory current value; loads if not loaded.
func CurrentDeviceID() string {
	return loadOrCreateDeviceID()
}