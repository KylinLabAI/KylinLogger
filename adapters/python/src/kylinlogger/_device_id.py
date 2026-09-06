"""device-id — SHA-256(stable id)[:16], persisted (ACR-4, tech_design §2.2).

Raw stable id is never stored or logged; only the 16-hex digest is persisted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket

from . import _path_resolver

_cached: str | None = None
_persisted_source = "env-or-hostname"


def stable_source() -> str:
    """Stable per-device source, in priority order (env override -> hostname fallback)."""
    for key in ("KYLIN_STABLE_ID", "DEVICE_ID_SOURCE"):
        value = os.environ.get(key)
        if value and value.strip() != "":
            return value.strip()
    return socket.gethostname() or "unknown-device"


def hash16(input_str: str) -> str:
    """SHA-256(stable_id)[:16] — hex digest, never reversible."""
    return hashlib.sha256(input_str.encode("utf-8")).hexdigest()[:16]


def _id_file() -> str:
    return os.path.join(_path_resolver.config_dir(), "device_id.json")


def load_or_create() -> str:
    """Load the persisted device_id, or create + persist a new one. Idempotent."""
    global _cached, _persisted_source
    if _cached:
        return _cached
    file_path = _id_file()
    try:
        if os.path.exists(file_path):
            with open(file_path, "r", encoding="utf-8") as fh:
                parsed = json.load(fh)
            if (
                isinstance(parsed, dict)
                and isinstance(parsed.get("device_id"), str)
                and re.fullmatch(r"[0-9a-f]{16}", parsed["device_id"])
            ):
                _cached = parsed["device_id"]
                if isinstance(parsed.get("source"), str):
                    _persisted_source = parsed["source"]
                return _cached
    except Exception:
        pass  # corrupted store -> regenerate below
    device_id = hash16(stable_source())
    try:
        _path_resolver.ensure_dir(os.path.dirname(file_path))
        with open(file_path, "w", encoding="utf-8") as fh:
            json.dump({"device_id": device_id, "source": _persisted_source}, fh)
    except Exception:
        pass  # persistence failure -> in-memory fallback, non-fatal
    _cached = device_id
    return _cached


def current() -> str:
    """In-memory current value; loads if not yet loaded."""
    return _cached if _cached is not None else load_or_create()
