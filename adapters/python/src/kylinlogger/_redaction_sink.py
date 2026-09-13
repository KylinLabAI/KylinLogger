"""redaction-sink — delegates masking of the final envelope to KylinMask `logger-v1`,
fail-closed (ACR-5, tech_design §4.1/§5.4/§6.4).

No local deny-list and no raw fallback exist here: the profile (incl.
key_denylist) is read from the KylinMask binary package (`KYLINMASK_DIR` — the
vendored package pulled from KylinArtifacts, or a dev override), and the engine
is KylinMask's own published Python binding
(`<dir>/wrappers/python/kylinmask`), which loads the packaged native lib from
`<dir>/lib/`. `KYLINMASK_JSLITE_DIR` + `KYLINMASK_PROFILE` target the js-lite
engine and are unsupported for Python (skipped).
"""

from __future__ import annotations

import json
import os
import sys
import threading

_PROFILE_NAME = "logger-v1.json"

_MISSING = object()
_engine = _MISSING  # Engine | None, cached once per process (mirrors TS enginePromise)
_engine_lock = threading.Lock()


def _profile_path(base: str) -> str:
    return os.path.join(base, "configs", "profiles", _PROFILE_NAME)


def _ensure_native_lib_env(base: str) -> None:
    """Point KYLINMASK_LIB at the packaged native library under KYLINMASK_DIR.

    Only sets the env when the caller did not: the published binding resolves
    the lib via KYLINMASK_LIB, and the binary package stages it in `lib/`
    (Rust cdylib naming: `lib`-prefixed on Unix, unprefixed on Windows).
    """
    if os.environ.get("KYLINMASK_LIB"):
        return
    if sys.platform == "win32":
        names = ("kylinmask.dll", "libkylinmask.dll")
    elif sys.platform == "darwin":
        names = ("libkylinmask.dylib",)
    else:
        names = ("libkylinmask.so",)
    for name in names:
        candidate = os.path.join(base, "lib", name)
        if os.path.exists(candidate):
            os.environ["KYLINMASK_LIB"] = candidate
            return


def _build_engine():
    base = os.environ.get("KYLINMASK_DIR")
    if not base:
        # KYLINMASK_JSLITE_DIR + KYLINMASK_PROFILE -> js-lite only, unsupported for Python.
        return None
    profile = _profile_path(base)
    if not os.path.isfile(profile):
        return None
    with open(profile, "r", encoding="utf-8") as fh:
        profile_json = fh.read()
    wrapper_dir = os.path.join(base, "wrappers", "python")
    if wrapper_dir not in sys.path:
        sys.path.insert(0, wrapper_dir)
    _ensure_native_lib_env(base)
    import kylinmask  # raises when the native lib is missing

    if not hasattr(kylinmask, "Engine"):
        return None
    return kylinmask.Engine(profile_json)


def _load_engine():
    """Load the KylinMask engine with the logger-v1 profile (once, cached)."""
    global _engine
    if _engine is not _MISSING:
        return _engine
    with _engine_lock:
        if _engine is not _MISSING:
            return _engine
        try:
            _engine = _build_engine()
        except Exception:
            _engine = None
        return _engine


def fail_closed(envelope: dict) -> dict:
    """Fail-closed placeholder: every sensitive surface replaced, never raw (ACR-5/SC8)."""
    fields = {k: "***" for k in (envelope.get("fields") or {})}
    out = dict(envelope)
    out["message"] = "***"
    out["fields"] = fields
    return out


def mask(envelope: dict) -> dict | None:
    """Mask the whole envelope (fixed fields + nested fields) via KylinMask logger-v1.

    Returns None on any engine/parse error — the caller writes the fail-closed
    placeholder, never the raw envelope.
    """
    try:
        engine = _load_engine()
        if engine is None:
            return None
        masked_json = engine.mask_json(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")))
        masked = json.loads(masked_json)
        return masked if isinstance(masked, dict) else None
    except Exception:
        return None
