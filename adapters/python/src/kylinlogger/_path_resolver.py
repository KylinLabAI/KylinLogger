"""path-resolver — unified per-OS log/config dir resolution (contract §12).

No hardcoded literals for OS paths; KYLIN_LOG_DIR / KYLIN_CONFIG_DIR override.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time


def _user_temp() -> str:
    return tempfile.gettempdir()


def _test_mode_run_id() -> str:
    # Deterministic per process lifetime; re-runs get a fresh id.
    if not os.environ.get("KYLIN_TEST_RUN_ID"):
        os.environ["KYLIN_TEST_RUN_ID"] = f"run-{int(time.time() * 1000)}-{os.getpid()}"
    return os.environ["KYLIN_TEST_RUN_ID"]


def default_log_root() -> str:
    """Root directory for all kylinlogger log output."""
    # Test-mode redirect has the highest priority (contract §6.7/SC5):
    # all writes go to a run-scoped temp dir, never a real log dir.
    if os.environ.get("KYLIN_TEST_MODE") == "1":
        return os.path.join(_user_temp(), "kylinlogger", _test_mode_run_id())
    log_dir = os.environ.get("KYLIN_LOG_DIR")
    if log_dir:
        return log_dir
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "kylinlogger", "logs")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Logs", "kylinlogger")
    return os.path.join(os.path.expanduser("~"), ".kylinlogger", "logs")


def log_dir(service: str) -> str:
    """Per-service log directory."""
    return os.path.join(default_log_root(), service)


def config_dir() -> str:
    """Config directory (device_id persistence, etc.)."""
    cfg = os.environ.get("KYLIN_CONFIG_DIR")
    if cfg:
        return cfg
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "kylinlogger", "config")
    return os.path.join(os.path.expanduser("~"), ".kylinlogger")


def ensure_dir(dir_path: str) -> None:
    """Ensure a directory exists (best-effort; never throws to the caller)."""
    try:
        os.makedirs(dir_path, exist_ok=True)
    except Exception:
        pass  # ignore — destinations fall back to console
