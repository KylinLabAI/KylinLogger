#!/usr/bin/env python3
"""Regression tests for honest XL-PAR-01 aggregation (TODO-007).

These drive the PUBLIC `test/e2e/lib/runner.py::main()` CLI with synthetic
sample results, so they exercise the real merge/aggregation/report path rather
than a copy of it.

    python3 -m unittest discover -s test/unit -p test_parity_aggregation.py -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER_PATH = REPO_ROOT / "test" / "e2e" / "lib" / "runner.py"

CATALOG = {"cases": [
    {"id": "C-PAR-A", "parity": True},
    {"id": "C-PAR-B", "parity": True},
    {"id": "XL-PAR-01"},
]}
LANGS = ("measured-a", "measured-b", "unmeasured")


def _runner():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("kylinlogger_runner_parity", RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _rows(measured, digest="DIGEST-1234"):
    """One synthetic result row per (language, catalog case)."""
    out = []
    for lang in LANGS:
        for case in CATALOG["cases"]:
            case_id = case["id"]
            if case_id == "XL-PAR-01":
                continue  # synthesized by the runner, never emitted by a sample
            if lang in measured and case_id == "C-PAR-A":
                row = {"case": case_id, "lang": lang, "platform": "test-host",
                       "status": "PASS", "detail": "measured leg", "digest": digest}
            else:
                row = {"case": case_id, "lang": lang, "platform": "test-host",
                       "status": "SKIP", "detail": "not measured"}
            row["_pass"] = "default"
            out.append(row)
    return out


def run_main(runner, measured, extra_args=(), digest="DIGEST-1234"):
    samples = [(Path("synthetic"), {"name": "synthetic", "lang": lang, "core": "self"})
               for lang in LANGS]
    raw = _rows(measured, digest)
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        argv = ["runner.py", *extra_args, "--report", str(report)]
        captured = io.StringIO()
        with mock.patch.object(runner, "load_catalog", return_value=CATALOG), \
                mock.patch.object(runner, "host_platform", return_value="test-host"), \
                mock.patch.object(runner, "discover_samples", return_value=samples), \
                mock.patch.object(runner, "resolve_artifact",
                                  return_value=({"KYLINLOGGER_BUNDLE": "/fake"}, "synthetic")), \
                mock.patch.object(runner, "run_sample",
                                  side_effect=lambda *_args: (
                                      [r for r in raw if r["lang"] == _args[1]["lang"]], [])), \
                contextlib.redirect_stdout(captured):
            outcome = runner.main(argv)
        rows = json.loads(report.read_text()) if report.is_file() else []
        return outcome, rows, captured.getvalue()


class ParityAggregationTest(unittest.TestCase):
    def setUp(self):
        self.runner = _runner()

    def _parity(self, rows):
        return {(row["case"], row["lang"]): row for row in rows
                if row["case"] == "XL-PAR-01"}

    def test_zero_measured_legs_never_reports_a_pass_and_fails_the_gate(self):
        outcome, rows, _ = run_main(self.runner, measured=())
        parity = self._parity(rows)
        self.assertTrue(parity, "the report must still say something about parity")
        for row in parity.values():
            self.assertNotEqual(row["status"], "PASS")
        self.assertNotEqual(outcome, 0, "an unmeasured parity run must not be green")

    def test_a_language_without_a_measured_leg_is_not_marked_pass(self):
        outcome, rows, _ = run_main(self.runner, measured=("measured-a", "measured-b"))
        parity = self._parity(rows)
        self.assertIn(("XL-PAR-01", "measured-a"), parity)
        self.assertEqual(parity[("XL-PAR-01", "measured-a")]["status"], "PASS")
        self.assertEqual(parity[("XL-PAR-01", "measured-b")]["status"], "PASS")
        unmeasured = parity.get(("XL-PAR-01", "unmeasured"))
        if unmeasured is not None:
            self.assertNotEqual(unmeasured["status"], "PASS")
        self.assertEqual(outcome, 0, "a run WITH measured legs keeps its current result")

    def test_digest_divergence_still_fails(self):
        # Divergent digests must remain a FAIL row + non-zero exit, unchanged.
        def divergent_rows(*args):
            lang = args[1]["lang"]
            source = _rows(("measured-a", "measured-b"))
            for row in source:
                if row["lang"] == lang and row["status"] == "PASS" and lang == "measured-b":
                    row["digest"] = "OTHER-DIGEST"
            return [r for r in source if r["lang"] == lang], []

        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.json"
            samples = [(Path("synthetic"), {"name": "synthetic", "lang": lang, "core": "self"})
                       for lang in LANGS]
            with mock.patch.object(self.runner, "load_catalog", return_value=CATALOG), \
                    mock.patch.object(self.runner, "host_platform", return_value="test-host"), \
                    mock.patch.object(self.runner, "discover_samples", return_value=samples), \
                    mock.patch.object(self.runner, "resolve_artifact",
                                      return_value=({"KYLINLOGGER_BUNDLE": "/fake"}, "synthetic")), \
                    mock.patch.object(self.runner, "run_sample", side_effect=divergent_rows), \
                    contextlib.redirect_stdout(io.StringIO()):
                outcome = self.runner.main(["runner.py", "--report", str(report)])
            rows = json.loads(report.read_text())
        parity = self._parity(rows)
        self.assertEqual(parity[("XL-PAR-01", "measured-a")]["status"], "FAIL")
        self.assertNotEqual(outcome, 0)

    def test_case_filter_excluding_parity_does_not_create_a_spurious_gate_failure(self):
        # `measured=()` is essential: with ZERO measured legs the unguarded code
        # would take the `not measured_langs` branch, append a gate failure and
        # return 1. With the guard it must stay 0 and synthesize NO parity row.
        outcome, rows, _ = run_main(
            self.runner, measured=(), extra_args=("--case", "XL-PAR-01"),
        )
        self.assertEqual(outcome, 0)
        self.assertTrue(rows)
        self.assertEqual(self._parity(rows), {},
                         "a --case run excluding parity must not synthesize XL-PAR-01")


if __name__ == "__main__":
    unittest.main()
