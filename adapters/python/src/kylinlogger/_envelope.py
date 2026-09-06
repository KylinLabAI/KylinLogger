"""envelope — assembles the 9-field mandatory JSON envelope (ACR-1, tech_design §2.1).

Pure transform; never throws.
"""

from __future__ import annotations

from datetime import datetime, timezone


def _now_iso() -> str:
    """ISO-8601 UTC with milliseconds, e.g. 2026-09-06T12:00:00.123Z."""
    now = datetime.now(timezone.utc)
    return f"{now:%Y-%m-%dT%H:%M:%S}.{now.microsecond // 1000:03d}Z"


def _safe_str(value, default: str = "") -> str:
    try:
        return str(value)
    except Exception:
        return default


def assemble(
    level,
    component,
    message,
    fields=None,
    trace_id=None,
    span_id=None,
    device_id="",
    service="unknown",
) -> dict:
    """Build the mandatory 9-field envelope. Never throws."""
    try:
        if not isinstance(fields, dict):
            fields = {}
        return {
            "timestamp": _now_iso(),
            "level": _safe_str(level or "info").upper(),
            "service": _safe_str(service) or "unknown",
            "trace_id": trace_id,
            "span_id": span_id,
            "device_id": _safe_str(device_id or ""),
            "logger": _safe_str(component or service or ""),
            "message": "" if message is None else _safe_str(message),
            "fields": fields,
        }
    except Exception:
        return {
            "timestamp": _now_iso(),
            "level": "INFO",
            "service": _safe_str(service) or "unknown",
            "trace_id": None,
            "span_id": None,
            "device_id": "",
            "logger": _safe_str(component or service or ""),
            "message": "" if message is None else _safe_str(message),
            "fields": {},
        }
