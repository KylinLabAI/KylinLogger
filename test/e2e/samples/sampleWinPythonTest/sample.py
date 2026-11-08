#!/usr/bin/env python3
"""sampleWinPythonTest — E2E sample for the Python wrapper (plan §3.3).

Asserts on output only; all behavior comes from the single Rust core loaded
through KYLINLOGGER_DIR / KYLINLOGGER_LIB. Emits one result JSON per case.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "wrappers" / "python"))

import kylinlogger as kl  # noqa: E402

SERVICE = "conformance-svc"
TRACE_ID = "0123456789abcdef0123456789abcdef"
TRACE_A = "1" * 32
TRACE_B = "2" * 32
CHILD_SPAN = "bbbbbbbbbbbbbbbb"
FIELDS = ["timestamp", "level", "service", "trace_id", "span_id", "device_id", "logger", "message", "fields"]
LEVELS = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"]
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
DID_RE = re.compile(r"^[0-9a-f]{16}$")
RAW_VALUES = [
    "hunter2", "ghp_abc123def456", "s3cr3t-value", "session=abc123",
    "11010519900307123X", "13812345678", "alice@example.com",
    "sk-live-9f8e7d6c", "nested-token-xyz", "nested-key-123",
    "eyJhbGciOiJIUzI1NiJ9",
]
RED_FIELDS = {
    "password": "hunter2", "token": "ghp_abc123def456",
    "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig", "secret": "s3cr3t-value",
    "cookie": "session=abc123; theme=dark", "id_card": "11010519900307123X",
    "phone": "13812345678", "email": "alice@example.com", "api_key": "sk-live-9f8e7d6c",
    "user": {"name": "alice", "token": "nested-token-xyz", "meta": {"api_key": "nested-key-123"}},
    "ok": 42,
}

PLATFORM = os.environ.get("KYLIN_E2E_PLATFORM", "win-x64")
RUN_DIR = Path(os.environ.get("KYLIN_E2E_RUN_DIR") or tempfile.mkdtemp(prefix="kylinlogger-e2e-python-"))
SPECIAL = {"XL-ROT-02", "XL-TST-01", "XL-BST-01", "XL-RED-03"}


def emit(case: str, status: str, detail: str, evidence=None) -> None:
    payload = {"case": case, "lang": "python", "platform": PLATFORM,
               "status": status, "detail": detail}
    if evidence is not None:
        payload["evidence"] = evidence
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def new_dir(name: str) -> Path:
    path = RUN_DIR / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_lines(directory: Path) -> list[dict]:
    lines = []
    for path in sorted(Path(directory).rglob("*.log*")):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                lines.append(json.loads(line))
    return lines


def find_line(lines: list[dict], message: str) -> dict | None:
    return next((line for line in lines if line.get("message") == message), None)


_MASK_AVAILABLE: bool | None = None


def mask_available() -> bool:
    """Probe once: with the engine absent the core fail-closes message and fields."""
    global _MASK_AVAILABLE
    if _MASK_AVAILABLE is None:
        directory = new_dir("probe")
        logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
        logger.info("app", "probe", {"ok": 42})
        logger.flush()
        logger.close()
        lines = read_lines(directory)
        line = lines[0] if lines else {}
        _MASK_AVAILABLE = (line.get("message") != "***"
                           and line.get("fields", {}).get("ok") == 42)
    return _MASK_AVAILABLE


def check_envelope(line: dict) -> str | None:
    if set(line) != set(FIELDS):
        return f"envelope keys {sorted(line)}"
    if line["timestamp"] and not TS_RE.match(line["timestamp"]):
        return f"bad timestamp {line['timestamp']}"
    if not DID_RE.match(str(line["device_id"])):
        return f"bad device_id {line['device_id']}"
    return None


def case_core_01() -> tuple[str, str, object]:
    version = kl.core_version()
    header = kl.propagation_header()
    ok = bool(version) and re.fullmatch(r"0\.1\.0", version) and header == "X-Trace-Id"
    return ("PASS" if ok else "FAIL", f"version={version} header={header}", None)


def case_env_01() -> tuple[str, str, object]:
    if not mask_available():
        return ("SKIP", "KylinMask package unavailable: fail-closed masks message/fields "
                          "(golden envelope cannot be validated)", None)
    directory = new_dir("env01")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    logger.info("app", "user updated")
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    if not lines:
        return ("FAIL", "no log line", None)
    line = lines[0]
    error = check_envelope(line)
    if error:
        return ("FAIL", error, None)
    ok = (line["level"] == "INFO" and line["service"] == SERVICE and line["logger"] == "app"
          and line["trace_id"] is None and line["span_id"] is None and line["fields"] == {})
    return ("PASS" if ok else "FAIL", "9-field envelope", line)


def case_env_02() -> tuple[str, str, object]:
    if not mask_available():
        return ("SKIP", "KylinMask package unavailable: fail-closed masks nested fields", None)
    directory = new_dir("env02")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    logger.warn("svc", "slow response", {"latency_ms": 1200, "nested": {"region": "cn-east", "attempts": 3}})
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    line = lines[0] if lines else {}
    ok = (line.get("level") == "WARN"
          and line.get("fields") == {"latency_ms": 1200, "nested": {"region": "cn-east", "attempts": 3}})
    return ("PASS" if ok else "FAIL", "nested fields preserved", line if lines else None)


def case_lvl_01() -> tuple[str, str, object]:
    directory = new_dir("lvl01")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    logger.debug("app", "debug line")
    logger.info("app", "info line")
    logger.warn("app", "warn line")
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    levels = [line["level"] for line in lines]
    ok = levels == ["INFO", "WARN"] and "DEBUG" not in levels
    return ("PASS" if ok else "FAIL", f"levels={levels}", lines)


def case_lvl_02() -> tuple[str, str, object]:
    directory = new_dir("lvl02")
    logger = kl.init(service=SERVICE, level="warn", dest="file", log_dir=str(directory))
    logger.set_level("debug")
    logger.debug("app", "now emitted")
    logger.trace("app", "still dropped")
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    levels = [line["level"] for line in lines]
    ok = "DEBUG" in levels and "TRACE" not in levels
    return ("PASS" if ok else "FAIL", f"levels={levels}", None)


def case_lvl_03() -> tuple[str, str, object]:
    directory = new_dir("lvl03")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    error = None
    try:
        logger.log("verbose", "app", "x")          # mapped to DEBUG, dropped at info
        logger.set_level("debug")                   # make the mapped level observable
        logger.log("verbose", "app", "mapped")
    except Exception as exc:  # the wrapper maps rc -1 to an exception
        error = str(exc)
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    levels = [line["level"] for line in lines]
    ok = error is not None or levels == ["DEBUG"]
    detail = f"rejected: {error}" if error else f"mapped levels={levels}"
    return ("PASS" if ok else "FAIL", detail, levels)


def case_trc_01() -> tuple[str, str, object]:
    directory = new_dir("trc01")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    with logger.with_trace(TRACE_ID, None):
        logger.info("app", "inside")
    logger.info("app", "outside")
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    # Match by emission order, not message text (fail-closed may mask messages).
    inside, outside = (lines[0], lines[1]) if len(lines) >= 2 else ({}, {})
    ok = (inside.get("trace_id") == TRACE_ID and inside.get("span_id") is None
          and outside.get("trace_id") is None and outside.get("span_id") is None)
    return ("PASS" if ok else "FAIL", "trace push/pop balanced", None)


def case_trc_02() -> tuple[str, str, object]:
    directory = new_dir("trc02")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    with logger.with_trace(TRACE_ID, None):
        logger.info("app", "outer-before")
        with logger.with_trace(TRACE_ID, CHILD_SPAN):
            logger.info("app", "inner")
        logger.info("app", "outer-after")
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    before, inner, after = (lines + [{}, {}, {}])[:3] if len(lines) >= 3 else ({}, {}, {})
    ok = (inner.get("span_id") == CHILD_SPAN and before.get("span_id") is None
          and after.get("span_id") is None
          and all(line.get("trace_id") == TRACE_ID for line in (before, inner, after)))
    return ("PASS" if ok else "FAIL", "nested span keeps parent trace", None)


def case_trc_03() -> tuple[str, str, object]:
    directory = new_dir("trc03")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    gate = threading.Barrier(2)
    errors: list[str] = []

    def worker(trace: str, component: str) -> None:
        try:
            with logger.with_trace(trace, None):
                gate.wait(timeout=10)          # both threads are inside their trace
                logger.info(component, "inside")
                gate.wait(timeout=10)          # both logged before either pops
            logger.info(component, "outside")
        except Exception as exc:  # any wrapper/core failure is a case failure, not a pass
            errors.append(str(exc))

    threads = [threading.Thread(target=worker, args=(TRACE_A, "trc3-a")),
               threading.Thread(target=worker, args=(TRACE_B, "trc3-b"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    ok = not errors and len(lines) == 4
    for component, trace, other in (("trc3-a", TRACE_A, TRACE_B), ("trc3-b", TRACE_B, TRACE_A)):
        group = [line for line in lines if line.get("logger") == component]
        ok = ok and len(group) == 2
        if len(group) == 2:
            inside, outside = group
            ok = (ok and inside.get("trace_id") == trace and inside.get("span_id") is None
                  and outside.get("trace_id") is None and outside.get("span_id") is None
                  and all(line.get("trace_id") != other for line in group))
    detail = f"threads=2 lines={len(lines)} isolated={ok}" + (f" errors={errors}" if errors else "")
    return ("PASS" if ok else "FAIL", detail, None)


def case_dev_01() -> tuple[str, str, object]:
    directory = new_dir("dev01")
    logger = kl.init(service=SERVICE, dest="file", log_dir=str(directory))
    logger.info("app", "device line")
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    line = lines[0] if lines else {}
    ok = bool(DID_RE.match(str(line.get("device_id"))))
    return ("PASS" if ok else "FAIL", "16-hex device_id", {"device_id": line.get("device_id")})


def case_dev_02() -> tuple[str, str, object]:
    hostname = socket.gethostname()
    if not hostname or len(hostname) < 3:
        return ("SKIP", "hostname unavailable on this host", None)
    directory = new_dir("dev02")
    logger = kl.init(service=SERVICE, dest="file", log_dir=str(directory))
    logger.info("app", "identity check")
    logger.flush()
    logger.close()
    text = "\n".join(path.read_text(encoding="utf-8")
                     for path in Path(directory).rglob("*.log*") if path.is_file())
    ok = hostname.lower() not in text.lower()
    return ("PASS" if ok else "FAIL", f"raw hostname absent from {len(text)} bytes", None)


def case_red_01() -> tuple[str, str, object]:
    directory = new_dir("red01")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    logger.info("app", "login failed", dict(RED_FIELDS))
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    text = "\n".join(path.read_text(encoding="utf-8")
                     for path in Path(directory).rglob("*.log*") if path.is_file())
    if not lines:
        return ("FAIL", "no log line", None)
    fields = lines[0].get("fields", {})
    if fields.get("ok") != 42:
        return ("SKIP", "KylinMask engine absent: fail-closed masks every field", None)
    masked_ok = all(fields.get(key) == "***" for key in
                    ("password", "token", "authorization", "secret", "cookie",
                     "id_card", "phone", "email", "api_key"))
    nested_ok = (fields.get("user", {}).get("token") == "***"
                 and fields.get("user", {}).get("meta", {}).get("api_key") == "***")
    leak = [raw for raw in RAW_VALUES if raw in text]
    ok = masked_ok and nested_ok and fields.get("user", {}).get("name") == "alice" and not leak
    return ("PASS" if ok else "FAIL", f"masked=9 nested=2 leak={leak}", lines[0])


def case_red_02() -> tuple[str, str, object]:
    directory = new_dir("red02")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    logger.error("gateway", "auth rejected",
                 {"token": "tok_12345", "request": {"authorization": "Basic dXNlcjpwYXNz"},
                  "ok": 42})
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    # RED-02 has the same KylinMask precondition as RED-01 (plan §4.2).
    if not lines or lines[0].get("fields", {}).get("ok") != 42:
        return ("SKIP", "KylinMask package unavailable: fail-closed masks every field", None)
    text = "\n".join(path.read_text(encoding="utf-8")
                     for path in Path(directory).rglob("*.log*") if path.is_file())
    leak = [raw for raw in ("tok_12345", "Basic dXNlcjpwYXNz", "dXNlcjpwYXNz") if raw in text]
    return ("PASS" if not leak else "FAIL", f"no-leak/no-loop leak={leak}", None)


def case_red_03() -> tuple[str, str, object]:
    directory = new_dir("red03")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    logger.info("app", "masking engine unavailable", {"token": "raw-secret-xyz"})
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    text = "\n".join(path.read_text(encoding="utf-8")
                     for path in Path(directory).rglob("*.log*") if path.is_file())
    ok = "raw-secret-xyz" not in text
    return ("PASS" if ok else "FAIL", "fail-closed (no raw value)", lines[0] if lines else None)


def case_que_01() -> tuple[str, str, object]:
    directory = new_dir("que01")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    burst = 5000
    started = time.monotonic()
    for index in range(burst):
        logger.info("app", f"burst {index}")
    elapsed = time.monotonic() - started
    logger.flush()
    dropped = logger.queue_dropped()
    logger.close()
    lines = read_lines(directory)
    ok = dropped > 0 and elapsed < 10 and len(lines) > 0
    return ("PASS" if ok else "FAIL", f"dropped={dropped} in {elapsed:.3f}s lines={len(lines)}", None)


def case_que_02() -> tuple[str, str, object]:
    directory = new_dir("que02")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    for index in range(25):
        logger.info("app", f"queued {index}")
    logger.flush()
    logger.close()
    lines = read_lines(directory)
    # Count-based: fail-closed may mask the message text, the count must not drop.
    ok = len(lines) == 25
    return ("PASS" if ok else "FAIL", f"drained {len(lines)}/25", None)


def case_rot_01() -> tuple[str, str, object]:
    directory = new_dir("rot01")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    for index in range(3):
        logger.info("app", f"rotate {index}")
    logger.flush()
    logger.close()
    files = [path.name for path in Path(directory).rglob("*") if path.is_file()]
    pattern = re.compile(rf"^{re.escape(SERVICE)}-\d{{4}}-\d{{2}}-\d{{2}}\.log(\.\d+)?$")
    ok = all(pattern.match(name) for name in files) and len(files) <= 20 and bool(files)
    return ("PASS" if ok else "FAIL", f"files={files}", None)


def case_rot_02() -> tuple[str, str, object]:
    root = Path(os.environ.get("KYLIN_LOG_DIR", ""))
    logger = kl.init(service=SERVICE, level="info", dest="file")
    logger.info("app", "custom dir")
    logger.flush()
    logger.close()
    files = [path for path in root.rglob("*.log*") if path.is_file()]
    ok = bool(files) and all(root in path.parents or path == root for path in files)
    return ("PASS" if ok else "FAIL", f"KYLIN_LOG_DIR files={len(files)}", None)


def case_tst_01() -> tuple[str, str, object]:
    explicit = new_dir("tst01-explicit")
    run_id = os.environ.get("KYLIN_TEST_RUN_ID", "e2e-python")
    test_root = Path(tempfile.gettempdir(), "kylinlogger", run_id)
    # Only this sample's own run-id subtree counts: a shared temp root would let
    # another sample's earlier output satisfy the assertion.
    shutil.rmtree(test_root, ignore_errors=True)
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(explicit))
    logger.info("app", "test mode line")
    logger.flush()
    logger.close()
    redirected = [path for path in test_root.rglob("*.log*") if path.is_file()]
    real_files = [path for path in explicit.rglob("*.log*") if path.is_file()]
    ok = bool(redirected) and not real_files
    return ("PASS" if ok else "FAIL",
            f"redirected={len(redirected)} explicit_files={len(real_files)}", None)


def case_bst_01() -> tuple[str, str, object]:
    root = Path(os.environ.get("KYLIN_LOG_DIR", ""))
    logger = kl.init(service=SERVICE)
    logger.info("app", "bootstrap info")
    logger.error("app", "boom", {"code": 500})
    logger.flush()
    logger.close()
    lines = read_lines(root)
    ok = len(lines) >= 2 and all(set(line) == set(FIELDS) for line in lines)
    levels = [line.get("level") for line in lines]
    return ("PASS" if ok else "FAIL", f"defaults levels={levels}", None)


def case_err_01() -> tuple[str, str, object]:
    directory = new_dir("err01")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    error = None
    try:
        logger.set_level("nonsense")
    except Exception as exc:
        error = str(exc)
    logger.close()
    # level_gate::map_native maps unknown strings to INFO, so no error is surfaced;
    # the wrapper also does not expose a NULL-handle path. Record the gap, not a PASS.
    return ("SKIP", "core maps unknown level via map_native(INFO); NULL handle not exposed "
                    "by the wrapper — error contract not implementable against v0.1.0", None)


def case_life_01() -> tuple[str, str, object]:
    directory = new_dir("life01")
    logger = kl.init(service=SERVICE, level="info", dest="file", log_dir=str(directory))
    child = logger.child("scoped")
    child.info("scoped", "child line")
    child.close()
    logger.flush()
    logger.close()
    return ("PASS", "child then parent destroyed; destroy(NULL) not exposed (undefined by contract)", None)


CASES = {
    "XL-CORE-01": case_core_01,
    "XL-ENV-01": case_env_01,
    "XL-ENV-02": case_env_02,
    "XL-LVL-01": case_lvl_01,
    "XL-LVL-02": case_lvl_02,
    "XL-LVL-03": case_lvl_03,
    "XL-TRC-01": case_trc_01,
    "XL-TRC-02": case_trc_02,
    "XL-TRC-03": case_trc_03,
    "XL-DEV-01": case_dev_01,
    "XL-DEV-02": case_dev_02,
    "XL-RED-01": case_red_01,
    "XL-RED-02": case_red_02,
    "XL-RED-03": case_red_03,
    "XL-QUE-01": case_que_01,
    "XL-QUE-02": case_que_02,
    "XL-ROT-01": case_rot_01,
    "XL-ROT-02": case_rot_02,
    "XL-TST-01": case_tst_01,
    "XL-BST-01": case_bst_01,
    "XL-ERR-01": case_err_01,
    "XL-LIFE-01": case_life_01,
}


def main(argv: list[str]) -> int:
    requested = None
    if "--cases" in argv:
        requested = set(argv[argv.index("--cases") + 1].split(","))
    if not requested:
        try:
            shutil.rmtree(Path(tempfile.gettempdir(), "kylinlogger", "e2e-python"), ignore_errors=True)
        except OSError:
            pass
    for case, function in CASES.items():
        if requested is not None and case not in requested:
            continue
        if requested is None and case in SPECIAL:
            emit(case, "SKIP", "runs in its dedicated pass")
            continue
        try:
            status, detail, evidence = function()
        except Exception as exc:  # a sample crash is a case failure, never a silent pass
            status, detail, evidence = "FAIL", f"{type(exc).__name__}: {exc}", None
        emit(case, status, detail, evidence)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
