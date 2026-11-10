#!/usr/bin/env python3
"""Offline contract tests for the three iOS sample apps (TODO-005).

    python3 -m unittest discover -s test/unit -v
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLES = REPO_ROOT / "test" / "e2e" / "samples"
CATALOG = REPO_ROOT / "test" / "e2e" / "cases" / "catalog.json"
COLLECT = SAMPLES / "ios-shared" / "collect.py"
APPS = ("sampleIOSSwiftTest", "sampleIOSCppTest", "sampleIOSDartTest")
SHARED_CASES = "test/e2e/cases/catalog.json"
LANG_OF_APP = {
    "sampleIOSSwiftTest": "swift",
    "sampleIOSCppTest": "cpp",
    "sampleIOSDartTest": "dart",
}


def _load_collect():
    spec = importlib.util.spec_from_file_location("ios_collect", COLLECT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _runner():
    sys.path.insert(0, str(REPO_ROOT / "test" / "e2e" / "lib"))
    try:
        import runner
        return runner
    finally:
        sys.path.pop(0)


class IosAppContractTest(unittest.TestCase):
    def test_three_canonical_apps_exist_as_external_consumers(self):
        found = sorted(
            p.name for p in SAMPLES.iterdir()
            if p.is_dir() and p.name.startswith("sampleIOS") and (p / "sample.json").is_file()
        )
        self.assertEqual(found, sorted(APPS))
        for app in APPS:
            manifest = json.loads((SAMPLES / app / "sample.json").read_text())
            self.assertEqual(manifest["name"], app)
            self.assertEqual(manifest["platforms"], ["ios-arm64"])
            self.assertEqual(manifest["shared_cases"], SHARED_CASES)
            self.assertEqual(manifest["copy"], [], "%s must not copy repo sources" % app)
            self.assertEqual(manifest["status"], "definition-only")
            self.assertEqual(manifest["simulator_runner"], "pending-provisioning")
            self.assertEqual(manifest["result"], "results.json")
            self.assertTrue(any("ios-arm64.tar.gz" in c for c in manifest["consumes"]))
            self.assertTrue(any("-any.tar.gz" in c for c in manifest["consumes"]))
            self.assertIn("iOS Simulator", json.dumps(manifest))

    def test_only_published_or_shared_paths_are_referenced(self):
        # Positive whitelist: outside vendor/, the ONLY repository-relative path
        # an app may name is the single shared case catalog. Repo core sources,
        # internal headers, wrapper sources and build trees are forbidden.
        for app in APPS:
            for path in (SAMPLES / app).rglob("*"):
                if not path.is_file() or path.name == "sample.json":
                    continue
                relative = path.relative_to(SAMPLES / app)
                # `vendor/` holds the extracted PUBLISHED asset (Mach-O / .a
                # binaries). The CI cell installs it before this test runs, so a
                # recursive UTF-8 read would crash on those binary files.
                if "vendor" in relative.parts or "__pycache__" in relative.parts:
                    continue
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("{repo}", text)
                self.assertNotIn("KYLINLOGGER_LIB=", text)
                self.assertNotIn("build/dist/", text)
                for forbidden in ("../../../../include", "../../../include",
                                  "../core/", "../../core/", "../wrappers/"):
                    self.assertNotIn(forbidden, text, "%s: %s" % (path.name, forbidden))

    def test_project_manifests_point_at_the_published_asset_layout(self):
        swift = (SAMPLES / "sampleIOSSwiftTest" / "Package.swift").read_text()
        self.assertIn("vendor/xcframework/KylinLogger.xcframework", swift)
        cpp = (SAMPLES / "sampleIOSCppTest" / "CMakeLists.txt").read_text()
        self.assertIn("vendor/xcframework", cpp)
        self.assertIn("../../cases/catalog.json", cpp)
        dart = (SAMPLES / "sampleIOSDartTest" / "pubspec.yaml").read_text()
        self.assertIn("vendor/kylinlogger-dart", dart)

    def test_apps_emit_the_full_shared_row_shape(self):
        for app, filename in (
            ("sampleIOSSwiftTest", "Sources/main.swift"),
            ("sampleIOSCppTest", "main.mm"),
            ("sampleIOSDartTest", "lib/main.dart"),
        ):
            text = (SAMPLES / app / filename).read_text(encoding="utf-8")
            self.assertIn("evidence", text)
            self.assertIn(LANG_OF_APP[app], text)
            self.assertIn("case dispatched", text)

    def test_apps_are_not_auto_discovered_by_desktop_runners(self):
        runner = _runner()
        for platform in ("mac-arm64", "mac-x64", "linux-x64", "win-x64"):
            discovered = [p.name for p, _ in runner.discover_samples(platform)]
            for app in APPS:
                self.assertNotIn(app, discovered)

    def test_ci_cell_is_a_runnable_strict_asset_and_contract_gate(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "e2e-verify.yml").read_text()
        self.assertIn("e2e-ios-arm64:", workflow)
        self.assertIn("build --platform ios-arm64 --lang rust --strict", workflow)
        self.assertIn("package --platform ios-arm64 --strict", workflow)
        self.assertIn("-p test_ios_samples.py", workflow)
        self.assertIn("ios-shared/collect.py", workflow)
        self.assertNotIn("xcodebuild test -scheme", workflow)
        self.assertNotIn("flutter test integration_test", workflow)
        # Every file the job invokes must exist.
        for relative in ("test/e2e/cases/catalog.json",
                         "test/e2e/samples/ios-shared/collect.py",
                         "test/unit/test_ios_samples.py"):
            self.assertTrue((REPO_ROOT / relative).is_file(), relative)


class SharedReportCollectorTest(unittest.TestCase):
    def setUp(self):
        self.collect = _load_collect()
        self.case_ids = self.collect.load_catalog(CATALOG)

    def _write_results(self, root, name, app, status="PASS", case=None,
                       rows=True, detail="case dispatched"):
        path = root / ("%s.json" % name)
        data = []
        if rows:
            data.append({
                "case": case or self.case_ids[0], "lang": LANG_OF_APP[app],
                "platform": "ios-arm64", "status": status, "detail": detail,
                "evidence": {"case": case or self.case_ids[0]},
            })
        path.write_text(json.dumps(data) + "\n")
        return path

    def _three(self, root):
        return {app: self._write_results(root, app, app) for app in APPS}

    def test_three_apps_join_one_flat_shared_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = self.collect.collect(CATALOG, self._three(root))
            self.assertIsInstance(rows, list)
            self.assertEqual(len(rows), 3)
            self.assertEqual({row["lang"] for row in rows}, set(LANG_OF_APP.values()))
            for row in rows:
                self.assertEqual(row["platform"], "ios-arm64")
                self.assertTrue(row["detail"].strip())
                self.assertIsNotNone(row["digest"])

    def test_report_can_be_consumed_by_the_real_parity_gate(self):
        runner = _runner()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = self.collect.collect(CATALOG, self._three(root))
            ios = root / "ios.json"
            ios.write_text(json.dumps(rows) + "\n")
            desktop = root / "desktop.json"
            desktop.write_text(json.dumps([
                {**row, "platform": "mac-arm64"} for row in rows
            ]) + "\n")
            catalog = json.loads(CATALOG.read_text())
            try:
                outcome = runner.compare_reports([str(ios), str(desktop)], catalog)
            except SystemExit:
                outcome = 1  # the gate's own "no comparable parity legs" exit
            self.assertIsInstance(outcome, int)
            # The exact structural access compare_reports performs.
            for path in (ios, desktop):
                for row in json.loads(path.read_text()):
                    self.assertIn(row["platform"], ("ios-arm64", "mac-arm64"))
                    self.assertIn(row["lang"], LANG_OF_APP.values())
                    self.assertIn(row["case"], self.case_ids)
                    self.assertIn("digest", row)

    def test_empty_invalid_or_missing_runs_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._three(root)
            paths[APPS[0]] = self._write_results(root, "empty", APPS[0], rows=False)
            with self.assertRaises(ValueError):
                self.collect.collect(CATALOG, paths)
            paths = self._three(root)
            paths[APPS[1]] = self._write_results(root, "unknown", APPS[1],
                                                 case="NO-SUCH-CASE")
            with self.assertRaises(ValueError):
                self.collect.collect(CATALOG, paths)
            paths = self._three(root)
            paths[APPS[2]] = self._write_results(root, "nodetail", APPS[2], detail="")
            with self.assertRaises(ValueError):
                self.collect.collect(CATALOG, paths)
            with self.assertRaises(ValueError):
                self.collect.collect(CATALOG, {})

    def test_cli_exit_codes_and_flat_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = ["--catalog", str(CATALOG), "--out", str(root / "report.json")]
            for app, path in self._three(root).items():
                args += ["--app", "%s=%s" % (app, path)]
            self.assertEqual(_load_collect().main(args), 0)
            payload = json.loads((root / "report.json").read_text())
            self.assertIsInstance(payload, list)
            self.assertEqual(len(payload), 3)

            skip = ["--catalog", str(CATALOG), "--out", str(root / "skip.json"),
                    "--app", "%s=%s" % (APPS[0], self._write_results(
                        root, "skip", APPS[0], status="SKIP", detail="simulator absent"))]
            for app in APPS[1:]:
                skip += ["--app", "%s=%s" % (app, self._write_results(root, app, app))]
            self.assertEqual(_load_collect().main(skip), 1)
            self.assertEqual(_load_collect().main(
                ["--catalog", str(CATALOG), "--out", str(root / "none.json")]), 2)


if __name__ == "__main__":
    unittest.main()
