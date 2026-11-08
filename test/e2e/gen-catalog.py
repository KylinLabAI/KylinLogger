#!/usr/bin/env python3
"""Generate test/e2e/cases/catalog.json from the conformance fixture.

Plan §4.1: "The catalog is generated from test/fixtures/conformance.json (the
executable contract) plus the extras in §4.2, so a case ID exists once and
every language runs it."

Usage:
    python test/e2e/gen-catalog.py           # write the catalog
    python test/e2e/gen-catalog.py --check   # fail (exit 1) when stale
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent          # test/e2e
ROOT = HERE.parents[1]                           # repo root
FIXTURE = ROOT / "test" / "fixtures" / "conformance.json"
CATALOG = HERE / "cases" / "catalog.json"
NORMALIZE_DIR = HERE / "lib"

# Loading the extensionless module below would otherwise leave a __pycache__ in
# the repo tree; runtime artifacts must never live in the repository.
sys.dont_write_bytecode = True


def _load_normalize():
    """Load the extensionless `lib/normalize` module by path."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    loader = SourceFileLoader("kylin_normalize", str(NORMALIZE_DIR / "normalize"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


# XL case id -> (fixture id or None, category, parity case?)
# The XL ids are exactly the case catalog in plan §4.2.
CASE_MAP = {
    "XL-CORE-01": (None, "core", False),
    "XL-ENV-01": ("E2E-ENV-1", "envelope", True),
    "XL-ENV-02": ("E2E-ENV-2", "envelope", False),
    "XL-LVL-01": ("E2E-LVL-1", "level-gate", True),
    "XL-LVL-02": ("E2E-LVL-2", "level-gate", False),
    "XL-LVL-03": ("E2E-LVL-3", "level-gate", False),
    "XL-TRC-01": ("E2E-TRC-1", "trace-context", False),
    "XL-TRC-02": ("E2E-TRC-3", "trace-context", False),
    "XL-TRC-03": (None, "trace-context", False),
    "XL-DEV-01": ("E2E-DEV-1", "device-id", False),
    "XL-DEV-02": ("E2E-DEV-2", "device-id", False),
    "XL-RED-01": ("E2E-RED-1", "redaction", True),
    "XL-RED-02": ("E2E-RED-2", "redaction", False),
    "XL-RED-03": ("E2E-RED-3", "redaction", False),
    "XL-QUE-01": ("E2E-QUE-1", "async-queue", False),
    "XL-QUE-02": ("E2E-QUE-2", "async-queue", False),
    "XL-ROT-01": ("E2E-ROT-1", "destinations-rotation", False),
    "XL-ROT-02": ("E2E-ROT-2", "destinations-rotation", False),
    "XL-TST-01": ("E2E-TST-1", "test-mode", False),
    "XL-BST-01": ("E2E-BST-1", "adapter-bootstrap", False),
    "XL-ERR-01": (None, "error-handling", False),
    "XL-LIFE-01": (None, "lifecycle", False),
    "XL-PAR-01": (None, "parity", False),
}

# Cases whose sample result must carry machine-readable evidence for hashing.
EVIDENCE_CASES = {"XL-ENV-01", "XL-ENV-02", "XL-LVL-01", "XL-RED-01", "XL-DEV-01"}


def build(fixture: dict, normalize) -> dict:
    cases: list[dict] = []
    all_fixture_ids = sorted(c["id"] for group in fixture["cases"].values() for c in group)
    mapped_ids = {fixture_id for fixture_id, _, _ in CASE_MAP.values() if fixture_id}
    missing = sorted(mapped_ids - set(all_fixture_ids))
    if missing:
        raise SystemExit(f"catalog maps fixture case(s) that do not exist: {missing}")
    # Kept in the document so a fixture case can never be dropped silently.
    unmapped_fixture_cases = sorted(set(all_fixture_ids) - mapped_ids)
    for case_id, (fixture_id, category, parity) in CASE_MAP.items():
        fixture_case = None
        expected_digest = None
        severity = "core" if case_id in {
            "XL-CORE-01", "XL-ENV-01", "XL-LVL-01", "XL-TRC-01", "XL-DEV-01",
            "XL-RED-01", "XL-RED-02", "XL-QUE-01", "XL-ROT-01", "XL-TST-01", "XL-BST-01",
        } else "full"
        if fixture_id:
            fixture_case = next(
                (c for group in fixture["cases"].values() for c in group
                 if c["id"] == fixture_id), None)
            if fixture_case is not None:
                severity = fixture_case.get("severity", severity)
                if "expected" in fixture_case:
                    expected_digest = normalize.digest(fixture_case["expected"])
        cases.append({
            "id": case_id,
            "fixture": fixture_id,
            "category": category,
            "severity": severity,
            "parity": parity,
            "evidence_required": case_id in EVIDENCE_CASES,
            "expected_digest": expected_digest,
        })
    return {
        "version": 1,
        "generated_from": "test/fixtures/conformance.json",
        "fixture_version": fixture.get("version"),
        "service": fixture.get("service"),
        "profile": fixture.get("profile"),
        "unmapped_fixture_cases": unmapped_fixture_cases,
        "cases": cases,
    }


def render(document: dict) -> str:
    return json.dumps(document, indent=2, sort_keys=False) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv[1:]
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    normalize = _load_normalize()
    text = render(build(fixture, normalize))
    if check:
        current = CATALOG.read_text(encoding="utf-8") if CATALOG.exists() else ""
        if current != text:
            print("catalog.json is stale — run: python test/e2e/gen-catalog.py", file=sys.stderr)
            return 1
        print("catalog.json is up to date")
        return 0
    CATALOG.parent.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(text, encoding="utf-8")
    print(f"wrote {CATALOG.relative_to(ROOT)} ({len(json.loads(text)['cases'])} cases)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
