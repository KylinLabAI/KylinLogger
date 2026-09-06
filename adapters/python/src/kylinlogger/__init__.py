"""kylinlogger — Python adapter bootstrap.

One-line adoption (ui_design §5.1): init() returns a Logger whose log
statements are identical to the wrapped native logger's, so existing app
calls keep working unchanged (ACR-9). The pipeline is:

    gate -> envelope -> async-queue -> redaction-sink -> destinations

(tech_design §4.1). Every failure on the log path is fail-closed: a safe
placeholder (`***`) or a drop — never raw sensitive data, never a crash.
"""

from __future__ import annotations

import os

import loguru

from . import _device_id, _level_gate, _path_resolver, _redaction_sink, _trace_context
from ._async_queue import AsyncQueue
from ._destinations import Destinations
from ._envelope import assemble

__all__ = [
    "AsyncQueue",
    "Destinations",
    "Logger",
    "assemble",
    "detect_container",
    "init",
]

# Wrapped native handle (ACR-9). The envelope JSON line is emitted by the
# destinations (byte-exact 9 fields); loguru is used only for bootstrap
# diagnostics and must never reformat the envelope.
_native = loguru.logger.opt(colors=False)


def detect_container() -> bool:
    """Detect container environments (contract §11). Env-driven; overridable."""
    forced = os.environ.get("KYLIN_CONTAINER")
    if forced is not None:
        return forced == "1" or forced.lower() == "true"
    return bool(os.environ.get("KUBERNETES_SERVICE_HOST") or os.environ.get("DOCKER_CONTAINER"))


def _explicit_level(level):
    # The signature default is 'info'; treat it as "not explicitly set" so the
    # env-derived default (KYLIN_ENV) still applies, matching the TS adapter
    # where an omitted level falls through to envDefault().
    if level is None:
        return None
    try:
        lowered = str(level).lower()
    except Exception:
        return level
    return None if lowered == "info" else level


def init(
    service: str = "unknown",
    level: str = "info",
    dest: str | None = None,
    log_dir: str | None = None,
    test_mode: bool = False,
    redact_profile: str = "logger-v1",
) -> "Logger":
    """One-line bootstrap. Returns a Logger wrapping the (internal or provided)
    loguru handle; every existing log statement keeps working unchanged (ACR-9).
    Init failure is non-fatal: the caller gets a degraded Logger that echoes a
    safe fallback line to console (ui_design §5.1).
    """
    service = str(service or "unknown")
    state = None
    try:
        dest_value = dest if dest is not None else os.environ.get("KYLIN_LOG_DEST", "")
        test_mode_value = bool(test_mode)
        container_mode = detect_container()

        destinations = Destinations(
            dest=dest_value,
            service=service,
            log_dir=log_dir if log_dir is not None else os.environ.get("KYLIN_LOG_DIR") or None,
            test_mode=test_mode_value,
            container_mode=container_mode,
        )

        queue = AsyncQueue(_make_sink(destinations))

        # device_id is single-sourced here; loaded eagerly so init stays the
        # only non-lazy consumer (mirrors the TS adapter).
        _device_id.current()

        gate = {
            "effective": _level_gate.resolve_effective(
                os.environ.get("KYLIN_LOG_LEVEL"), _explicit_level(level)
            ),
        }

        def gate_set(new_level):
            gate["effective"] = _level_gate.resolve_effective(
                os.environ.get("KYLIN_LOG_LEVEL"), new_level
            )

        state = {
            "service": service,
            "gate": gate,
            "gate_set": gate_set,
            "queue": queue,
            "destinations": destinations,
            "native": _native,
        }
    except Exception:
        state = None  # degraded init -> safe fallback line; app continues (ACR-9)

    logger = Logger(state, service)
    if state is not None:
        state["native"].info("kylinlogger ready")
    else:
        _native.warning("kylinlogger degraded: init failed")
    return logger


def _make_sink(destinations):
    def drain(envelope):
        masked = _redaction_sink.mask(envelope)
        # Fail-closed: never the raw envelope when masking is unavailable.
        destinations.write(masked if masked is not None else _redaction_sink.fail_closed(envelope))

    return drain


class Logger:
    """Public log surface wrapping the kylinlogger pipeline (ACR-9)."""

    __slots__ = ("_state", "_service", "_component")

    def __init__(self, state, service: str, component: str | None = None):
        self._state = state
        self._service = service
        self._component = component

    def log(self, level, component, message, fields=None):
        self._emit(level, component, message, fields)

    def trace(self, component, message, fields=None):
        self._emit("trace", component, message, fields)

    def debug(self, component, message, fields=None):
        self._emit("debug", component, message, fields)

    def info(self, component, message, fields=None):
        self._emit("info", component, message, fields)

    def warn(self, component, message, fields=None):
        self._emit("warn", component, message, fields)

    def error(self, component, message, fields=None):
        self._emit("error", component, message, fields)

    def fatal(self, component, message, fields=None):
        self._emit("fatal", component, message, fields)

    def with_trace(self, trace_id, span_id, fn):
        return _trace_context.with_trace(trace_id, span_id, fn)

    def child(self, component) -> "Logger":
        return Logger(self._state, self._service, component)

    def set_level(self, level) -> None:
        if self._state is not None:
            self._state["gate_set"](level)

    def flush(self) -> None:
        if self._state is not None:
            self._state["queue"].flush()

    def queue_stats(self) -> dict:
        if self._state is None:
            return {"pending": 0, "dropped": 0, "overflow_count": 0}
        return self._state["queue"].stats()

    def _emit(self, level, component, message, fields=None) -> None:
        if self._state is None:
            return  # degraded: silent-drop (fail-closed, never raw)
        std = _level_gate.map_native(level)
        if not _level_gate.passes(std, self._state["gate"]["effective"]):
            return  # silent drop
        ctx = _trace_context.current()
        env = assemble(
            level=std,
            service=self._service,
            component=(
                self._component
                if self._component is not None
                else (component if component is not None else self._service)
            ),
            message=message,
            fields=fields,
            trace_id=ctx["trace_id"] if ctx else None,
            span_id=ctx["span_id"] if ctx else None,
            device_id=_device_id.current(),
        )
        self._state["queue"].enqueue(env)  # never blocks (ACR-8)
