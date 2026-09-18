#!/usr/bin/env python3
"""Python wrapper smoke — thin wrapper over the core C ABI.

The assertions are driven by the SHARED cross-language conformance fixture
(`test/fixtures/conformance.json`), injected by `scripts/build-script test` as
`KYLIN_CONF_*` env vars, so every language validates the same contract.

Runs without pytest:  python wrappers/python/smoke.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kylinlogger  # noqa: E402

_FALLBACK_FIELDS = [
    "timestamp", "level", "service", "trace_id", "span_id",
    "device_id", "logger", "message", "fields",
]


def _conf():
    service = os.environ.get("KYLIN_CONF_SERVICE", "py-conformance")
    raw_fields = os.environ.get("KYLIN_CONF_FIELDS")
    fields = [f for f in raw_fields.split(",") if f] if raw_fields else list(_FALLBACK_FIELDS)
    secret = os.environ.get("KYLIN_CONF_SECRET", "s3cret-raw-value-xyz")
    deny_key = os.environ.get("KYLIN_CONF_DENY_KEY", "password")
    mask = os.environ.get("KYLIN_CONF_MASK", "***")
    return service, fields, secret, deny_key, mask


def main() -> int:
    service, envelope_fields, secret, deny_key, mask = _conf()
    print(f"core version: {kylinlogger.__version__} (reported {kylinlogger.core_version()})")
    assert kylinlogger.propagation_header() == "X-Trace-Id", "propagation header mismatch"

    with tempfile.TemporaryDirectory(prefix="kylinlogger-py-smoke-") as tmp:
        logger = kylinlogger.init(service=service, dest="file", log_dir=tmp)
        try:
            with logger.with_trace("a" * 32, "b" * 16):
                logger.info("component", "user updated", {deny_key: secret, "user_id": 42})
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
        missing = [f for f in envelope_fields if f not in first]
        assert not missing, f"missing envelope fields: {missing}"
        assert first["service"] == service, first
        assert first["trace_id"] == "a" * 32, first
        assert first["span_id"] == "b" * 16, first
        assert re.fullmatch(r"[0-9a-f]{16}", first["device_id"]), first
        assert first["fields"].get(deny_key) == mask, first  # redaction (fixture mask)
    print("OK — python wrapper: envelope(9) + trace bind + flush + no-leak verified")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("KYLIN_LOG_LEVEL", "trace")
    raise SystemExit(main())
