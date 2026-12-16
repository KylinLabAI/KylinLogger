#!/usr/bin/env python3
"""Offline regression tests for the SDK's published contracts (TODO-001).

These tests assert the additive-only public surface described by
`kylin-sdk-architecture.md` sections 2.2, 7.1, 7.3 and 8. They are pure local
checks: no network, no KylinArtifacts access, no toolchain, no wall clock.

Run from the repo root:

    python3 -m unittest discover -s test/unit -v
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import re
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HEADER = REPO_ROOT / "include" / "kylinlogger.h"
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build.py"
LOCK = REPO_ROOT / "kylinartifacts.lock"

# The frozen C ABI v1 surface: full normalized prototypes, not just symbol names.
# A return-type or parameter change is caught here and forces
# KYLOGGER_ABI_VERSION_MAJOR to be bumped together with a reviewed case set.
ABI_V1_PROTOTYPES = {
    "kylinlogger_version": "const char *kylinlogger_version(void)",
    "kylinlogger_propagation_header": "const char *kylinlogger_propagation_header(void)",
    "kylinlogger_create": "KylinLoggerHandle *kylinlogger_create(const char *options_json)",
    "kylinlogger_destroy": "void kylinlogger_destroy(KylinLoggerHandle *h)",
    "kylinlogger_log": (
        "int32_t kylinlogger_log(KylinLoggerHandle *h, const char *level, "
        "const char *component, const char *message, const char *fields_json)"
    ),
    "kylinlogger_child": (
        "KylinLoggerHandle *kylinlogger_child(KylinLoggerHandle *h, const char *component)"
    ),
    "kylinlogger_set_level": (
        "int32_t kylinlogger_set_level(KylinLoggerHandle *h, const char *level)"
    ),
    "kylinlogger_flush": "int32_t kylinlogger_flush(KylinLoggerHandle *h)",
    "kylinlogger_queue_dropped": (
        "uint64_t kylinlogger_queue_dropped(KylinLoggerHandle *h)"
    ),
    "kylinlogger_trace_push": (
        "int32_t kylinlogger_trace_push(const char *trace_id, const char *span_id)"
    ),
    "kylinlogger_trace_pop": "int32_t kylinlogger_trace_pop(void)",
    "kylinlogger_last_error_message": "char *kylinlogger_last_error_message(void)",
    "kylinlogger_free_string": "void kylinlogger_free_string(char *s)",
}

_PROTOTYPE_RE = re.compile(
    r"(?m)^([A-Za-z_][A-Za-z0-9_ *]*?\b(kylinlogger_[a-z0-9_]+)\s*\([^;]*?\))\s*;",
    re.S,
)


def _load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _load_build_module():
    return _load_script("kylinlogger_build", BUILD_SCRIPT)


def _declarations(text):
    """Normalized full prototypes declared in the header, ignoring prose."""
    without_comments = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return {
        match.group(2): " ".join(match.group(1).split())
        for match in _PROTOTYPE_RE.finditer(without_comments)
    }


class AbiSurfaceTest(unittest.TestCase):
    def test_surface_is_frozen_at_major_1(self):
        text = HEADER.read_text(encoding="utf-8")
        self.assertIn("#define KYLOGGER_ABI_VERSION_MAJOR 1", text)
        self.assertEqual(_declarations(text), ABI_V1_PROTOTYPES)

    def test_a_signature_edit_would_be_caught(self):
        # Guard the guard: prove the comparison is sensitive to a parameter change.
        original = HEADER.read_text(encoding="utf-8")
        edited = original.replace("const char *fields_json)", "const char *fields_json, size_t n)")
        self.assertNotEqual(_declarations(edited), ABI_V1_PROTOTYPES)

    def test_threading_and_byte_length_contract_is_documented(self):
        text = HEADER.read_text(encoding="utf-8")
        self.assertIn("KylinLoggerHandle is Send", text)
        self.assertIn("safe to call concurrently", text)
        self.assertIn("explicit byte lengths", text)


class ManifestContractTest(unittest.TestCase):
    def test_deps_pins_the_closure_with_a_frozen_install(self):
        # The consumer is `scripts/build.py deps`, and it must always be the FROZEN
        # form: the committed lock is the source of truth, so a plain (non-frozen)
        # install — which re-resolves and rewrites the lock — must never appear.
        build = _load_build_module()
        source = (inspect.getsource(build.cmd_deps)
                  + inspect.getsource(build.restore_declared_dependencies))
        self.assertIn('"install", "--frozen"', source)
        self.assertNotIn("scripts/pull-", source)

    def test_committed_lock_carries_a_per_platform_proof(self):
        # Schema 2.0.0: `platform` is the POLICY ("auto" lets each OS append its own
        # key), and the resolution proof is a 64-hex sha256 under `platforms`. What
        # must never happen is an entry that carries no checksum proof at all.
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
        self.assertEqual(lock["schema_version"], "2.0.0")
        for dep in lock["dependencies"]:
            self.assertFalse(Path(dep["link"]).is_absolute())
            self.assertTrue(dep["platforms"], "lock entry without a platform proof")
            for platform, entry in dep["platforms"].items():
                self.assertRegex(platform, r"^(any|[a-z0-9]+-[a-z0-9]+)$")
                self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")


class AssetSizeGateTest(unittest.TestCase):
    def test_limit_is_the_architecture_contract(self):
        self.assertEqual(_load_build_module().MAX_ASSET_BYTES, 2 * 1024 ** 3)

    def test_oversized_asset_is_refused(self):
        module = _load_build_module()
        with tempfile.TemporaryDirectory() as tmp:
            asset = Path(tmp) / "kylinlogger-v1.0.0-darwin-arm64.tar.gz"
            asset.write_bytes(b"x" * 16)
            self.assertEqual(module.assert_asset_size(asset, limit=16), 16)
            with self.assertRaises(SystemExit):
                module.assert_asset_size(asset, limit=15)

    def test_package_collection_path_is_gated(self):
        # Freeze the wiring: cmd_package must use the gated collector, and the
        # collector itself must refuse an oversized delivery-ready asset.
        module = _load_build_module()
        self.assertIn("collect_delivery_assets(", inspect.getsource(module.cmd_package))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "pkg"
            pkg.mkdir()
            (pkg / "kylinlogger-v1.0.0-darwin-arm64.tar.gz").write_bytes(b"x" * 8)
            self.assertEqual(len(module.collect_delivery_assets(root, limit=16)), 1)
            (pkg / "kylinlogger-v1.0.0-linux-x64.tar.gz").write_bytes(b"y" * 17)
            with self.assertRaises(SystemExit):
                module.collect_delivery_assets(root, limit=16)


if __name__ == "__main__":
    unittest.main()
