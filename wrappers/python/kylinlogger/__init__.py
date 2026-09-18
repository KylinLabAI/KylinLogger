"""kylinlogger — thin Python wrapper over the KylinLogger core C ABI.

Per ``kylin-sdk-architecture.md`` §2/§4 this module is **glue only**: it does
"Python type ↔ C ABI type" conversion, handle-lifecycle wrapping, and
error-code → exception mapping. It contains **no business logic** — the single
implementation lives in the Rust core (``core/``) and is reached through
``include/kylinlogger.h``.

The core binary is loaded at runtime (never embedded): the lookup order is
``$KYLINLOGGER_LIB`` → ``$KYLINLOGGER_DIR/lib/<name>`` → the repo build tree
(``core/target/release``) → the system loader path.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

__all__ = ["init", "Logger", "KylinLoggerError", "__version__"]

__version__ = "0.1.0"

_OK = 0


class KylinLoggerError(RuntimeError):
    """Raised when the core returns a non-OK status."""


def _lib_filenames() -> list[str]:
    if sys.platform == "win32":
        return ["kylinlogger.dll"]
    if sys.platform == "darwin":
        return ["libkylinlogger.dylib"]
    return ["libkylinlogger.so"]


def _candidate_paths() -> Iterator[Path]:
    lib = os.environ.get("KYLINLOGGER_LIB")
    if lib:
        yield Path(lib)
    names = _lib_filenames()
    roots: list[Path] = []
    env_dir = os.environ.get("KYLINLOGGER_DIR")
    if env_dir:
        roots.append(Path(env_dir) / "lib")
        roots.append(Path(env_dir))
    # Repo build tree: wrappers/python/kylinlogger/__init__.py -> <repo>
    repo = Path(__file__).resolve().parents[3]
    roots.append(repo / "core" / "target" / "release")
    roots.append(repo / "core" / "target" / "debug")
    roots.append(repo / "dist" / "lib")
    for root in roots:
        for name in names:
            yield root / name


def _load_core() -> ctypes.CDLL:
    tried: list[str] = []
    for path in _candidate_paths():
        tried.append(str(path))
        if path.is_file():
            return ctypes.CDLL(str(path))
    # Last resort: let the OS loader search the standard paths.
    for name in _lib_filenames():
        try:
            return ctypes.CDLL(name)
        except OSError:
            tried.append(name)
    raise KylinLoggerError(
        "KylinLogger core library not found. Set KYLINLOGGER_LIB or "
        "KYLINLOGGER_DIR, or build it with: cargo build --release --manifest-path core/Cargo.toml. "
        f"Tried: {tried}"
    )


_lib = _load_core()

_lib.kylinlogger_version.restype = ctypes.c_char_p
_lib.kylinlogger_propagation_header.restype = ctypes.c_char_p
_lib.kylinlogger_create.restype = ctypes.c_void_p
_lib.kylinlogger_create.argtypes = [ctypes.c_char_p]
_lib.kylinlogger_destroy.restype = None
_lib.kylinlogger_destroy.argtypes = [ctypes.c_void_p]
_lib.kylinlogger_log.restype = ctypes.c_int32
_lib.kylinlogger_log.argtypes = [
    ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
]
_lib.kylinlogger_child.restype = ctypes.c_void_p
_lib.kylinlogger_child.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
_lib.kylinlogger_set_level.restype = ctypes.c_int32
_lib.kylinlogger_set_level.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
_lib.kylinlogger_flush.restype = ctypes.c_int32
_lib.kylinlogger_flush.argtypes = [ctypes.c_void_p]
_lib.kylinlogger_queue_dropped.restype = ctypes.c_uint64
_lib.kylinlogger_queue_dropped.argtypes = [ctypes.c_void_p]
_lib.kylinlogger_trace_push.restype = ctypes.c_int32
_lib.kylinlogger_trace_push.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_lib.kylinlogger_trace_pop.restype = ctypes.c_int32
_lib.kylinlogger_last_error_message.restype = ctypes.c_void_p
_lib.kylinlogger_free_string.restype = None
_lib.kylinlogger_free_string.argtypes = [ctypes.c_void_p]


def _last_error() -> str:
    ptr = _lib.kylinlogger_last_error_message()
    if not ptr:
        return "unknown error"
    try:
        return ctypes.cast(ptr, ctypes.c_char_p).value.decode("utf-8", "replace")
    finally:
        _lib.kylinlogger_free_string(ptr)


def _encode(value: Optional[str]) -> Optional[bytes]:
    if value is None:
        return None
    return value.encode("utf-8")


def _check(rc: int) -> None:
    if rc != _OK:
        raise KylinLoggerError(_last_error())


class Logger:
    """Handle wrapper around the core logger. Owns one C ABI handle."""

    def __init__(self, handle: int) -> None:
        self._handle = handle

    def _log(self, level: str, component: str, message: str, fields: Optional[dict[str, Any]] = None) -> None:
        fields_json = json.dumps(fields) if fields else None
        rc = _lib.kylinlogger_log(
            self._handle, _encode(level), _encode(component), _encode(message), _encode(fields_json)
        )
        _check(rc)

    def log(self, level: str, component: str, message: str, fields: Optional[dict[str, Any]] = None) -> None:
        self._log(level, component, message, fields)

    def trace(self, component: str, message: str, fields: Optional[dict[str, Any]] = None) -> None:
        self._log("trace", component, message, fields)

    def debug(self, component: str, message: str, fields: Optional[dict[str, Any]] = None) -> None:
        self._log("debug", component, message, fields)

    def info(self, component: str, message: str, fields: Optional[dict[str, Any]] = None) -> None:
        self._log("info", component, message, fields)

    def warn(self, component: str, message: str, fields: Optional[dict[str, Any]] = None) -> None:
        self._log("warn", component, message, fields)

    def error(self, component: str, message: str, fields: Optional[dict[str, Any]] = None) -> None:
        self._log("error", component, message, fields)

    def fatal(self, component: str, message: str, fields: Optional[dict[str, Any]] = None) -> None:
        self._log("fatal", component, message, fields)

    def child(self, component: str) -> "Logger":
        handle = _lib.kylinlogger_child(self._handle, _encode(component))
        if not handle:
            raise KylinLoggerError(_last_error())
        return Logger(handle)

    def set_level(self, level: str) -> None:
        _check(_lib.kylinlogger_set_level(self._handle, _encode(level)))

    def flush(self) -> None:
        _check(_lib.kylinlogger_flush(self._handle))

    def queue_dropped(self) -> int:
        return int(_lib.kylinlogger_queue_dropped(self._handle))

    @contextmanager
    def with_trace(self, trace_id: str, span_id: Optional[str] = None) -> Iterator["Logger"]:
        _check(_lib.kylinlogger_trace_push(_encode(trace_id), _encode(span_id)))
        try:
            yield self
        finally:
            _lib.kylinlogger_trace_pop()

    def close(self) -> None:
        if getattr(self, "_handle", None):
            _lib.kylinlogger_destroy(self._handle)
            self._handle = None

    def __del__(self) -> None:  # best-effort; prefer explicit close()/context manager
        try:
            self.close()
        except Exception:
            pass

    def __enter__(self) -> "Logger":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def init(
    service: str,
    level: Optional[str] = None,
    dest: Optional[str] = None,
    log_dir: Optional[str] = None,
    test_mode: Optional[bool] = None,
) -> Logger:
    """Bootstrap the logger. Pure glue over ``kylinlogger_create``."""
    options: dict[str, Any] = {"service": service}
    if level is not None:
        options["level"] = level
    if dest is not None:
        options["dest"] = dest
    if log_dir is not None:
        options["log_dir"] = log_dir
    if test_mode is not None:
        options["test_mode"] = test_mode
    handle = _lib.kylinlogger_create(_encode(json.dumps(options)))
    if not handle:
        raise KylinLoggerError(_last_error())
    return Logger(handle)


def core_version() -> str:
    """Version reported by the loaded core binary."""
    raw = _lib.kylinlogger_version()
    return raw.decode("utf-8") if raw else ""


def propagation_header() -> str:
    """The single-sourced ``X-Trace-Id`` header name."""
    raw = _lib.kylinlogger_propagation_header()
    return raw.decode("utf-8") if raw else ""
