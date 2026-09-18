//! destinations — routes masked envelopes to rotating file / console sinks
//! (ACR-6/7). Auto-fallback to console when a destination is unavailable;
//! test-mode redirects via path-resolver (temp). Thread-safe: `write` may be
//! called from the async-queue drain worker.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::SystemTime;

use crate::envelope::{iso_date, to_line, Envelope};
use crate::path_resolver;

pub struct RotationConfig {
    pub size_bytes: u64,
    pub daily: bool,
    pub keep: usize,
}

pub const DEFAULT_ROTATION: RotationConfig = RotationConfig {
    size_bytes: 10 * 1024 * 1024,
    daily: true,
    keep: 20,
};

pub struct DestConfig {
    /// 'file' | 'console' | 'file,console' | 'oslog' | 'logcat'
    pub dest: String,
    pub service: String,
    /// Fully-resolved log directory (the test-mode redirect is applied by the
    /// caller, so `Destinations` never re-derives it from global state).
    pub log_dir: PathBuf,
    pub container_mode: bool,
    pub rotation: RotationConfig,
}

pub struct Destinations {
    service: String,
    log_dir_path: PathBuf,
    rotation: RotationConfig,
    dests: Vec<String>,
    file_fallback: AtomicBool,
}

impl Destinations {
    pub fn new(cfg: DestConfig) -> Self {
        // The log dir is fully resolved by the caller (test-mode redirect
        // already applied) — never re-derived here from global state (SC5).
        let log_dir_path = cfg.log_dir;
        // Container mode forces stdout/console (contract §11).
        let dests = if cfg.container_mode {
            vec!["console".to_string()]
        } else {
            let parts: Vec<String> = cfg
                .dest
                .split(',')
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty())
                .collect();
            if parts.is_empty() {
                vec!["file".to_string()]
            } else {
                parts
            }
        };
        Destinations {
            service: cfg.service,
            log_dir_path,
            rotation: cfg.rotation,
            dests,
            file_fallback: AtomicBool::new(false),
        }
    }

    /// Fan-out one masked envelope to every configured sink.
    pub fn write(&self, masked: &Envelope) {
        let line = to_line(masked);
        for d in &self.dests {
            if d == "file" {
                self.write_file(&line);
            } else {
                // console / oslog / logcat echo — stdout/JSON (ACR-6/7)
                println!("{line}");
            }
        }
    }

    fn write_file(&self, line: &str) {
        if self.file_fallback.load(Ordering::Relaxed) {
            println!("{line}"); // ACR-7 fallback; never silently lost
            return;
        }
        if self.try_write_file(line).is_err() {
            self.file_fallback.store(true, Ordering::Relaxed);
            println!("{line}"); // dest unavailable -> console fallback (ACR-7)
        }
    }

    fn try_write_file(&self, line: &str) -> std::io::Result<()> {
        use std::io::Write;
        path_resolver::ensure_dir(&self.log_dir_path);
        let today = iso_date(SystemTime::now());
        let base = format!("{}-{}.log", self.service, today);
        let file_path = self.log_dir_path.join(&base);
        let mut f = fs::OpenOptions::new().create(true).append(true).open(&file_path)?;
        writeln!(f, "{line}")?;
        self.rotate_if_needed(&file_path, &base);
        Ok(())
    }

    /// Size rotation (10 MB split) + daily keep (<= 20 files). Best-effort —
    /// rotation never breaks the log path.
    fn rotate_if_needed(&self, file_path: &Path, _base: &str) {
        let _ = (|| -> std::io::Result<()> {
            let st = fs::metadata(file_path)?;
            if st.len() >= self.rotation.size_bytes {
                for n in (1..self.rotation.keep).rev() {
                    let from = numbered(file_path, n);
                    let to = numbered(file_path, n + 1);
                    if from.exists() {
                        fs::rename(&from, &to)?;
                    }
                }
                fs::rename(file_path, numbered(file_path, 1))?;
            }
            if self.rotation.daily {
                let dir = self.log_dir_path.clone();
                let mut entries: Vec<(PathBuf, u128)> = Vec::new();
                if let Ok(rd) = fs::read_dir(&dir) {
                    for e in rd.flatten() {
                        let name = e.file_name().to_string_lossy().into_owned();
                        if !is_rotating_log(&name, &self.service) {
                            continue;
                        }
                        let mtime = e
                            .metadata()
                            .ok()
                            .and_then(|m| m.modified().ok())
                            .and_then(|t| t.duration_since(SystemTime::UNIX_EPOCH).ok())
                            .map(|d| d.as_millis())
                            .unwrap_or(0);
                        entries.push((e.path(), mtime));
                    }
                }
                entries.sort_by_key(|a| std::cmp::Reverse(a.1)); // newest first
                for (p, _) in entries.into_iter().skip(self.rotation.keep) {
                    let _ = fs::remove_file(p);
                }
            }
            Ok(())
        })();
    }
}

fn numbered(file_path: &Path, n: usize) -> PathBuf {
    PathBuf::from(format!("{}.{}", file_path.display(), n))
}

/// `true` for `<service>-YYYY-MM-DD.log[.N]` rotating-log names only (never
/// config records such as device_id.json).
fn is_rotating_log(name: &str, service: &str) -> bool {
    let Some(rest) = name.strip_prefix(&format!("{service}-")) else {
        return false;
    };
    let (date, tail) = rest.split_at(rest.len().min(10));
    if date.len() != 10
        || date.as_bytes()[4] != b'-'
        || date.as_bytes()[7] != b'-'
        || !date[..4].chars().all(|c| c.is_ascii_digit())
        || !date[5..7].chars().all(|c| c.is_ascii_digit())
        || !date[8..10].chars().all(|c| c.is_ascii_digit())
    {
        return false;
    }
    tail == ".log" || (tail.starts_with(".log.") && tail[5..].chars().all(|c| c.is_ascii_digit()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rotating_log_matcher() {
        assert!(is_rotating_log("conformance-svc-2026-09-08.log", "conformance-svc"));
        assert!(is_rotating_log("conformance-svc-2026-09-08.log.3", "conformance-svc"));
        assert!(!is_rotating_log("device_id.json", "conformance-svc"));
        assert!(!is_rotating_log("other-2026-09-08.log", "conformance-svc"));
    }
}
