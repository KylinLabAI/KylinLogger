//! device-id — SHA-256(stable id)[:16], persisted (ACR-4).

use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};

use crate::path_resolver;

/// Stable per-device source, in priority order (env override -> hostname fallback).
pub fn stable_source() -> String {
    for key in ["KYLIN_STABLE_ID", "DEVICE_ID_SOURCE"] {
        if let Ok(v) = std::env::var(key) {
            let v = v.trim();
            if !v.is_empty() {
                return v.to_string();
            }
        }
    }
    std::env::var("COMPUTERNAME")
        .or_else(|_| std::env::var("HOSTNAME"))
        .unwrap_or_else(|_| "unknown-device".into())
}

/// SHA-256(stable_id)[:16] — hex digest, never reversible.
pub fn hash16(input: &str) -> String {
    let mut h = Sha256::new();
    h.update(input.as_bytes());
    let out = h.finalize();
    let hex: String = out.iter().map(|b| format!("{:02x}", b)).collect();
    hex[..16].to_string()
}

fn id_file(config_dir: &Path) -> PathBuf {
    config_dir.join("device_id.json")
}

/// Load the persisted device_id (from the given config dir), or create +
/// persist a new one. Idempotent, thread-safe: a single global cache (device
/// identity is process-global by design) initialized with the first config dir.
pub fn load_or_create(config_dir: &Path) -> String {
    static CACHE: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    CACHE
        .get_or_init(|| {
            let file = id_file(config_dir);
            if let Ok(text) = fs::read_to_string(&file) {
                if let Ok(parsed) = serde_json::from_str::<serde_json::Value>(&text) {
                    if let Some(id) = parsed.get("device_id").and_then(|v| v.as_str()) {
                        if id.len() == 16 && id.chars().all(|c| c.is_ascii_hexdigit()) {
                            return id.to_string();
                        }
                    }
                }
            }
            let id = hash16(&stable_source());
            // Persist best-effort; a failure degrades to in-memory only (non-fatal).
            if let Some(dir) = Path::new(&file).parent() {
                let _ = fs::create_dir_all(dir);
                let payload = serde_json::json!({ "device_id": id, "source": "env-or-hostname" });
                let _ = fs::write(&file, serde_json::to_string(&payload).unwrap_or_default());
            }
            id
        })
        .clone()
}

/// Current device id using the env-resolved config dir (fallback path).
pub fn current() -> String {
    load_or_create(&path_resolver::config_dir())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hash_is_16_hex() {
        let h = hash16("hostname-placeholder");
        assert_eq!(h.len(), 16);
        assert!(h.chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn deterministic() {
        assert_eq!(hash16("x"), hash16("x"));
        assert_ne!(hash16("x"), hash16("y"));
    }
}
