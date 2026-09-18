//! trace-context — trace_id/span_id binding via thread-local carrier + X-Trace-Id (ACR-3).

use std::cell::RefCell;

/// The single-sourced propagation header name.
pub const PROPAGATION_HEADER: &str = "X-Trace-Id";

/// Current trace context.
#[derive(Debug, Clone)]
pub struct TraceCtx {
    pub trace_id: String,
    pub span_id: Option<String>,
}

thread_local! {
    static CTX: RefCell<Vec<TraceCtx>> = const { RefCell::new(Vec::new()) };
}

/// RAII guard — pops the pushed context on drop, so a panic inside `f`
/// unwinds the stack and still clears the thread-local carrier.
struct TraceGuard;

impl Drop for TraceGuard {
    fn drop(&mut self) {
        CTX.with(|c| {
            c.borrow_mut().pop();
        });
    }
}

/// Run `f` with trace_id/span_id bound for the duration of the call.
/// Thread-local carrier: nested calls stack; propagation across async
/// boundaries is the app's responsibility (same default as `tracing` spans).
pub fn with_trace<T>(trace_id: &str, span_id: Option<&str>, f: impl FnOnce() -> T) -> T {
    push(trace_id, span_id);
    let _guard = TraceGuard;
    f()
}

/// Push a trace context onto the thread-local carrier. This is the FFI-friendly
/// form of [`with_trace`] (the C ABI has no closures): `kylinlogger_trace_push`
/// then `kylinlogger_trace_pop` around the logged block.
pub fn push(trace_id: &str, span_id: Option<&str>) {
    CTX.with(|c| {
        c.borrow_mut().push(TraceCtx {
            trace_id: trace_id.to_string(),
            span_id: span_id.map(|s| s.to_string()),
        });
    });
}

/// Pop the most recent trace context. No-op on an empty carrier.
pub fn pop() {
    CTX.with(|c| {
        c.borrow_mut().pop();
    });
}

/// Current trace context, or None when no context is active.
pub fn current() -> Option<TraceCtx> {
    CTX.with(|c| c.borrow().last().cloned())
}

/// The single-sourced propagation header name.
pub fn propagation_header() -> &'static str {
    PROPAGATION_HEADER
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn binds_inside_and_clears_outside() {
        assert!(current().is_none());
        let tid = "a".repeat(32);
        with_trace(&tid, None, || {
            let c = current().unwrap();
            assert_eq!(c.trace_id, tid);
            assert_eq!(c.span_id, None);
        });
        assert!(current().is_none());
    }

    #[test]
    fn nested_keeps_outer() {
        let tid = "d".repeat(32);
        let span = "b".repeat(16);
        with_trace(&tid, None, || {
            with_trace(&tid, Some(&span), || {
                let c = current().unwrap();
                assert_eq!(c.trace_id, tid);
                assert_eq!(c.span_id.as_deref(), Some(span.as_str()));
            });
        });
    }

    #[test]
    fn push_pop_pair() {
        assert!(current().is_none());
        push("t".repeat(32).as_str(), None);
        assert!(current().is_some());
        pop();
        assert!(current().is_none());
    }
}
