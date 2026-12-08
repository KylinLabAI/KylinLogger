"""Unit tests for the single consumer-side module contract (TODO-008)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import module_contract as mc  # noqa: E402

FORBIDDEN_DIRS = ("/usr/lib", "/usr/local/lib", "System32", "/System/Library/Frameworks")
MODULE_VARS = (
    "KYLINLOGGER_DIR", "KYLINLOGGER_LIB", "KYLINMASK_DIR", "KYLINMASK_LIB",
    "KYLINMASK_PROFILE", "KYLINMASK_LIB", "KYLINLOGGER_JNI_LIB",
    "DYLD_LIBRARY_PATH", "LD_LIBRARY_PATH",
)


class ModuleContractTests(unittest.TestCase):
    def test_contract_lists_every_module_with_all_fields(self):
        contract = mc.load_contract()
        ids = [item["module_id"] for item in contract["modules"]]
        self.assertEqual(sorted(ids), ["kylinlogger", "kylinmask"])
        for item in contract["modules"]:
            for field in mc.REQUIRED_FIELDS:
                self.assertTrue(item.get(field), "%s lacks %s" % (item["module_id"], field))
            self.assertTrue(item["platform_slices"])
            self.assertIn("build/<platform>", item["build_stage_path"]["unix"] if isinstance(item["build_stage_path"], dict) else item["build_stage_path"])

    def test_no_field_points_to_a_system_library_directory(self):
        text = mc.CONTRACT_PATH.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN_DIRS:
            self.assertNotIn(forbidden, text)

    def test_stage_modules_copies_mask_and_profiles(self):
        with tempfile.TemporaryDirectory(prefix="kylinlogger-module-test-") as temp:
            temp_root = Path(temp)
            vendor = temp_root / "vendor" / "kylinmask"
            slug = "windows-x64"
            name = mc.native_file_name("kylinmask", slug)
            lib = vendor / "lib" / slug / name
            lib.parent.mkdir(parents=True)
            lib.write_bytes(b"staged-native-bytes")
            profile = vendor / "configs" / "profiles" / "logger-v1.json"
            profile.parent.mkdir(parents=True)
            profile.write_text('{"profile":"logger-v1"}', encoding="utf-8")
            original = mc.VENDOR_MASK
            mc.VENDOR_MASK = vendor
            try:
                staged = mc.stage_modules(temp_root / "build" / slug / "release", slug, require_mask=True)
            finally:
                mc.VENDOR_MASK = original
            mask = staged["modules"]["kylinmask"]
            self.assertTrue(mask["path"].is_file())
            self.assertEqual(mask["sha256"], mc.sha256_file(lib))
            self.assertTrue(staged["profile"].is_file())
            self.assertEqual(len(staged["profiles"]), 2)
            for profile in staged["profiles"]:
                self.assertTrue(profile.is_file())
            self.assertEqual(staged["profiles"][1],
                             staged["bundle_dir"] / "share" / "kylinmask" / "logger-v1.json")
            self.assertEqual(staged["bundle_dir"].name, "bin")

    def test_missing_required_module_is_actionable(self):
        with tempfile.TemporaryDirectory(prefix="kylinlogger-module-test-") as temp:
            temp_root = Path(temp)
            original = mc.VENDOR_MASK
            mc.VENDOR_MASK = temp_root / "absent"
            try:
                with self.assertRaises(FileNotFoundError) as caught:
                    mc.stage_modules(temp_root / "build", "windows-x64", require_mask=True)
            finally:
                mc.VENDOR_MASK = original
            self.assertIn("kylinmask_unavailable", str(caught.exception))
            self.assertIn("scripts/build.py deps", str(caught.exception))

    def test_unsupported_platform_slice_does_not_crash_staging(self):
        with tempfile.TemporaryDirectory(prefix="kylinlogger-module-test-") as temp:
            temp_root = Path(temp)
            original = mc.VENDOR_MASK
            mc.VENDOR_MASK = temp_root / "absent"
            try:
                staged = mc.stage_modules(temp_root / "build", "ohos-arm64")
            finally:
                mc.VENDOR_MASK = original
            self.assertEqual(staged["modules"], {})
            self.assertIsNone(staged.get("profile"))
            with self.assertRaises(FileNotFoundError) as caught:
                with tempfile.TemporaryDirectory(prefix="kylinlogger-module-test-") as required:
                    original = mc.VENDOR_MASK
                    mc.VENDOR_MASK = Path(required) / "absent"
                    try:
                        mc.stage_modules(Path(required) / "build", "ohos-arm64", require_mask=True)
                    finally:
                        mc.VENDOR_MASK = original
            self.assertIn("kylinmask_unavailable", str(caught.exception))

    def test_strict_staging_requires_the_mask_profile(self):
        import build
        with tempfile.TemporaryDirectory(prefix="kylinlogger-module-test-") as temp:
            temp_root = Path(temp)
            vendor = temp_root / "vendor" / "kylinmask"
            slug = "windows-x64"
            name = mc.native_file_name("kylinmask", slug)
            native = vendor / "lib" / slug / name
            native.parent.mkdir(parents=True)
            native.write_bytes(b"native-without-profile")
            original = mc.VENDOR_MASK
            mc.VENDOR_MASK = vendor
            try:
                with self.assertRaises(SystemExit):
                    build._stage_module_bundle(temp_root / "bundle", slug, None, strict=True)
            finally:
                mc.VENDOR_MASK = original

    def test_e2e_manifests_do_not_set_module_locations(self):
        for path in sorted((ROOT / "test" / "e2e" / "samples").glob("*/sample.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            for passage in data.get("passes", []):
                for key in (passage.get("env") or {}):
                    self.assertNotIn(key, MODULE_VARS, "%s sets %s" % (path, key))

    def test_e2e_scripts_and_ci_do_not_set_module_locations(self):
        sources = sorted((ROOT / "test" / "e2e" / "samples").rglob("*.py"))
        sources += sorted((ROOT / ".github" / "workflows").glob("*.yml"))
        for path in sources:
            text = path.read_text(encoding="utf-8", errors="ignore")
            for key in MODULE_VARS:
                self.assertNotIn("%s=" % key, text, "%s sets %s" % (path, key))
                self.assertNotIn('"%s"' % key, text, "%s uses %s" % (path, key))
                self.assertNotIn("'%s'" % key, text, "%s uses %s" % (path, key))

    def test_conformance_fixture_has_no_module_env(self):
        text = (ROOT / "test" / "fixtures" / "conformance.json").read_text(encoding="utf-8")
        for key in MODULE_VARS:
            self.assertNotIn('"%s"' % key, text)

    def test_build_test_env_is_clean(self):
        import build
        base = {key: "/injected" for key in MODULE_VARS}
        base["KYLIN_LOG_LEVEL"] = "debug"
        clean = build._clean_env(base)
        for key in MODULE_VARS:
            self.assertNotIn(key, clean)
        self.assertEqual(clean["KYLIN_LOG_LEVEL"], "debug")

    def test_wrappers_do_not_read_module_location_vars(self):
        for path in sorted((ROOT / "wrappers").rglob("*")):
            if path.suffix not in {".py", ".mjs", ".rs", ".dart", ".java"}:
                continue
            if "native" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for key in MODULE_VARS:
                self.assertNotIn('"%s"' % key, text, "%s reads %s" % (path, key))
                self.assertNotIn("'%s'" % key, text, "%s reads %s" % (path, key))


if __name__ == "__main__":
    unittest.main()
