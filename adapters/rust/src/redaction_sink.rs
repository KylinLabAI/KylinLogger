//! redaction-sink — delegates masking of the final envelope to KylinMask
//! `logger-v1` (ACR-5, tech_design §4.1/§5.4/§6.4). No local deny-list and no
//! raw fallback exist here: the profile (incl. key_denylist) is read from the
//! KylinMask checkout (`KYLINMASK_DIR`), and the engine is KylinMask's own core
//! crate (`kylinmask::Engine`). Fail-closed: on any engine/parse error the
//! caller writes a safe `***` placeholder — never the raw envelope.

use std::env;
use std::path::{Path, PathBuf};

use kylinmask::Engine;

use crate::envelope::Envelope;

/// Candidate logger-v1 profile locations, in priority order. The deny-list
/// lives in the KylinMask package, never here (AGENTS.md core-module rule).
fn profile_candidates() -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Ok(dir) = env::var("KYLINMASK_DIR") {
        if !dir.trim().is_empty() {
            out.push(Path::new(&dir).join("configs").join("profiles").join("logger-v1.json"));
        }
    }
    if let Ok(p) = env::var("KYLINMASK_PROFILE") {
        if !p.trim().is_empty() {
            out.push(PathBuf::from(p));
        }
    }
    out
}

/// Build a KylinMask engine from the first readable logger-v1 profile.
/// Returns None when unavailable OR the profile lacks a structured config —
/// both cases are fail-closed (never a raw passthrough via `mask_json_str`).
fn load_engine() -> Option<Engine> {
    for p in profile_candidates() {
        let text = match std::fs::read_to_string(&p) {
            Ok(t) => t,
            Err(_) => continue,
        };
        match Engine::from_json(&text) {
            Ok(e) if e.has_structured() => return Some(e),
            _ => continue,
        }
    }
    None
}

/// Owns the resolved masking engine for one Logger instance. Resolved at
/// `init()` time so each Logger honors the env state it was created under
/// (deterministic for tests, cheap: the logger-v1 profile compiles no regex).
pub struct Redactor {
    engine: Option<Engine>,
}

impl Redactor {
    pub fn new() -> Self {
        Redactor { engine: load_engine() }
    }

    /// Whether a usable structured engine is present.
    pub fn available(&self) -> bool {
        self.engine.is_some()
    }

    /// Mask the whole envelope (fixed fields + nested fields) via KylinMask
    /// `logger-v1`. Returns None on any engine/parse error — the caller writes
    /// the fail-closed placeholder, never the raw envelope.
    pub fn mask(&self, env: &Envelope) -> Option<Envelope> {
        let engine = self.engine.as_ref()?;
        let json = serde_json::to_string(env).ok()?;
        let masked = engine.mask_json_str(&json).ok()?;
        serde_json::from_str(&masked).ok()
    }
}

impl Default for Redactor {
    fn default() -> Self {
        Self::new()
    }
}

/// Fail-closed placeholder (ACR-5/SC8): every sensitive surface replaced with
/// `***`, never raw.
pub fn fail_closed(env: &Envelope) -> Envelope {
    let mut fields = serde_json::Map::new();
    for k in env.fields.keys() {
        fields.insert(k.clone(), serde_json::Value::String("***".into()));
    }
    Envelope {
        timestamp: env.timestamp.clone(),
        level: env.level.clone(),
        service: env.service.clone(),
        trace_id: env.trace_id.clone(),
        span_id: env.span_id.clone(),
        device_id: env.device_id.clone(),
        logger: env.logger.clone(),
        message: "***".into(),
        fields,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn env_with_fields(fields: serde_json::Map<String, serde_json::Value>) -> Envelope {
        crate::envelope::assemble(crate::envelope::AssembleInput {
            level: "info".into(),
            service: "svc".into(),
            component: "app".into(),
            message: "hi".into(),
            fields: Some(fields),
            trace_id: None,
            span_id: None,
            device_id: "d".repeat(16),
        })
    }

    #[test]
    fn fail_closed_masks_every_surface() {
        let mut fields = serde_json::Map::new();
        fields.insert("token".into(), serde_json::json!("raw"));
        fields.insert("n".into(), serde_json::json!(42));
        let out = fail_closed(&env_with_fields(fields));
        assert_eq!(out.message, "***");
        assert_eq!(out.fields["token"], serde_json::json!("***"));
        assert_eq!(out.fields["n"], serde_json::json!("***"));
    }

    #[test]
    fn no_engine_is_unavailable_and_fail_closed() {
        // Without KYLINMASK_DIR/KYLINMASK_PROFILE there is no engine.
        let saved_dir = env::var_os("KYLINMASK_DIR");
        let saved_profile = env::var_os("KYLINMASK_PROFILE");
        env::remove_var("KYLINMASK_DIR");
        env::remove_var("KYLINMASK_PROFILE");
        let r = Redactor::new();
        if let Some(d) = saved_dir {
            env::set_var("KYLINMASK_DIR", d);
        }
        if let Some(p) = saved_profile {
            env::set_var("KYLINMASK_PROFILE", p);
        }
        assert!(!r.available());
        assert!(r.mask(&env_with_fields(serde_json::Map::new())).is_none());
    }
}
