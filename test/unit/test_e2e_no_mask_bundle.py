"""Unit tests for the E2E no-mask bundle-shape proof (TODO-008)."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "kylinlogger_e2e_runner", ROOT / "test" / "e2e" / "lib" / "runner.py")
runner = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(runner)


class NoMaskBundleTests(unittest.TestCase):
    def test_quarantine_removes_only_mask_files_and_restores_them(self):
        with tempfile.TemporaryDirectory(prefix="kylinlogger-e2e-mask-test-") as temp:
            root = Path(temp) / "repo"
            core = root / "lib" / "libkylinlogger.so"
            mask = root / "lib" / "kylinmask.dll"
            profile = root / "share" / "kylinmask" / "logger-v1.json"
            core.parent.mkdir(parents=True)
            profile.parent.mkdir(parents=True)
            core.write_bytes(b"core")
            mask.write_bytes(b"mask")
            profile.write_text("{}", encoding="utf-8")
            quarantine = Path(temp) / "quarantine"

            moved = runner._quarantine_mask_files(root, quarantine, "layout")

            self.assertEqual(len(moved), 2)
            self.assertTrue(core.is_file())
            self.assertFalse(mask.exists())
            self.assertFalse(profile.exists())
            self.assertTrue((quarantine / "layout" / "lib" / "kylinmask.dll").is_file())
            self.assertTrue((quarantine / "layout" / "share" / "kylinmask" / "logger-v1.json").is_file())
            self.assertFalse(runner._is_mask_path(root, core))
            self.assertTrue(runner._is_mask_path(root, mask))

            runner._restore_mask_files(moved)

            self.assertTrue(core.is_file())
            self.assertTrue(mask.is_file())
            self.assertTrue(profile.is_file())
            self.assertFalse((quarantine / "layout" / "lib" / "kylinmask.dll").exists())

    def test_quarantine_without_a_mask_is_a_no_op(self):
        with tempfile.TemporaryDirectory(prefix="kylinlogger-e2e-mask-test-") as temp:
            root = Path(temp) / "repo"
            core = root / "lib" / "libkylinlogger.so"
            core.parent.mkdir(parents=True)
            core.write_bytes(b"core")
            quarantine = Path(temp) / "quarantine"

            moved = runner._quarantine_mask_files(root, quarantine, "bundle")
            runner._restore_mask_files(moved)

            self.assertEqual(moved, [])
            self.assertTrue(core.is_file())
            self.assertFalse(quarantine.exists())

    def test_stage_bundle_places_core_mask_and_profile_beside_targets(self):
        with tempfile.TemporaryDirectory(prefix="kylinlogger-e2e-mask-test-") as temp:
            root = Path(temp)
            source = root / "bundle" / "lib" / "windows" / "x64"
            profile = source / "share" / "kylinmask" / "logger-v1.json"
            source.mkdir(parents=True)
            profile.parent.mkdir(parents=True)
            (source / "kylinlogger.dll").write_bytes(b"core")
            (source / "kylinmask.dll").write_bytes(b"mask")
            profile.write_text("{}", encoding="utf-8")
            targets = [root / "sample" / "native", root / "wrappers" / "python" / "native"]

            ok = runner._stage_bundle_into(source.parent.parent.parent, targets, "win", "x64")

            self.assertTrue(ok)
            for target in targets:
                self.assertTrue((target / "kylinlogger.dll").is_file())
                self.assertTrue((target / "kylinmask.dll").is_file())
                self.assertTrue((target / "share" / "kylinmask" / "logger-v1.json").is_file())


if __name__ == "__main__":
    unittest.main()
