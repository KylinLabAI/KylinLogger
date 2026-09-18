//! adapter — the core orchestrator (public API of the core; wrappers map this
//! onto their language-native surface via the C ABI).
//!
//! The pipeline is:
//!
//!   gate -> envelope -> async-queue -> redaction-sink -> destinations
//!
//! Every failure on the log path is fail-closed: a safe placeholder (`***`) or
//! a drop — never raw sensitive data, never a crash.

use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use serde_json::{Map, Value};

use crate::async_queue::{AsyncQueue, QueueStats};
use crate::destinations::{DestConfig, Destinations, DEFAULT_ROTATION};
use crate::device_id;
use crate::envelope::{assemble, AssembleInput};
use crate::level_gate;
use crate::path_resolver;
use crate::redaction_sink::{fail_closed, Redactor};
use crate::trace_context;

/// Bootstrap options.
#[derive(Debug, Clone, Default)]
pub struct InitOptions {
    /// Logical service name, cross-process constant.
    pub service: String,
    /// Severity gate override ('trace'..'fatal'); default resolved from env.
    pub level: Option<String>,
    /// KYLIN_LOG_DEST override: 'file' | 'console' | comma-combined.
    pub dest: Option<String>,
    /// KYLIN_LOG_DIR override.
    pub log_dir: Option<PathBuf>,
    /// KYLIN_TEST_MODE override; test runs redirect to temp.
    pub test_mode: Option<bool>,
}

/// Shared runtime state for one Logger (and its children).
struct Inner {
    service: String,
    gate: Mutex<&'static str>,
    queue: AsyncQueue,
}

/// The logger handle. Cheap to clone; `child` shares the same pipeline state.
#[derive(Clone)]
pub struct Logger {
    state: Option<Arc<Inner>>,
    fixed_component: Option<String>,
}

/// Detect container environments (contract §11). Env-driven; overridable.
pub fn detect_container() -> bool {
    if let Ok(v) = std::env::var("KYLIN_CONTAINER") {
        let v = v.trim().to_lowercase();
        return v == "1" || v == "true";
    }
    std::env::var("KUBERNETES_SERVICE_HOST").is_ok() || std::env::var("DOCKER_CONTAINER").is_ok()
}

fn build_inner(opts: &InitOptions) -> Arc<Inner> {
    let service = if opts.service.trim().is_empty() {
        "unknown".to_string()
    } else {
        opts.service.trim().to_string()
    };
    let test_mode = opts.test_mode.unwrap_or_else(path_resolver::env_test_mode);
    let container_mode = detect_container();
    let dest = opts
        .dest
        .clone()
        .unwrap_or_else(|| std::env::var("KYLIN_LOG_DEST").unwrap_or_default());

    // Resolve the log/config roots ONCE, explicitly (no process-global state):
    // test mode redirects to a run-scoped temp tree, overriding any explicit dir.
    let log_dir = if test_mode {
        path_resolver::test_root().join(&service)
    } else {
        // An explicit `log_dir` option is the FINAL directory; otherwise the
        // unified resolver applies the KYLIN_LOG_DIR root + a per-service
        // subdir (single-sourced in path_resolver).
        opts.log_dir
            .clone()
            .unwrap_or_else(|| path_resolver::log_dir(&service))
    };
    let config_dir = if test_mode {
        path_resolver::test_root().join("config")
    } else {
        path_resolver::config_dir()
    };

    let destinations = Arc::new(Destinations::new(DestConfig {
        dest,
        service: service.clone(),
        log_dir,
        container_mode,
        rotation: DEFAULT_ROTATION,
    }));

    // Redactor is resolved NOW: env state at init time decides fail-closed
    // behavior deterministically (no global cache -> tests can flip env).
    let redactor = Redactor::new();
    let dest_for_drain = Arc::clone(&destinations);
    let queue = AsyncQueue::new(
        move |env| {
            let out = match redactor.mask(&env) {
                Some(masked) => masked,
                None => fail_closed(&env), // never the raw envelope
            };
            dest_for_drain.write(&out);
        },
        crate::async_queue::DEFAULT_CAPACITY,
    );

    let effective = level_gate::resolve_effective(
        std::env::var("KYLIN_LOG_LEVEL").ok().as_deref(),
        opts.level.as_deref(),
    );
    // Pre-load device_id so the first log call never blocks on identity
    // resolution (ACR-4); the explicit config dir keeps test mode isolated.
    device_id::load_or_create(&config_dir);

    Arc::new(Inner {
        service,
        gate: Mutex::new(effective),
        queue,
    })
}

/// One-line bootstrap. Returns a Logger; init failure is non-fatal — the
/// caller gets a degraded Logger that silently drops (fail-closed, never raw,
/// never crashes; ACR-9).
pub fn init(opts: InitOptions) -> Logger {
    let state = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| build_inner(&opts))).ok();
    Logger { state, fixed_component: None }
}

impl Logger {
    fn emit(&self, level: &str, component: &str, message: &str, fields: Option<Map<String, Value>>) {
        let Some(state) = &self.state else {
            return; // degraded: silent-drop (fail-closed, never raw)
        };
        let std = level_gate::map_native(level);
        if !level_gate::passes(std, *state.gate.lock().unwrap()) {
            return; // silent drop below the gate
        }
        let ctx = trace_context::current();
        let comp = self
            .fixed_component
            .clone()
            .unwrap_or_else(|| component.to_string());
        let env = assemble(AssembleInput {
            level: std.to_string(),
            service: state.service.clone(),
            component: comp,
            message: message.to_string(),
            fields,
            trace_id: ctx.as_ref().map(|c| c.trace_id.clone()),
            span_id: ctx.as_ref().and_then(|c| c.span_id.clone()),
            device_id: device_id::current(),
        });
        state.queue.enqueue(env); // never blocks (ACR-8)
    }

    pub fn log(&self, level: &str, component: &str, message: &str, fields: Option<Map<String, Value>>) {
        self.emit(level, component, message, fields);
    }

    pub fn trace(&self, component: &str, message: &str, fields: Option<Map<String, Value>>) {
        self.emit("trace", component, message, fields);
    }

    pub fn debug(&self, component: &str, message: &str, fields: Option<Map<String, Value>>) {
        self.emit("debug", component, message, fields);
    }

    pub fn info(&self, component: &str, message: &str, fields: Option<Map<String, Value>>) {
        self.emit("info", component, message, fields);
    }

    pub fn warn(&self, component: &str, message: &str, fields: Option<Map<String, Value>>) {
        self.emit("warn", component, message, fields);
    }

    pub fn error(&self, component: &str, message: &str, fields: Option<Map<String, Value>>) {
        self.emit("error", component, message, fields);
    }

    pub fn fatal(&self, component: &str, message: &str, fields: Option<Map<String, Value>>) {
        self.emit("fatal", component, message, fields);
    }

    /// Run `f` with trace_id/span_id bound for the duration of the call
    /// (thread-local carrier; ACR-3).
    pub fn with_trace<T>(&self, trace_id: &str, span_id: Option<&str>, f: impl FnOnce() -> T) -> T {
        trace_context::with_trace(trace_id, span_id, f)
    }

    /// Child logger with a fixed component name (shares the pipeline state).
    pub fn child(&self, component: &str) -> Logger {
        Logger {
            state: self.state.clone(),
            fixed_component: Some(component.to_string()),
        }
    }

    pub fn set_level(&self, level: &str) {
        if let Some(state) = &self.state {
            let effective = level_gate::resolve_effective(
                std::env::var("KYLIN_LOG_LEVEL").ok().as_deref(),
                Some(level),
            );
            *state.gate.lock().unwrap() = effective;
        }
    }

    /// Flush: wait until the queue is drained and the worker is idle.
    pub fn flush(&self) {
        if let Some(state) = &self.state {
            state.queue.flush();
        }
    }

    pub fn queue_stats(&self) -> QueueStats {
        match &self.state {
            Some(state) => state.queue.stats(),
            None => QueueStats::default(),
        }
    }

    /// Current service name (never `None`; defaults to "unknown").
    pub fn service(&self) -> &str {
        self.state.as_ref().map(|s| s.service.as_str()).unwrap_or("unknown")
    }
}
