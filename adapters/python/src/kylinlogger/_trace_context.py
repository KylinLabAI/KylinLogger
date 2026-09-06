"""trace-context — trace_id/span_id binding via contextvars + X-Trace-Id (ACR-3, tech_design §3.3/§4.4)."""

from __future__ import annotations

import contextvars
import inspect

PROPAGATION_HEADER = "X-Trace-Id"

_trace_var: contextvars.ContextVar = contextvars.ContextVar("kylinlogger_trace_id", default=None)
_span_var: contextvars.ContextVar = contextvars.ContextVar("kylinlogger_span_id", default=None)


def with_trace(trace_id, span_id, fn):
    """Run fn with trace_id/span_id bound for its whole scope.

    Sync fn: set/reset the context vars around the call. Async fn (coroutine
    function or async generator function): return the wrapped coroutine /
    async generator that binds the vars for the duration of fn. Nested
    with_trace calls keep the parent trace_id. Awaiting the returned coroutine
    executes it in the caller's task context, where the set/reset pattern is
    both correct and leak-free (no cross-task leakage; verified empirically),
    so copy_context() is not required.
    """
    if inspect.iscoroutinefunction(fn):
        return _async_wrap(trace_id, span_id, fn)
    if inspect.isasyncgenfunction(fn):
        return _async_gen_wrap(trace_id, span_id, fn)
    tok_t = _trace_var.set(trace_id)
    tok_s = _span_var.set(span_id)
    try:
        return fn()
    finally:
        _trace_var.reset(tok_t)
        _span_var.reset(tok_s)


async def _async_wrap(trace_id, span_id, fn):
    tok_t = _trace_var.set(trace_id)
    tok_s = _span_var.set(span_id)
    try:
        return await fn()
    finally:
        _trace_var.reset(tok_t)
        _span_var.reset(tok_s)


async def _async_gen_wrap(trace_id, span_id, fn):
    tok_t = _trace_var.set(trace_id)
    tok_s = _span_var.set(span_id)
    try:
        async for item in fn():
            yield item
    finally:
        _trace_var.reset(tok_t)
        _span_var.reset(tok_s)


def current():
    """Current trace context, or None when no context is active."""
    trace_id = _trace_var.get()
    span_id = _span_var.get()
    if trace_id is None and span_id is None:
        return None
    return {"trace_id": trace_id, "span_id": span_id}


def propagation_header() -> str:
    """The single-sourced propagation header name."""
    return PROPAGATION_HEADER
