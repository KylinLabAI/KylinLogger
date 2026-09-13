"""Python conformance runner — shared fixtures & helpers (ta_solution §4/§5).

Both runners read the SAME fixtures/conformance.json (SC8). Every run creates
{system-user-temp}/kylinlogger/<run-id>/ and cleans up in teardown.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

FIXTURES_PATH = Path(__file__).resolve().parent.parent.parent / "fixtures" / "conformance.json"
FIXTURES = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
SERVICE = FIXTURES["service"]

ADAPTER_SRC = Path(__file__).resolve().parent.parent.parent.parent / "adapters" / "python" / "src"
# KylinMask binary package root: CI/local runs get it from tools/build.py
# (env), the fallback is the gitignored vendor cache (`kylinmask-pull`).
KYLINMASK_DIR = os.environ.get(
    "KYLINMASK_DIR",
    str(Path(__file__).resolve().parent.parent.parent.parent / "vendor" / "kylinmask"),
)

# --- environment wiring ----------------------------------------------------
os.environ["KYLINMASK_DIR"] = KYLINMASK_DIR
# KYLINMASK_LIB is resolved by the adapter itself from <KYLINMASK_DIR>/lib/.

if str(ADAPTER_SRC) not in sys.path:
    sys.path.insert(0, str(ADAPTER_SRC))

# load the KylinMask python binding from the published package (vendored)
_km_wrapper = Path(KYLINMASK_DIR) / "wrappers" / "python"
if str(_km_wrapper) not in sys.path:
    sys.path.insert(0, str(_km_wrapper))

_run_counter = [0]


def new_run_workspace() -> Path:
    """Create a fresh run-scoped workspace under {system-user-temp}/kylinlogger/."""
    _run_counter[0] += 1
    run_id = f"run-{int(__import__('time').time() * 1000)}-{os.getpid()}-{_run_counter[0]}"
    root = Path(tempfile.gettempdir()) / "kylinlogger" / run_id
    root.mkdir(parents=True, exist_ok=True)
    return root


def read_all_lines(directory: Path) -> list[dict]:
    """Read all JSON lines from every *.log file under directory (recursive)."""
    lines: list[dict] = []
    if not directory.exists():
        return lines
    for p in directory.rglob("*"):
        if not p.is_file() or not re.search(r"\.log(\.\d+)?$", p.name, re.I):
            continue
        for raw in p.read_text(encoding="utf-8").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                lines.append(json.loads(raw))
            except ValueError:
                continue
    return sorted(lines, key=lambda l: str(l.get("timestamp", "")))


def assert_envelope(actual: dict, expected: dict):
    """Assert an emitted envelope against expected (placeholder-aware)."""
    assert sorted(actual.keys()) == sorted(FIXTURES["envelope_fields"]), "exactly 9 envelope fields"
    for key, exp in expected.items():
        if key == "timestamp" and exp == "<TS>":
            assert re.match(FIXTURES["timestamp_pattern"], str(actual.get(key, ""))), f"timestamp format ({key})"
            continue
        if key == "device_id" and exp == "<DEVICE_ID>":
            assert re.match(FIXTURES["device_id_pattern"], str(actual.get(key, ""))), f"device_id pattern ({key})"
            continue
        assert actual.get(key) == exp, f"envelope field {key}: {actual.get(key)!r} != {exp!r}"


def assert_no_raw(text: str, raw_values: list[str], label: str):
    for raw in raw_values:
        assert str(raw) not in text, f"{label}: raw value leaked -> {str(raw)[:32]!r}"


def capture_stdout(fn):
    """Run fn capturing print() output; returns list of lines."""
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        fn()
    return buf.getvalue().splitlines()
