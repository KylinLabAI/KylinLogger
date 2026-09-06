"""Python conformance suite — every E2E-* case from ta_plan.md, run against the
Python adapter in a real runtime with the real KylinMask native engine (SC8).

Mirror of test/runners/ts/conformance.test.mjs. Both runners consume the SAME
fixtures/conformance.json byte-identically. Stage I -> J gate: all cases green.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import pytest

from conftest import (
    ADAPTER_SRC,
    FIXTURES,
    KYLINMASK_DIR,
    SERVICE,
    assert_envelope,
    assert_no_raw,
    capture_stdout,
    new_run_workspace,
    read_all_lines,
)

# adapter internals used by a few cases (level-gate / trace-context mapping)
from kylinlogger import _level_gate, _trace_context  # noqa: E402

_workspaces: list[Path] = []


@pytest.fixture(autouse=True)
def _cleanup_workspaces():
    _workspaces.clear()
    yield
    import shutil

    for ws in _workspaces:
        shutil.rmtree(ws, ignore_errors=True)


def workspace(monkeypatch) -> Path:
    ws = new_run_workspace()
    _workspaces.append(ws)
    monkeypatch.setenv("KYLIN_CONFIG_DIR", str(ws / "config"))
    monkeypatch.setenv("KYLIN_TEST_MODE", "0")
    return ws


def with_env(monkeypatch, env: dict, fn):
    for k, v in env.items():
        if v is None or v == "":
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, str(v))
    return fn()


def parse_envelope_line(line: str):
    try:
        return json.loads(line)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# E1 envelope (ACR-1)
# ---------------------------------------------------------------------------

def test_env1_core_log_one_line_exact_9_envelope_fields(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["envelope"][0]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    logger.info(c["component"], c["message"], fields=c["fields"])
    logger.flush()
    lines = read_all_lines(ws)
    assert len(lines) == 1, "one envelope line"
    assert_envelope(lines[0], c["expected"])


def test_env2_full_log_with_fields_nested_preserved(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["envelope"][1]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    logger.warn(c["component"], c["message"], fields=c["fields"])
    logger.flush()
    lines = read_all_lines(ws)
    assert len(lines) == 1
    assert_envelope(lines[0], c["expected"])
    assert lines[0]["fields"]["nested"] == {"region": "cn-east", "attempts": 3}
    assert re.match(FIXTURES["timestamp_pattern"], str(lines[0]["timestamp"]))


# ---------------------------------------------------------------------------
# E2 level gates (ACR-2)
# ---------------------------------------------------------------------------

def test_lvl1_core_prod_gate_debug_dropped_info_warn_emitted(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["level-gate"][0]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    for call in c["calls"]:
        logger.log(call["level"], call["component"], call["message"])
    logger.flush()
    lines = read_all_lines(ws)
    for call in c["calls"]:
        present = any(l.get("message") == call["message"] for l in lines)
        assert present == call["emitted"], f"{call['level']} '{call['message']}' emitted={call['emitted']}"


def test_lvl2_full_runtime_set_level_debug_now_emitted(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["level-gate"][1]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, level="warn", dest="file", log_dir=str(ws), test_mode=False)
    logger.debug(c["calls"][0]["component"], c["calls"][0]["message"])
    logger.flush()
    assert len(read_all_lines(ws)) == 0, "debug dropped under warn gate"
    logger.set_level("debug")
    logger.debug(c["calls"][0]["component"], c["calls"][0]["message"])
    logger.trace(c["calls"][1]["component"], c["calls"][1]["message"])
    logger.flush()
    lines = read_all_lines(ws)
    assert any(l.get("message") == c["calls"][0]["message"] for l in lines), "debug emitted after set_level"
    assert not any(l.get("message") == c["calls"][1]["message"] for l in lines), "trace still dropped"


def test_lvl3_full_unknown_native_level_maps_to_six_tier(monkeypatch):
    c = FIXTURES["cases"]["level-gate"][2]
    mapped = _level_gate.map_native(c["unknown_level"])
    assert mapped == c["expect_maps_to"]
    assert mapped in FIXTURES["envelope_levels"], "no invented level"


# ---------------------------------------------------------------------------
# E3 trace context (ACR-3)
# ---------------------------------------------------------------------------

def test_trc1_core_with_trace_binds_inside_null_outside(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["trace-context"][0]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    tid = "a" * 32
    logger.with_trace(tid, None, lambda: logger.info("app", "inside"))
    logger.info("app", "outside")
    logger.flush()
    lines = read_all_lines(ws)
    inside = next((l for l in lines if l.get("message") == "inside"), None)
    outside = next((l for l in lines if l.get("message") == "outside"), None)
    assert inside is not None, "inside line present"
    assert outside is not None, "outside line present"
    assert inside["trace_id"] == tid
    assert inside["span_id"] is None
    assert outside["trace_id"] is None
    assert outside["span_id"] is None


def test_trc2_full_client_server_propagation_header(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    assert _trace_context.propagation_header() == "X-Trace-Id", "single-sourced header name"
    tid = "b" * 32
    logger.with_trace(tid, "c" * 16, lambda: logger.info("server", "handled request"))
    logger.flush()
    line = next((l for l in read_all_lines(ws) if l.get("message") == "handled request"), None)
    assert line is not None, "server line present"
    assert line["trace_id"] == tid
    assert line["span_id"] == "c" * 16


def test_trc3_full_nested_with_trace_in_async_child_keeps_parent(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["trace-context"][1]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    tid = "d" * 32

    async def scenario():
        async def outer():
            await asyncio.sleep(0.005)

            async def inner():
                await asyncio.sleep(0.005)
                logger.info("app", "nested")

            await logger.with_trace(tid, c["child_span_id"], inner)

        await logger.with_trace(tid, None, outer)

    asyncio.run(scenario())
    logger.flush()
    line = next((l for l in read_all_lines(ws) if l.get("message") == "nested"), None)
    assert line is not None, "nested line present"
    assert line["trace_id"] == tid
    assert line["span_id"] == c["child_span_id"]


# ---------------------------------------------------------------------------
# E4 device id (ACR-4)
# ---------------------------------------------------------------------------

def test_dev1_core_device_id_16hex_stable_across_processes(monkeypatch):
    ws = workspace(monkeypatch)
    config_dir = ws / "config"
    script = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {str(ADAPTER_SRC)!r})
        from kylinlogger import init
        from kylinlogger import _device_id
        init(service={SERVICE!r}, dest="console", test_mode=False)
        import sys as _s
        _s.stdout.write("DEVICE:" + _device_id.current())
        """
    )
    env = dict(os.environ)
    env["KYLIN_CONFIG_DIR"] = str(config_dir)
    env["KYLIN_TEST_MODE"] = "0"
    r1 = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert r1.returncode == 0, r1.stderr
    m1 = re.search(r"DEVICE:([0-9a-f]{16})", r1.stdout)
    assert m1, f"device id printed: {r1.stdout!r}"
    r2 = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert r2.returncode == 0, r2.stderr
    m2 = re.search(r"DEVICE:([0-9a-f]{16})", r2.stdout)
    assert m2, f"device id printed: {r2.stdout!r}"
    assert re.match(FIXTURES["device_id_pattern"], m1.group(1))
    assert m2.group(1) == m1.group(1), "same persisted device_id across processes"


def test_dev2_full_device_id_never_readable_machine_info(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    logger.info("app", "hello")
    logger.flush()
    line = read_all_lines(ws)[0]
    assert re.match(FIXTURES["device_id_pattern"], str(line["device_id"]))
    assert_no_raw(json.dumps(line), [socket.gethostname()], "device-id")


# ---------------------------------------------------------------------------
# E5 redaction (ACR-5)
# ---------------------------------------------------------------------------

def test_red1_core_pii_fields_nested_only_stars_never_raw(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["redaction"][0]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    logger.info(c["component"], c["message"], fields=c["fields"])
    logger.flush()
    lines = read_all_lines(ws)
    assert len(lines) == 1
    assert_envelope(lines[0], c["expected"])
    assert_no_raw(json.dumps(lines[0]), c["forbidden_raw_values"], "redaction")


def test_red2_core_no_leak_no_loop(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["redaction"][1]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    logger.error(c["component"], c["message"], fields=c["fields"])
    logger.flush()
    text = "\n".join(json.dumps(l) for l in read_all_lines(ws))
    assert_no_raw(text, c["forbidden_raw_values"], "no-leak")


def test_red3_full_fail_closed_engine_unavailable_never_raw(monkeypatch):
    """Masking engine unavailable -> '***' or drop; never raw (subprocess, fresh engine)."""
    c = FIXTURES["cases"]["redaction"][2]
    ws = workspace(monkeypatch)
    script = textwrap.dedent(
        f"""
        import glob, json, os, sys
        sys.path.insert(0, {str(ADAPTER_SRC)!r})
        from kylinlogger import init
        ws = {str(ws)!r}
        os.makedirs(ws, exist_ok=True)
        logger = init(service={SERVICE!r}, dest="file", log_dir=ws, test_mode=False)
        logger.info({c["component"]!r}, {c["message"]!r}, fields={json.dumps(c["fields"])!r})
        logger.flush()
        lines = []
        for p in sorted(glob.glob(os.path.join(ws, "**", "*.log*"), recursive=True)):
            for raw in open(p, encoding="utf-8"):
                raw = raw.strip()
                if raw:
                    try:
                        lines.append(json.loads(raw))
                    except ValueError:
                        pass
        text = json.dumps(lines)
        assert "raw-secret-xyz" not in text, "fail-closed: never raw"
        for l in lines:
            f = l.get("fields") or {{}}
            if "token" in f:
                assert f["token"] == "***", "fail-closed placeholder"
        print("RED3-OK")
        """
    )
    env = dict(os.environ)
    for k in ("KYLINMASK_DIR", "KYLINMASK_LIB", "KYLINMASK_JSLITE_DIR", "KYLINMASK_PROFILE"):
        env.pop(k, None)
    env["KYLIN_TEST_MODE"] = "0"
    r = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "RED3-OK" in r.stdout


# ---------------------------------------------------------------------------
# E10 async queue (ACR-8)
# ---------------------------------------------------------------------------

def test_que1_core_burst_beyond_capacity_never_blocks(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    burst = 200
    t0 = time.perf_counter()
    for i in range(burst):
        logger.info("app", f"burst-{i}")
    elapsed = time.perf_counter() - t0
    assert elapsed < 2.0, f"enqueue never blocks (took {elapsed:.3f}s)"
    logger.flush()
    stats = logger.queue_stats()
    lines = read_all_lines(ws)
    assert len(lines) == burst - stats["dropped"], "oldest dropped counted"
    assert stats["dropped"] == stats["overflow_count"], "dropped == overflow_count"


def test_que2_full_flush_drains_remaining_records(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    for i in range(25):
        logger.info("app", f"flush-{i}")
    logger.flush()
    lines = read_all_lines(ws)
    assert len(lines) == 25, "all flushed lines reached destination"


# ---------------------------------------------------------------------------
# E6 rotation (ACR-6)
# ---------------------------------------------------------------------------

def test_rot1_core_file_dest_daily_rotation_keep_leq_20(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["destinations-rotation"][0]
    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest=c["dest"], log_dir=str(ws), test_mode=False)
    for i in range(20):
        logger.info("app", f"rot-{i}")
    logger.flush()
    re_log = re.compile(rf"^{re.escape(SERVICE)}-\d{{4}}-\d{{2}}-\d{{2}}\.log(\.\d+)?$")
    log_files = [f for f in os.listdir(ws) if re_log.match(f)]
    assert len(log_files) >= 1, "daily log file created"
    assert len(log_files) <= c["keep"], f"keep <= {c['keep']}"
    assert len(read_all_lines(ws)) >= 20, "all 20 lines landed"


def test_rot2_full_log_dir_override_honored(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)
    custom = ws / "custom-logs"
    logger = init(service=SERVICE, dest="file", log_dir=str(custom), test_mode=False)
    logger.info("app", "custom dir")
    logger.flush()
    day = time.strftime("%Y-%m-%d", time.gmtime())
    assert (custom / f"{SERVICE}-{day}.log").exists(), "override dir used"


# ---------------------------------------------------------------------------
# E7 container mode (ACR-6/7)
# ---------------------------------------------------------------------------

def test_ctn1_core_container_env_stdout_json_only_no_file(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)

    def run():
        logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
        logger.info("app", "container line")
        logger.flush()

    lines = capture_stdout(lambda: with_env(monkeypatch, {"KYLIN_CONTAINER": "1"}, run))
    envelope = next(
        (parse_envelope_line(l) for l in lines if parse_envelope_line(l) and parse_envelope_line(l).get("message") == "container line"),
        None,
    )
    assert envelope is not None, "envelope line on stdout"
    assert not any(f.endswith(".log") for f in os.listdir(ws)), "no log file created in container"


def test_ctn2_full_file_dest_in_fs_less_container_console_fallback(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)

    def run():
        logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
        logger.info("app", "fallback line")
        logger.flush()

    lines = capture_stdout(
        lambda: with_env(monkeypatch, {"KYLIN_CONTAINER": "1", "KYLIN_LOG_DEST": "file"}, run)
    )
    envelope = next(
        (parse_envelope_line(l) for l in lines if parse_envelope_line(l) and parse_envelope_line(l).get("message") == "fallback line"),
        None,
    )
    assert envelope is not None, "record not lost — console fallback"


# ---------------------------------------------------------------------------
# E8 test-mode (ACR-6)
# ---------------------------------------------------------------------------

def test_tst1_core_test_mode_all_file_sinks_to_temp(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)
    real_dir = ws / "real-dir"

    def run():
        logger = init(service=SERVICE, dest="file", test_mode=True, log_dir=str(real_dir))
        logger.info("app", "test mode line")
        logger.flush()

    with_env(monkeypatch, {"KYLIN_TEST_MODE": "1"}, run)
    assert not real_dir.exists(), "real log dir untouched"
    run_root = Path(tempfile.gettempdir()) / "kylinlogger" / os.environ.get("KYLIN_TEST_RUN_ID", "")
    assert run_root.is_dir(), "temp run dir exists under {system-user-temp}/kylinlogger/"


def test_tst2_full_deterministic_paths_pii_still_masked(monkeypatch):
    from kylinlogger import init

    c = FIXTURES["cases"]["test-mode"][1]
    ws = workspace(monkeypatch)

    def run():
        logger = init(service=SERVICE, dest="file", test_mode=True)
        logger.info("app", "masked in test", fields=c["fields"])
        logger.flush()

    with_env(monkeypatch, {"KYLIN_TEST_MODE": "1"}, run)
    time.sleep(0.05)
    run_root = Path(tempfile.gettempdir()) / "kylinlogger" / os.environ.get("KYLIN_TEST_RUN_ID", "")
    text = "\n".join(json.dumps(l) for l in read_all_lines(run_root))
    assert_no_raw(text, ["test-secret-1", "13800000000"], "test-mode redaction")


# ---------------------------------------------------------------------------
# E11 bootstrap (ACR-9)
# ---------------------------------------------------------------------------

def test_bst1_core_existing_app_statements_keep_working(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)
    logger = init(service=SERVICE, dest="file", log_dir=str(ws), test_mode=False)
    # exactly the app's pre-existing statements — only init changed (ACR-9)
    logger.info("app", "user updated")
    logger.error("app", "boom", fields={"code": 500})
    logger.flush()
    lines = read_all_lines(ws)
    assert len(lines) == 2
    assert lines[0]["message"] == "user updated"
    assert lines[1]["message"] == "boom"
    assert lines[1]["fields"]["code"] == 500
    assert all(set(FIXTURES["envelope_fields"]) <= set(l.keys()) for l in lines), "all lines follow the envelope"


def test_bst2_full_init_defaults_only_works_out_of_the_box(monkeypatch):
    from kylinlogger import init

    ws = workspace(monkeypatch)

    def run():
        logger = init(service=SERVICE)  # no dest, no level
        logger.info("app", "defaults work")
        logger.debug("app", "dropped at info gate")
        logger.flush()

    with_env(monkeypatch, {"KYLIN_TEST_MODE": "1"}, run)
    run_root = Path(tempfile.gettempdir()) / "kylinlogger" / os.environ.get("KYLIN_TEST_RUN_ID", "")
    envelopes = read_all_lines(run_root)
    hit = next((l for l in envelopes if l.get("message") == "defaults work"), None)
    assert hit is not None, "default init logs via env-derived dest"
    assert hit["level"] == "INFO", "default level = info"
    assert not any(l.get("message") == "dropped at info gate" for l in envelopes), "info gate default"


def test_bst3_full_one_way_dependency_no_reverse_import():
    """KylinLogger imports KylinMask; KylinMask never references KylinLogger."""
    km_root = Path(KYLINMASK_DIR).resolve()  # the SDK repo itself, not the workspace parent

    def walk(d: Path):
        out = []
        for child in d.iterdir():
            if child.is_dir():
                if child.name in ("target", "node_modules", ".git"):
                    continue
                out.extend(walk(child))
            elif child.suffix in (".ts", ".py", ".js", ".mjs", ".json"):
                out.append(child)
        return out

    km_files = walk(km_root) if km_root.is_dir() else []
    km_files = km_files[:300]
    assert len(km_files) > 0, "KylinMask sources found"
    for f in km_files:
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        assert "KylinLogger" not in text and "kylinlogger" not in text, f"no reverse import in {f}"
