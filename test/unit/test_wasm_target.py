#!/usr/bin/env python3
"""Offline regression tests for the wasm32 core target (TODO-002).

The end-to-end proof is the single build entry:
`python3 scripts/build.py build --platform wasm32 --lang rust --strict`.
These unit tests freeze the target registration and the cfg seams so a drift
back to "wasm32 is build-stage-only and cannot be produced" is caught without
a browser, a device or a network.

    python3 -m unittest discover -s test/unit -v
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build.py"


def _build_module():
    spec = importlib.util.spec_from_file_location("kylinlogger_build_wasm", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class WasmTargetRegistrationTest(unittest.TestCase):
    def setUp(self):
        self.build = _build_module()

    def test_target_is_registered_and_producible(self):
        self.assertEqual(self.build.WASM_PLATFORM, "wasm32")
        self.assertEqual(self.build.WASM_TRIPLE, "wasm32-unknown-unknown")
        self.assertEqual(self.build.WASM_ASSET_PLATFORM, "any")
        self.assertIn("wasm32", self.build.PLATFORM_SLUGS)
        self.assertIn("wasm32", self.build.PRODUCIBLE_SLUGS)
        self.assertIn("wasm32", self.build.HOST_MATRIX["darwin"])
        self.assertIn("wasm32", self.build.HOST_MATRIX["linux"])
        # The slug stays build-stage-only: it must NEVER enter an asset name.
        self.assertIn("wasm32", self.build.BUILD_STAGE_ONLY)
        self.build._assert_producible("wasm32")

    def test_build_resolves_the_real_rust_target(self):
        self.assertEqual(self.build._rust_triple("wasm32"), "wasm32-unknown-unknown")
        self.assertEqual(self.build._core_lib_names("wasm32")[0], "kylinlogger.wasm")
        self.assertEqual(
            self.build.asset_name("v0.1.0", "any", ".tar.gz"),
            "kylinlogger-v0.1.0-any.tar.gz",
        )

    def test_single_build_entry_routes_wasm32_to_the_core_builder(self):
        source = inspect.getsource(self.build.cmd_build)
        core_source = inspect.getsource(self.build._build_core_package)
        self.assertIn("run_step(", source)
        self.assertIn("_build_wasm_core_package(root, config, version)", core_source)
        wasm_source = inspect.getsource(self.build._build_wasm_core_package)
        self.assertIn("_build_core(root / \"obj\" / \"cargo\", WASM_PLATFORM, config)",
                      wasm_source)
        self.assertIn("asset_name(version, WASM_ASSET_PLATFORM", wasm_source)

    def test_asset_name_is_contract_legal_and_wasm32_never_leaks(self):
        module = _build_module()
        name = module.asset_name("v0.1.0", "any", ".tar.gz")
        match = module.ASSET_NAME_RE.match(name)
        self.assertIsNotNone(match)
        self.assertEqual(match.group("platform"), "any")
        self.assertIsNone(match.group("language"))
        self.assertIsNotNone(module.STORE_SLOT_RE.fullmatch("any"))
        with self.assertRaises(SystemExit):
            module.asset_name("v0.1.0", "wasm32", ".tar.gz")

    def test_wasm_package_really_contains_the_wasm_library(self):
        # Behavioural: call the real packaging function with only the cargo
        # invocation mocked out, then inspect the produced archive.
        module = _build_module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifact_dir = root / "obj" / "cargo" / "wasm32-unknown-unknown" / "release"
            artifact_dir.mkdir(parents=True)
            wasm = artifact_dir / "kylinlogger.wasm"
            wasm.write_bytes(b"\x00asm\x01\x00\x00\x00")
            (artifact_dir / "libkylinlogger.a").write_bytes(b"!<arch>\n")
            with mock.patch.object(module, "_build_core", return_value=wasm):
                module._build_wasm_core_package(root, "release", "v0.1.0")
            asset = root / "pkg" / "kylinlogger-v0.1.0-any.tar.gz"
            self.assertTrue(asset.is_file())
            with tarfile.open(asset, "r:gz") as archive:
                names = archive.getnames()
                self.assertIn("lib/wasm32/kylinlogger.wasm", names)
                self.assertIn("lib/wasm32/libkylinlogger.a", names)
                self.assertIn("include/kylinlogger.h", names)
                meta = json.loads(archive.extractfile("kylinlogger.json").read())
            self.assertEqual(meta["platforms"], ["any"])
            self.assertEqual(meta["product"], "kylinlogger")
            self.assertTrue(any(f["path"] == "lib/wasm32/kylinlogger.wasm"
                                for f in meta["files"]))

    def test_wasm32_is_not_silently_smoke_tested_on_the_host(self):
        # A `.wasm` cannot be dlopened by the host's Rust smoke. `test --platform
        # wasm32` must not fall through into `_test_rust`.
        module = _build_module()
        # run_step dispatches through TEST_STEPS (bound at import time), so the
        # dictionary entry — not the module attribute — is what must be watched.
        sentinel = mock.MagicMock()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(module.TEST_STEPS, {"rust": sentinel}):
                module.run_step("rust", "test", Path(tmp), "wasm32", "release",
                                "v0.1.0", strict=False)
                sentinel.assert_not_called()
            with mock.patch.dict(module.TEST_STEPS, {"rust": sentinel}):
                with self.assertRaises(SystemExit):
                    module.run_step("rust", "test", Path(tmp), "wasm32", "release",
                                    "v0.1.0", strict=True)


class WasmCoreCfgSeamTest(unittest.TestCase):
    def test_libloading_is_a_host_only_dependency(self):
        cargo = (REPO_ROOT / "core" / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn("[target.'cfg(not(target_arch = \"wasm32\"))'.dependencies]", cargo)
        self.assertIn("libloading", cargo)

    def test_redaction_sink_compiles_out_the_loader_on_wasm32(self):
        source = (REPO_ROOT / "core" / "src" / "redaction_sink.rs").read_text(encoding="utf-8")
        self.assertIn('#[cfg(not(target_arch = "wasm32"))]\nmod native {', source)
        self.assertIn("use libloading::{Library, Symbol};", source)
        self.assertIn("fn mask(&self, env: &Envelope) -> Option<Envelope>", source)

    def test_queue_has_a_thread_free_wasm_path_and_keeps_the_native_worker(self):
        source = (REPO_ROOT / "core" / "src" / "async_queue.rs").read_text(encoding="utf-8")
        self.assertIn('#[cfg(not(target_arch = "wasm32"))]\n    fn spawn_worker(', source)
        self.assertIn('#[cfg(target_arch = "wasm32")]\n    fn drain_pending(', source)
        self.assertIn("std::thread::Builder::new()", source)


if __name__ == "__main__":
    unittest.main()
