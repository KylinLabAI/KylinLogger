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

    def test_ios_mask_contract_matches_the_published_static_slice(self):
        # KylinMask publishes ios-arm64 as a static archive (+ XCFramework);
        # iOS has no dlopenable libkylinmask.dylib, so strict staging must
        # look for libkylinmask.a (the same naming as the iOS core slice).
        self.assertEqual(mc.native_file_name("kylinmask", "ios-arm64"), "libkylinmask.a")

    def test_stage_modules_copies_mask_and_profiles(self):
        with tempfile.TemporaryDirectory(prefix="kylinlogger-module-test-") as temp:
            temp_root = Path(temp)
            vendor = temp_root / "vendor" / "kylinmask"
            slug = "windows-x64"
            name = mc.native_file_name("kylinmask", slug)
            lib = vendor / "lib" / slug / name
            lib.parent.mkdir(parents=True)
            lib.write_bytes(b"staged-native-bytes")
            profile = temp_root / "configs" / "profiles" / "logger-v1.json"
            profile.parent.mkdir(parents=True)
            profile.write_text('{"profile":"logger-v1"}', encoding="utf-8")
            original = mc.VENDOR_MASK
            original_profile = mc.PROFILE_PATH
            mc.VENDOR_MASK = vendor
            mc.PROFILE_PATH = profile
            try:
                staged = mc.stage_modules(temp_root / "build" / slug / "release", slug, require_mask=True)
            finally:
                mc.VENDOR_MASK = original
                mc.PROFILE_PATH = original_profile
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
            original_profile = mc.PROFILE_PATH
            mc.VENDOR_MASK = vendor
            mc.PROFILE_PATH = temp_root / "absent" / "logger-v1.json"
            try:
                with self.assertRaises(SystemExit):
                    build._stage_module_bundle(temp_root / "bundle", slug, None, strict=True)
            finally:
                mc.VENDOR_MASK = original
                mc.PROFILE_PATH = original_profile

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


    def test_cross_target_slot_is_pulled_when_host_only_install_misses_it(self):
        import build
        with tempfile.TemporaryDirectory(prefix="kylinlogger-slot-test-") as temp:
            temp_root = Path(temp)
            (temp_root / "kylinartifacts.json").write_text(
                json.dumps({"dependencies": [{"product": "kylinmask",
                                             "version": "v0.1.6",
                                             "link": "vendor/kylinmask"}]}),
                encoding="utf-8")
            (temp_root / "kylinartifacts.lock").write_text(
                json.dumps({"dependencies": [{"product": "kylinmask",
                                              "version": "v0.1.6",
                                              "store_entry": "store/kylinmask/v0.1.6"}]}),
                encoding="utf-8")
            store = temp_root / "store"
            cli = temp_root / "kyart.py"
            original_root = build.REPO_ROOT
            original_run = build.run
            original_store = os.environ.get("KYLIN_ARTIFACTS_STORE")
            os.environ["KYLIN_ARTIFACTS_STORE"] = str(store)
            calls = []
            build.REPO_ROOT = temp_root
            build.run = lambda cmd, cwd=None: calls.append(cmd) or 0
            try:
                build._ensure_target_module_slot(cli, "darwin-arm64")
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0][2:], ["pull", "--product", "kylinmask",
                                                "--version", "v0.1.6",
                                                "--platform", "darwin-arm64"])
                native = store / "store/kylinmask/v0.1.6/lib/darwin-arm64/libkylinmask.dylib"
                native.parent.mkdir(parents=True)
                native.write_bytes(b"materialized")
                calls.clear()
                build._ensure_target_module_slot(cli, "darwin-arm64")
                self.assertEqual(calls, [])
                calls.clear()
                build._ensure_target_module_slot(cli, "ohos-arm64")
                self.assertEqual(calls, [])
            finally:
                build.REPO_ROOT = original_root
                build.run = original_run
                if original_store is None:
                    os.environ.pop("KYLIN_ARTIFACTS_STORE", None)
                else:
                    os.environ["KYLIN_ARTIFACTS_STORE"] = original_store


    def test_restore_declared_dependencies_respects_skip_and_pulls_cross_slot(self):
        import build
        with tempfile.TemporaryDirectory(prefix="kylinlogger-restore-test-") as temp:
            temp_root = Path(temp)
            (temp_root / "kylinartifacts.json").write_text(
                json.dumps({"schema_version": "1.0.0", "dependencies": [
                    {"product": "kylinmask", "version": "v0.1.6", "link": "vendor/kylinmask"}]}),
                encoding="utf-8")
            (temp_root / "kylinartifacts.lock").write_text(json.dumps({
                "schema_version": "2.0.0", "dependencies": [{
                    "product": "kylinmask", "version": "v0.1.6", "platform": "auto",
                    "link": "vendor/kylinmask", "link_mode": "softlink",
                    "store_entry": "store/kylinmask/v0.1.6", "direct": True,
                    "platforms": {"darwin-x64": {"sha256": "0" * 64,
                                                 "slots": ["darwin-x64"]}}}]}), encoding="utf-8")
            store = temp_root / "store"
            entry = store / "store/kylinmask/v0.1.6"
            host_native = entry / "lib/darwin-x64/libkylinmask.dylib"
            host_native.parent.mkdir(parents=True)
            host_native.write_bytes(b"host-native")
            (entry / ".kyart-store.json").write_text(json.dumps({
                "slots": {"darwin-x64": {"sha256": "0" * 64}}}), encoding="utf-8")
            vendor = temp_root / "vendor/kylinmask"
            vendor.parent.mkdir(parents=True, exist_ok=True)
            vendor.symlink_to(store / "store/kylinmask/v0.1.6")
            original_root = build.REPO_ROOT
            original_run = build.run
            original_cli = build.kyart_cli
            original_host = build.host_native
            original_store = os.environ.get("KYLIN_ARTIFACTS_STORE")
            os.environ["KYLIN_ARTIFACTS_STORE"] = str(store)
            calls = []
            cli_calls = []
            build.REPO_ROOT = temp_root
            build.host_native = lambda: "darwin-x64"
            build.run = lambda cmd, cwd=None: calls.append(cmd) or 0
            build.kyart_cli = lambda explicit_dir=None: (cli_calls.append(explicit_dir) or (store, Path("kyart.py")))
            try:
                # Proven-ready tree without a cross target: no KyArt resolution.
                self.assertEqual(build.restore_declared_dependencies(), 0)
                self.assertEqual(cli_calls, [])
                # --skip-install must never resolve KyArt even for a missing cross slot.
                self.assertEqual(build.restore_declared_dependencies(
                    skip_install=True, target_platform="darwin-arm64"), 0)
                self.assertEqual(cli_calls, [])
                self.assertEqual(calls, [])
                # Ready tree WITH a missing cross target: pull that slot only.
                self.assertEqual(build.restore_declared_dependencies(
                    target_platform="darwin-arm64"), 0)
                self.assertEqual(len(cli_calls), 1)
                self.assertEqual(calls[0][2:], ["pull", "--product", "kylinmask",
                                                "--version", "v0.1.6",
                                                "--platform", "darwin-arm64"])
                # Invalid slug must not reach the filesystem or KyArt argv.
                calls.clear(); cli_calls.clear()
                self.assertEqual(build.restore_declared_dependencies(
                    target_platform="darwin-../../foo"), 0)
                self.assertEqual(cli_calls, [])
                self.assertEqual(calls, [])
                calls.clear(); cli_calls.clear()
                build._ensure_target_module_slot(Path("kyart.py"), "ios-sim-x64")
                self.assertEqual(cli_calls, [])
                self.assertEqual(calls, [])
            finally:
                build.REPO_ROOT = original_root
                build.run = original_run
                build.kyart_cli = original_cli
                build.host_native = original_host
                if original_store is None:
                    os.environ.pop("KYLIN_ARTIFACTS_STORE", None)
                else:
                    os.environ["KYLIN_ARTIFACTS_STORE"] = original_store


if __name__ == "__main__":
    unittest.main()
