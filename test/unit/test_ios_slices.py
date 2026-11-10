#!/usr/bin/env python3
"""Offline regression tests for iOS simulator slice production (TODO-004).

    python3 -m unittest discover -s test/unit -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import inspect
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build.py"


def _build_module():
    spec = importlib.util.spec_from_file_location("kylinlogger_build_ios", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    module.DRY_RUN = False
    return module


class IosTargetRegistrationTest(unittest.TestCase):
    def setUp(self):
        self.build = _build_module()

    def test_simulator_triples_are_real_rust_targets(self):
        self.assertEqual(self.build.IOS_SIM_TRIPLES, {
            "ios-sim-arm64": "aarch64-apple-ios-sim",
            "ios-sim-x64": "x86_64-apple-ios",
        })
        for slug, triple in self.build.IOS_SIM_TRIPLES.items():
            self.assertEqual(self.build._rust_triple(slug), triple)
            self.assertIn(slug, self.build.PRODUCIBLE_SLUGS)
            self.assertIn(slug, self.build.PLATFORM_SLUGS)
            self.assertIn(slug, self.build.HOST_MATRIX["darwin"])

    def test_simulator_slugs_never_become_asset_names(self):
        for slug in self.build.IOS_SIM_SLUGS:
            self.assertIn(slug, self.build.BUILD_STAGE_ONLY)
            with self.assertRaises(SystemExit):
                self.build.asset_name("v0.1.0", slug, ".tar.gz")

    def test_single_build_entry_routes_both_paths_in_the_right_order(self):
        source = inspect.getsource(self.build._build_core_package)
        self.assertIn("_build_ios_sim_slice(root, platform_slug, config, version)", source)
        # The bundle must be staged BEFORE the manifest hash and the tar, or the
        # XCFramework would not be inside the published ios-arm64 asset.
        self.assertLess(source.index("_assemble_ios_xcframework("),
                        source.index("_copy_metadata("))
        self.assertLess(source.index("_copy_metadata("), source.index("_tar_tree("))

    def test_simulator_slice_helper_produces_no_asset(self):
        source = inspect.getsource(self.build._build_ios_sim_slice)
        self.assertIn("_build_ios_slice", source)
        self.assertNotIn("_tar_tree", source)
        self.assertNotIn("asset_name", source)


class XcframeworkFailClosedTest(unittest.TestCase):
    def setUp(self):
        self.build = _build_module()

    def _slice_layout(self, root, with_device=True, missing_sim=None):
        (root / "lib").mkdir(parents=True, exist_ok=True)
        if with_device:
            (root / "lib" / self.build.IOS_STATIC_LIB).write_bytes(b"device")
        for slug in self.build.IOS_SIM_SLUGS:
            directory = root / "slices" / slug
            directory.mkdir(parents=True, exist_ok=True)
            if slug != missing_sim:
                (directory / self.build.IOS_STATIC_LIB).write_bytes(b"simulator")

    @staticmethod
    def _slice_stub(module):
        return lambda r, s, c: r / "slices" / s / module.IOS_STATIC_LIB

    def test_missing_device_slice_fails_for_the_right_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._slice_layout(root, with_device=False)
            captured = io.StringIO()
            with contextlib.redirect_stderr(captured), \
                    mock.patch.object(self.build, "_build_ios_slice",
                                      side_effect=self._slice_stub(self.build)), \
                    mock.patch.object(self.build.shutil, "which",
                                      return_value="/usr/bin/true"):
                with self.assertRaises(SystemExit):
                    self.build._assemble_ios_xcframework(root, root / "stage", "release")
            self.assertIn("required iOS slice(s) missing", captured.getvalue())

    def test_one_missing_simulator_slice_also_fails(self):
        for missing in self.build.IOS_SIM_SLUGS:
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self._slice_layout(root, missing_sim=missing)
                captured = io.StringIO()
                with contextlib.redirect_stderr(captured), \
                        mock.patch.object(self.build, "_build_ios_slice",
                                          side_effect=self._slice_stub(self.build)), \
                        mock.patch.object(self.build.shutil, "which",
                                          return_value="/usr/bin/true"):
                    with self.assertRaises(SystemExit):
                        self.build._assemble_ios_xcframework(root, root / "stage", "release")
                self.assertIn("required iOS slice(s) missing", captured.getvalue())

    def test_missing_apple_toolchain_fails_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._slice_layout(root)
            captured = io.StringIO()
            with contextlib.redirect_stderr(captured), \
                    mock.patch.object(self.build, "_build_ios_slice",
                                      side_effect=self._slice_stub(self.build)), \
                    mock.patch.object(self.build.shutil, "which", return_value=None):
                with self.assertRaises(SystemExit):
                    self.build._assemble_ios_xcframework(root, root / "stage", "release")
            self.assertIn("Apple toolchain missing", captured.getvalue())

    def test_assembly_builds_both_sims_and_stages_one_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            self._slice_layout(root)
            calls = []

            def fake_run(argv, **_kwargs):
                args = [str(part) for part in argv]
                calls.append(args)
                if "-create-xcframework" in args:
                    out = Path(args[args.index("-output") + 1])
                    out.mkdir(parents=True, exist_ok=True)
                    (out / "Info.plist").write_text("{}")
                return 0

            with mock.patch.object(self.build, "_build_ios_slice",
                                   side_effect=self._slice_stub(self.build)) as build_slice, \
                    mock.patch.object(self.build.shutil, "which",
                                      return_value="/usr/bin/true"), \
                    mock.patch.object(self.build, "_run", side_effect=fake_run):
                self.build._assemble_ios_xcframework(root, stage, "release")

            self.assertEqual(build_slice.call_count, len(self.build.IOS_SIM_SLUGS))
            self.assertEqual([call.args[1] for call in build_slice.call_args_list],
                             list(self.build.IOS_SIM_SLUGS))
            bundle = stage / "xcframework" / "KylinLogger.xcframework"
            self.assertTrue((bundle / "Info.plist").is_file())
            xc = next(args for args in calls if "-create-xcframework" in args)
            self.assertEqual(xc.count("-library"), 2)
            self.assertTrue(any("libkylinlogger-sim.a" in part for part in xc))


if __name__ == "__main__":
    unittest.main()
