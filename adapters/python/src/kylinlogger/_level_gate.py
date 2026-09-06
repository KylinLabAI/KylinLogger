"""level-gate — six-tier severity vocabulary + per-environment gates (ACR-2, tech_design §2.3)."""

from __future__ import annotations

import os
import re

LEVELS = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"]

_RANK: dict[str, int] = {"TRACE": 0, "DEBUG": 1, "INFO": 2, "WARN": 3, "ERROR": 4, "FATAL": 5}


def map_native(level) -> str:
    """Map a native logger level to the nearest six-tier level; never invents a new tier."""
    upper = str(level or "").upper()
    if upper in _RANK:
        return upper
    text = str(level or "")
    if re.search(r"TRACE", text, re.IGNORECASE):
        return "TRACE"
    if re.search(r"DEBUG|DBG|VERBOSE", text, re.IGNORECASE):
        return "DEBUG"
    if re.search(r"INFO|NOTICE", text, re.IGNORECASE):
        return "INFO"
    if re.search(r"WARN", text, re.IGNORECASE):
        return "WARN"
    if re.search(r"ERROR|ERR", text, re.IGNORECASE):
        return "ERROR"
    if re.search(r"FATAL|CRIT", text, re.IGNORECASE):
        return "FATAL"
    return "INFO"


def passes(level: str, effective: str) -> bool:
    """Level gate: does `level` pass the effective gate?"""
    return _RANK.get(level, 2) >= _RANK.get(effective, 2)


def env_default(env: str | None) -> str:
    """Per-environment default gate (dev=TRACE, test=DEBUG, prod=INFO)."""
    e = str(env or "").lower()
    if e == "dev" or e == "development":
        return "TRACE"
    if e == "test":
        return "DEBUG"
    return "INFO"


def resolve_effective(env_level: str | None, explicit: str | None) -> str:
    """Resolve effective gate: env > explicit > env-derived default."""
    if env_level and str(env_level).strip() != "":
        return map_native(env_level)
    if explicit:
        return map_native(explicit)
    return env_default(os.environ.get("KYLIN_ENV"))


def rank(level: str) -> int:
    return _RANK.get(level, 2)
