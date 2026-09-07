//! path-resolver — unified per-OS log/config dir resolution (contract §12).
//! No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR override.

use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

/// Deterministic per-process run id for test-mode redirects.
fn test_mode_run_id() -> String {
    static RUN_ID: OnceLock<String> = OnceLock::new();
    RUN_ID
        .get_or_init(|| {
            env::var("KYLIN_TEST_RUN_ID").unwrap_or_else(|_| {
                let now = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|d| d.as_millis())
                    .unwrap_or(0);
                format!("run-{}-{}", now, std::process::id())
            })
        })
        .clone()
}

/// Best-effort home directory (avoiding deprecated `env::home_dir`).
fn home_dir() -> PathBuf {
    env::var("USERPROFILE")
        .or_else(|_| env::var("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from("."))
}

/// Root directory for all kylinlogger log output.
pub fn default_log_root() -> PathBuf {
    // Test-mode redirect has the highest priority (contract §6.7): all writes
    // go to a run-scoped temp dir, never a real log dir.
    if env::var("KYLIN_TEST_MODE").map(|v| v == "1").unwrap_or(false) {
        return env::temp_dir()
            .join("kylinlogger")
            .join(test_mode_run_id());
    }
    if let Ok(dir) = env::var("KYLIN_LOG_DIR") {
        if !dir.trim().is_empty() {
            return PathBuf::from(dir);
        }
    }
    #[cfg(windows)]
    {
        let base = env::var("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|_| home_dir());
        base.join("kylinlogger").join("logs")
    }
    #[cfg(target_os = "macos")]
    {
        return home_dir().join("Library").join("Logs").join("kylinlogger");
    }
    #[cfg(not(any(windows, target_os = "macos")))]
    {
        return home_dir().join(".kylinlogger").join("logs");
    }
}

/// Per-service log directory.
pub fn log_dir(service: &str) -> PathBuf {
    default_log_root().join(service)
}

/// Config directory (device_id persistence, etc.).
pub fn config_dir() -> PathBuf {
    if let Ok(dir) = env::var("KYLIN_CONFIG_DIR") {
        if !dir.trim().is_empty() {
            return PathBuf::from(dir);
        }
    }
    #[cfg(windows)]
    {
        let base = env::var("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|_| home_dir());
        base.join("kylinlogger").join("config")
    }
    #[cfg(not(windows))]
    {
        return home_dir().join(".kylinlogger");
    }
}

/// Ensure a directory exists (best-effort; never panics to the caller).
pub fn ensure_dir(dir: &Path) {
    let _ = fs::create_dir_all(dir);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn log_dir_is_service_scoped() {
        let a = log_dir("svc-a");
        let b = log_dir("svc-b");
        assert_ne!(a, b);
        assert_eq!(a.file_name().unwrap().to_string_lossy(), "svc-a");
    }
}
