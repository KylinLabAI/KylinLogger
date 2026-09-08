// path-resolver — unified per-OS log/config dir resolution (contract §12).
// No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR override.

package kylinlogger

import (
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"sync"
	"time"
)

var (
	runIDOnce sync.Once
	runID     string
)

// testModeRunID returns the deterministic per-process run id for test-mode
// redirects (env override, else run-<ms>-<pid> cached for the process).
func testModeRunID() string {
	runIDOnce.Do(func() {
		if v := os.Getenv("KYLIN_TEST_RUN_ID"); v != "" {
			runID = v
			return
		}
		runID = "run-" + strconv.FormatInt(time.Now().UnixMilli(), 10) + "-" + strconv.Itoa(os.Getpid())
	})
	return runID
}

// homeDir returns the best-effort home directory.
func homeDir() string {
	if v := os.Getenv("USERPROFILE"); v != "" {
		return v
	}
	if v := os.Getenv("HOME"); v != "" {
		return v
	}
	return "."
}

// DefaultLogRoot returns the root directory for all kylinlogger log output.
func DefaultLogRoot() string {
	// Test-mode redirect has the highest priority (contract §6.7): all writes
	// go to a run-scoped temp dir, never a real log dir.
	if os.Getenv("KYLIN_TEST_MODE") == "1" {
		return filepath.Join(os.TempDir(), "kylinlogger", testModeRunID())
	}
	if v := os.Getenv("KYLIN_LOG_DIR"); v != "" {
		return v
	}
	switch runtime.GOOS {
	case "windows":
		base := os.Getenv("LOCALAPPDATA")
		if base == "" {
			base = homeDir()
		}
		return filepath.Join(base, "kylinlogger", "logs")
	case "darwin":
		return filepath.Join(homeDir(), "Library", "Logs", "kylinlogger")
	default:
		return filepath.Join(homeDir(), ".kylinlogger", "logs")
	}
}

// LogDir returns the per-service log directory.
func LogDir(service string) string {
	return filepath.Join(DefaultLogRoot(), service)
}

// ConfigDir returns the config directory (device_id persistence, etc.).
func ConfigDir() string {
	if v := os.Getenv("KYLIN_CONFIG_DIR"); v != "" {
		return v
	}
	if runtime.GOOS == "windows" {
		base := os.Getenv("LOCALAPPDATA")
		if base == "" {
			base = homeDir()
		}
		return filepath.Join(base, "kylinlogger", "config")
	}
	return filepath.Join(homeDir(), ".kylinlogger")
}

// EnsureDir ensures a directory exists (best-effort; never panics to the
// caller).
func EnsureDir(dir string) {
	_ = os.MkdirAll(dir, 0o755)
}