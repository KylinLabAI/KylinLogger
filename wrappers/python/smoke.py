#!/usr/bin/env python3
"""Python wrapper smoke test — exercises the thin wrapper over the core C ABI.

Runs without pytest:  python wrappers/python/smoke.py

Checks (mirrors the functional ACRs the core owns):
  ACR-1  the 9-envelope fields are present;
  ACR-3  trace_id/span_id bind through the wrapper's with_trace;
  ACR-8  flush() drains the queue;
  SC8    a secret never reaches the log file (fail-closed when no KylinMask engine).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kylinlogger  # noqa: E402

ENVELOPE_FIELDS = [
    "timestamp", "level", "service", "trace_id", "span_id",
    "device_id", "logger", "message", "fields",
]


def main() -> int:
    print(f"core version: {kylinlogger.__version__} (reported {kylinlogger.core_version()})")
    assert kylinlogger.propagation_header() == "X-Trace-Id", "propagation header mismatch"

    secret = "s3cret-raw-value-xyz"
    with tempfile.TemporaryDirectory(prefix="kylinlogger-py-smoke-") as tmp:
        logger = kylinlogger.init(service="py-conformance", dest="file", log_dir=tmp)
        try:
            with logger.with_trace("a" * 32, "b" * 16):
                logger.info("component", "user updated", {"password": secret, "user_id": 42})
            child = logger.child("scoped")
            child.warn("scoped", "from child")
            child.close()
            logger.flush()
        finally:
            logger.close()

        logs = [p for p in Path(tmp).rglob("*.log*") if p.is_file()]
        assert logs, f"no log file written under {tmp}"
        text = "\n".join(p.read_text(encoding="utf-8") for p in logs)
        if secret in text:
            raise SystemExit("RAW SECRET LEAKED in Python wrapper output")
        lines = [line for line in text.splitlines() if line.strip()]
        first = json.loads(lines[0])
        missing = [f for f in ENVELOPE_FIELDS if f not in first]
        assert not missing, f"missing envelope fields: {missing}"
        assert first["service"] == "py-conformance", first
        assert first["trace_id"] == "a" * 32, first
        assert first["span_id"] == "b" * 16, first
        assert len(first["device_id"]) == 16, first
    print("OK — python wrapper: envelope(9) + trace bind + flush + no-leak verified")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("KYLIN_LOG_LEVEL", "trace")
    raise SystemExit(main())
