#!/usr/bin/env python3
"""Merge the three iOS sample apps' results into the SHARED matrix report.

The output is the SAME flat row list that `test/e2e/lib/runner.py::_write_report`
writes and `compare_reports` consumes — `{"platform": ..., "results": [...]}` is
NOT a valid shared report. Every row carries a non-empty `detail`, `evidence`
and the digest computed by the in-repo normalizer, so it can join cross-platform
parity. A run with no measured rows, an unknown case, an invalid row or a
non-PASS outcome is failed, never turned into a green report.

    python3 collect.py --catalog test/e2e/cases/catalog.json \
        --app sampleIOSSwiftTest=<results.json> ... --out <report.json>
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # no __pycache__ in the repo tree

REPO_ROOT = Path(__file__).resolve().parents[4]
RUNNER = REPO_ROOT / "test" / "e2e" / "lib" / "runner.py"
EXPECTED_APPS = ("sampleIOSSwiftTest", "sampleIOSCppTest", "sampleIOSDartTest")
LANG_OF_APP = {
    "sampleIOSSwiftTest": "swift",
    "sampleIOSCppTest": "cpp",
    "sampleIOSDartTest": "dart",
}
VALID_STATUS = ("PASS", "FAIL", "SKIP")


def _runner():
    spec = importlib.util.spec_from_file_location("kylinlogger_e2e_runner", RUNNER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def load_catalog(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [case["id"] for case in data["cases"]]


def load_rows(path, app, case_ids, runner):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else data.get("results", [])
    if not isinstance(rows, list) or not rows:
        raise ValueError("%s emitted no measured rows" % app)
    lang = LANG_OF_APP[app]
    out = []
    for row in rows:
        if not isinstance(row, dict) or row.get("status") not in VALID_STATUS:
            raise ValueError("%s has a row with an invalid status" % app)
        if row.get("case") not in case_ids:
            raise ValueError("%s references an unknown case %r" % (app, row.get("case")))
        if row.get("platform") != "ios-arm64":
            raise ValueError("%s has a row with a non-iOS platform" % app)
        if row.get("lang") != lang:
            raise ValueError("%s has a row with the wrong lang" % app)
        detail = row.get("detail")
        if not isinstance(detail, str) or not detail.strip():
            raise ValueError("%s has a row without a non-empty detail" % app)
        evidence = row.get("evidence")
        if evidence is None:
            raise ValueError("%s has a row without evidence for parity" % app)
        normalized = {
            "case": row["case"], "lang": lang, "platform": "ios-arm64",
            "status": row["status"], "detail": detail, "evidence": evidence,
        }
        error = runner._valid_result(normalized, lang, "ios-arm64")
        if error:
            raise ValueError("%s has an invalid row: %s" % (app, error))
        normalized["digest"] = runner._digest_of(normalized)
        out.append(normalized)
    return out


def collect(catalog_path, app_paths):
    """Return a FLAT list of shared report rows (never a wrapper dict)."""
    case_ids = load_catalog(catalog_path)
    missing = [app for app in EXPECTED_APPS if app not in app_paths]
    if missing:
        raise ValueError("missing app result files: %s" % ", ".join(missing))
    runner = _runner()
    rows = []
    for app in EXPECTED_APPS:
        rows.extend(load_rows(app_paths[app], app, case_ids, runner))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--app", action="append", default=[], metavar="NAME=PATH")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    app_paths = {}
    for entry in args.app:
        if "=" not in entry:
            print("Error: --app must look like NAME=PATH", file=sys.stderr)
            return 2
        name, _, path = entry.partition("=")
        app_paths[name] = path

    try:
        rows = collect(args.catalog, app_paths)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 2

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    non_pass = [row for row in rows if row["status"] != "PASS"]
    print("%d shared report rows from %d iOS apps, %d non-PASS"
          % (len(rows), len(EXPECTED_APPS), len(non_pass)))
    return 1 if non_pass else 0


if __name__ == "__main__":
    sys.exit(main())
