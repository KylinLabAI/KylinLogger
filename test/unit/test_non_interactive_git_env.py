"""Hermetic TODO-027 contract tests for KylinLogger's dependency bootstrap.

All filesystem I/O uses temp directories and all subprocesses are mocked. The
suite covers the scoped Git environment, redaction, lock-verified readiness,
force/skip decisions, real build.py call sites, CI wiring and operator docs.
"""
import argparse
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILD = load("kylinlogger_build", "scripts/build.py")
WRAPPER = load("kylinlogger_with_git_env", "scripts/with_git_env.py")
MODULES = (BUILD, WRAPPER)


@contextmanager
def clean_git_env(**extra):
    """Isolate a test from ambient CI GIT_CONFIG_* entries and the opt-out."""
    with mock.patch.dict(os.environ, {}, clear=False):
        for key in list(os.environ):
            if key.startswith("GIT_CONFIG_") or key == "KYLIN_ALLOW_GUI_CRED":
                os.environ.pop(key, None)
        os.environ.update(extra)
        yield


class EnvTests(unittest.TestCase):
    def test_append_preserves_existing_pairs_at_next_free_index(self):
        env = {
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "http.proxy",
            "GIT_CONFIG_VALUE_0": "http://proxy.invalid",
            "GIT_CONFIG_KEY_1": "https.proxy",
            "GIT_CONFIG_VALUE_1": "http://proxy.invalid",
        }
        for module in MODULES:
            with self.subTest(module=module.__name__):
                got = module.non_interactive_git_env(dict(env), allow_gui_cred=False)
                self.assertEqual(got["GIT_CONFIG_COUNT"], "3")
                self.assertEqual(got["GIT_CONFIG_KEY_0"], "http.proxy")
                self.assertEqual(got["GIT_CONFIG_VALUE_0"], "http://proxy.invalid")
                self.assertEqual(got["GIT_CONFIG_KEY_1"], "https.proxy")
                self.assertEqual(got["GIT_CONFIG_VALUE_1"], "http://proxy.invalid")
                self.assertEqual(got["GIT_CONFIG_KEY_2"], "credential.helper")
                self.assertEqual(got["GIT_CONFIG_VALUE_2"], "")
                self.assertEqual(got["GIT_TERMINAL_PROMPT"], "0")

    def test_opt_out_removes_only_static_empty_helpers(self):
        env = {
            "GIT_CONFIG_COUNT": "3",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "credential.helper",
            "GIT_CONFIG_VALUE_1": "manager",
            "GIT_CONFIG_KEY_2": "url.https://oauth2:REDACTED@gitee.com/.insteadOf",
            "GIT_CONFIG_VALUE_2": "https://gitee.com/",
        }
        for module in MODULES:
            with self.subTest(module=module.__name__):
                got = module.non_interactive_git_env(dict(env), allow_gui_cred=True)
                self.assertEqual(got["GIT_CONFIG_COUNT"], "2")
                self.assertEqual(got["GIT_CONFIG_KEY_0"], "credential.helper")
                self.assertEqual(got["GIT_CONFIG_VALUE_0"], "manager")
                self.assertEqual(got["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_KEY_2"])
                self.assertEqual(got["GIT_TERMINAL_PROMPT"], "0")
                self.assertNotIn("", got.values())

    def test_ambient_opt_out_is_honoured_but_can_be_overridden(self):
        with clean_git_env(**{
            "KYLIN_ALLOW_GUI_CRED": "1",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
        }):
            got = WRAPPER.non_interactive_git_env()
            self.assertEqual(got["GIT_CONFIG_COUNT"], "0")
            self.assertNotIn("GIT_CONFIG_KEY_0", got)
            self.assertEqual(
                WRAPPER.non_interactive_git_env(allow_gui_cred=False)[
                    "GIT_CONFIG_KEY_0"], "credential.helper")

    def test_cli_wrapper_runs_the_command_with_scoped_env(self):
        with clean_git_env(), \
                mock.patch.object(WRAPPER.sys, "argv",
                                  ["with_git_env.py", "git", "clone", "x", "y"]), \
                mock.patch.object(WRAPPER.subprocess, "run",
                                  return_value=mock.Mock(
                                      returncode=7, stdout="", stderr="")) as proc:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    WRAPPER.main()
            self.assertEqual(caught.exception.code, 7)
            env = proc.call_args.kwargs["env"]
            self.assertEqual(env["GIT_CONFIG_KEY_0"], "credential.helper")
            self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
            self.assertEqual(proc.call_args.kwargs["stdout"], subprocess.PIPE)
            self.assertEqual(proc.call_args.kwargs["stderr"], subprocess.PIPE)

    def test_cli_wrapper_redacts_url_tokens_in_child_output(self):
        with clean_git_env(), \
                mock.patch.object(WRAPPER.sys, "argv",
                                  ["with_git_env.py", "git", "clone", "x", "y"]), \
                mock.patch.object(WRAPPER.subprocess, "run",
                                  return_value=mock.Mock(
                                      returncode=3, stdout="",
                                      stderr="fatal: https://oauth2:SECRET_TOKEN@gitee.com/x denied")), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as caught:
                WRAPPER.main()
            self.assertEqual(caught.exception.code, 3)
        self.assertNotIn("SECRET_TOKEN", stderr.getvalue())
        self.assertIn("***@", stderr.getvalue())

    def test_linux_arm64_host_mapping_is_shared(self):
        with mock.patch.object(BUILD.platform_mod, "system", return_value="Linux"), \
                mock.patch.object(BUILD.platform_mod, "machine", return_value="aarch64"):
            self.assertEqual(BUILD.host_native(), "linux-arm64")
            self.assertEqual(WRAPPER.host_native(), "linux-arm64")
            self.assertEqual(BUILD.root_readiness_kwargs()["host"], "linux-arm64")


class RedactionTests(unittest.TestCase):
    def test_url_userinfo_and_secret_shapes_are_masked(self):
        samples = (
            "fatal: https://oauth2:SECRET_TOKEN@gitee.com/x failed",
            "Authorization: Bearer SECRET_TOKEN",
            "AUTH=token SECRET_TOKEN",
            "authorization: Basic SECRET_TOKEN",
            '"GITHUB_TOKEN": "Bearer SECRET_TOKEN"',
            "'api_key': 'oauth SECRET_TOKEN'",
            'PASSWORD="SECRET_TOKEN"',
            "X-API-KEY: oauth SECRET_TOKEN",
            "CLIENT_SECRET=SECRET_TOKEN",
            "GITHUB_TOKEN=SECRET_TOKEN",
            "token=SECRET_TOKEN",
        )
        for sample in samples:
            with self.subTest(sample=sample):
                masked = WRAPPER.redact_process_output(sample)
                self.assertNotIn("SECRET_TOKEN", masked)
                self.assertIn("***", masked)
        self.assertNotIn(
            "oauth2:SECRET_TOKEN",
            WRAPPER.redact_process_output(
                "https://oauth2:SECRET_TOKEN@gitee.com/x"))

    def test_limit_applies_to_the_replayed_tail(self):
        text = "prefix " + ("x" * 300) + " TOKEN=SECRET_TOKEN"
        masked = WRAPPER.redact_process_output(text, limit=40)
        self.assertLessEqual(len(masked), 40)
        self.assertNotIn("SECRET_TOKEN", masked)


HOST = "darwin-x64"
BUILD_PRODUCT = BUILD.PRODUCT
PRODUCT = "kylinmask"
VERSION = "v0.1.0-rc4"
SLOT = HOST
SHA = "eeacf06e06f74df752853e600f4fd107ba2b2fb1acdba54e415a122eada61c2b"
OTHER_SHA = "b" * 64


class ReadyTree:
    """A temp manifest/lock/store/vendor tree that proves its committed lock."""

    def __init__(self, root):
        self.root = Path(root)
        self.lock_dir = self.root / "lock"
        self.store = self.root / "store-root"
        self.repo = self.root / "repo"
        self.entry = self.store / "store" / PRODUCT / VERSION
        self.lock_dir.mkdir(parents=True)
        self.repo.mkdir(parents=True)
        slot_dir = self.entry / "lib" / SLOT
        slot_dir.mkdir(parents=True)
        (slot_dir / "libkylinmask.dylib").write_text("core bytes\n", encoding="utf-8")
        self.write_index()
        self.write_manifest()
        self.write_lock()
        (self.repo / "vendor").mkdir()
        self.link = self.repo / "vendor" / PRODUCT
        self.link_mode = self._make_vendor_link()

    def _make_vendor_link(self):
        """Symlink where permitted; otherwise an inode-identical hardlink mirror."""
        try:
            os.symlink(self.entry, self.link, target_is_directory=True)
            return "symlink"
        except (OSError, NotImplementedError, AttributeError):
            pass
        try:
            self.link.mkdir(parents=True, exist_ok=False)
            for source in self.entry.rglob("*"):
                target = self.link / source.relative_to(self.entry)
                if source.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                elif source.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.link(source, target)
            return "hardlink"
        except (OSError, NotImplementedError, AttributeError):
            raise unittest.SkipTest(
                "vendor provenance needs symlink or hardlink support")

    def write_index(self, slots=None):
        slots = slots if slots is not None else {SLOT: {"sha256": SHA}}
        payload = {"slots": slots}
        (self.entry / BUILD.SLOT_INDEX).write_text(
            json.dumps(payload), encoding="utf-8")

    def write_manifest(self, version=VERSION, dependencies="default"):
        deps = ([{"product": PRODUCT, "version": version,
                  "link": "vendor/%s" % PRODUCT}]
                if dependencies == "default" else dependencies)
        payload = {"schema_version": "1.0.0", "dependencies": deps}
        (self.lock_dir / BUILD.MANIFEST_NAME).write_text(
            json.dumps(payload), encoding="utf-8")

    def write_lock(self, version=VERSION, proof_sha=SHA, proof_slot=SLOT,
                   include_proof_slot=True, slots=None, resolved=True):
        proof = {"sha256": proof_sha, "slots": slots or [SLOT]}
        if include_proof_slot:
            proof["proof_slot"] = proof_slot
        payload = {
            "schema_version": "2.0.0",
            "dependencies": [{
                "product": PRODUCT, "version": version,
                "link": "vendor/%s" % PRODUCT, "link_mode": "softlink",
                "store_entry": "store/%s/%s" % (PRODUCT, version),
                "platforms": {HOST: proof},
            }],
        }
        if resolved:
            payload["resolved"] = [{
                "filename": "%s-%s-%s.tar.gz" % (PRODUCT, version, SLOT),
                "platform": SLOT, "sha256": SHA,
            }]
        (self.lock_dir / BUILD.LOCK_NAME).write_text(
            json.dumps(payload), encoding="utf-8")

    def kwargs(self):
        return {
            "manifest_path": self.lock_dir / BUILD.MANIFEST_NAME,
            "lock_path": self.lock_dir / BUILD.LOCK_NAME,
            "host": HOST, "store": self.store, "repo_root": self.repo,
        }

    def readiness(self):
        return WRAPPER.dependency_readiness(**self.kwargs())

    def action(self, force=False, skip=False):
        return WRAPPER.dependency_action(force, skip, **self.kwargs())


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = ReadyTree(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ready_tree_is_proven(self):
        self.assertEqual(self.tree.readiness(), (True, "ready"))

    def test_hardlink_vendor_mirror_is_proven_when_symlink_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("os.symlink", side_effect=OSError("symlink denied")):
            tree = ReadyTree(tmp)
            self.assertEqual(tree.link_mode, "hardlink")
            self.assertEqual(tree.readiness(), (True, "ready"))

    def test_missing_declarations_are_vacuously_ready_but_null_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ready, reason = WRAPPER.dependency_readiness(
                manifest_path=root / "missing.json",
                lock_path=root / "missing.lock",
                host=HOST, store=root / "store", repo_root=root)
            self.assertTrue(ready)
            self.assertIn("no KylinArtifacts dependencies declared", reason)
        self.tree.write_manifest(dependencies=None)
        self.assertFalse(self.tree.readiness()[0])
        self.tree.write_manifest()
        lock = json.loads((self.tree.lock_dir / BUILD.LOCK_NAME).read_text(
            encoding="utf-8"))
        lock["resolved"] = None
        (self.tree.lock_dir / BUILD.LOCK_NAME).write_text(
            json.dumps(lock), encoding="utf-8")
        self.assertFalse(self.tree.readiness()[0])

    def test_missing_manifest_lock_and_store_fail_closed(self):
        (self.tree.lock_dir / BUILD.MANIFEST_NAME).unlink()
        self.assertFalse(self.tree.readiness()[0])
        self.tree.write_manifest()
        (self.tree.lock_dir / BUILD.LOCK_NAME).unlink()
        self.assertFalse(self.tree.readiness()[0])
        self.tree.write_lock()
        shutil.rmtree(self.tree.entry)
        self.assertFalse(self.tree.readiness()[0])

    def test_wrong_version_proof_sha_and_resolved_sha_fail_closed(self):
        self.tree.write_manifest(version="v9.9.9")
        self.assertIn("manifest pins", self.tree.readiness()[1])
        self.tree.write_manifest()
        self.tree.write_lock(proof_sha=OTHER_SHA)
        self.assertIn("sha256", self.tree.readiness()[1])
        self.tree.write_lock()
        lock = json.loads((self.tree.lock_dir / BUILD.LOCK_NAME).read_text(
            encoding="utf-8"))
        lock["resolved"][0]["sha256"] = OTHER_SHA
        (self.tree.lock_dir / BUILD.LOCK_NAME).write_text(
            json.dumps(lock), encoding="utf-8")
        self.assertIn("does not prove locked slot", self.tree.readiness()[1])

    def test_explicit_proof_slot_missing_from_index_fails_closed(self):
        self.tree.write_lock(proof_slot="wasm32")
        ready, reason = self.tree.readiness()
        self.assertFalse(ready)
        self.assertIn("declared proof slot", reason)
        self.assertIn("wasm32", reason)

    def test_undeclared_proof_slot_falls_back_to_host(self):
        self.tree.write_lock(include_proof_slot=False)
        self.assertEqual(self.tree.readiness(), (True, "ready"))

    def test_index_slot_bytes_and_vendor_link_fail_closed(self):
        self.tree.write_index({"linux-x64": {"sha256": SHA}})
        self.assertIn("lacks locked slot", self.tree.readiness()[1])
        self.tree.write_index()
        shutil.rmtree(self.tree.entry / "lib" / SLOT)
        self.assertIn("bytes missing", self.tree.readiness()[1])
        slot_dir = self.tree.entry / "lib" / SLOT
        slot_dir.mkdir(parents=True)
        (slot_dir / "libkylinmask.dylib").write_text("core bytes\n", encoding="utf-8")
        if self.tree.link.is_dir() and not self.tree.link.is_symlink():
            shutil.rmtree(self.tree.link)
        else:
            self.tree.link.unlink()
        shutil.copytree(self.tree.entry, self.tree.link)
        self.assertIn("does not resolve", self.tree.readiness()[1])

    def test_index_file_alone_is_not_slot_bytes(self):
        slot_dir = self.tree.entry / "lib" / SLOT
        for child in slot_dir.iterdir():
            child.unlink()
        (slot_dir / BUILD.SLOT_INDEX).write_text("{}\n", encoding="utf-8")
        self.assertFalse(WRAPPER._slot_present(self.tree.entry, SLOT))
        self.assertIsNone(WRAPPER._slot_anchor(self.tree.entry, SLOT))
        self.assertIn("bytes missing", self.tree.readiness()[1])

    def test_force_skip_and_conflict_decisions(self):
        self.assertEqual(self.tree.action(), ("skip", "ready"))
        self.assertEqual(self.tree.action(force=True)[0], "install")
        self.assertEqual(self.tree.action(skip=True)[0], "skip")
        self.assertIn("--skip-install", self.tree.action(skip=True)[1])
        with self.assertRaises(WRAPPER.ContractError):
            self.tree.action(force=True, skip=True)


class CallSiteTests(unittest.TestCase):
    def setUp(self):
        self._clean_env = clean_git_env()
        self._clean_env.__enter__()

    def tearDown(self):
        self._clean_env.__exit__(None, None, None)

    def test_run_scopes_and_captures_only_kyart_calls(self):
        proc = mock.Mock(returncode=0, stdout=(
            "install https://oauth2:SECRET_TOKEN@gitee.com/x\n"))
        with mock.patch.object(BUILD, "DRY_RUN", False), \
                mock.patch.object(BUILD.shutil, "which",
                                  return_value="/usr/bin/python"), \
                mock.patch.object(BUILD.subprocess, "run",
                                  return_value=proc) as run_mock, \
                redirect_stdout(io.StringIO()) as stdout:
            BUILD.run([sys.executable, "scripts/kyart.py", "install", "--frozen"])
        kwargs = run_mock.call_args.kwargs
        self.assertEqual(kwargs["env"]["GIT_CONFIG_KEY_0"], "credential.helper")
        self.assertEqual(kwargs["stdout"], subprocess.PIPE)
        self.assertNotIn("SECRET_TOKEN", stdout.getvalue())
        self.assertIn("***@", stdout.getvalue())
        proc.reset_mock()
        with mock.patch.object(BUILD, "DRY_RUN", False), \
                mock.patch.object(BUILD.shutil, "which",
                                  return_value="/usr/bin/python"), \
                mock.patch.object(BUILD.subprocess, "run",
                                  return_value=proc) as run_mock, \
                redirect_stdout(io.StringIO()):
            BUILD.run([sys.executable, "-c", "pass"])
        self.assertNotIn("stdout", run_mock.call_args.kwargs)
        self.assertNotIn("credential.helper",
                         str(run_mock.call_args.kwargs.get("env") or {}))

    def test_kyart_failure_artifact_is_redacted_and_in_system_temp(self):
        proc = mock.Mock(returncode=2, stdout=(
            "fatal: https://oauth2:SECRET_TOKEN@gitee.com/x failed"))
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(BUILD, "DRY_RUN", False), \
                    mock.patch.object(BUILD.shutil, "which",
                                      return_value="/usr/bin/python"), \
                    mock.patch.object(BUILD.subprocess, "run", return_value=proc), \
                    mock.patch.object(BUILD.tempfile, "gettempdir", return_value=tmp), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    BUILD.run([sys.executable, "scripts/kyart.py", "publish",
                               "--notes", "release note"])
            logs = list((Path(tmp) / BUILD_PRODUCT / "bootstrap-logs").glob("*.log"))
            self.assertEqual([path.name for path in logs], ["kyart-publish.log"])
            body = logs[0].read_text(encoding="utf-8")
            self.assertNotIn("SECRET_TOKEN", body)
            self.assertIn("***@", body)

    def test_provision_clone_is_scoped_and_redacts_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = mock.Mock(returncode=2, stderr=(
                "fatal: https://oauth2:SECRET_TOKEN@gitee.com/x denied"))
            with mock.patch.object(BUILD, "CACHE_ROOT", Path(tmp) / "cache"), \
                    mock.patch.object(BUILD, "DRY_RUN", False), \
                    mock.patch.object(BUILD.shutil, "which",
                                      return_value="/usr/bin/git"), \
                    mock.patch.object(BUILD, "KYLINARTIFACTS_REPO",
                                      "https://gitee.com/KylinLab/KylinArtifacts.git"), \
                    mock.patch.object(BUILD.subprocess, "run", return_value=proc) as run_mock, \
                    mock.patch.object(BUILD.tempfile, "gettempdir", return_value=tmp), \
                    redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    BUILD.provision_kyart()
            env = run_mock.call_args.kwargs["env"]
            self.assertEqual(env["GIT_CONFIG_KEY_0"], "credential.helper")
            body = (Path(tmp) / BUILD_PRODUCT / "bootstrap-logs"
                    / "kyart-tooling-clone.log").read_text(encoding="utf-8")
            self.assertNotIn("SECRET_TOKEN", body)
            self.assertIn("***@", body)

    def test_ready_tree_skips_before_kyart_or_git_resolution(self):
        with mock.patch.object(BUILD, "dependency_action",
                               return_value=("skip", "ready")), \
                mock.patch.object(BUILD, "kyart_cli",
                                  side_effect=AssertionError("tooling resolved")), \
                redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(BUILD.restore_declared_dependencies(), 0)
        self.assertIn("==> deps already satisfy %s; skip kyart install"
                      % BUILD.LOCK_LABEL, stdout.getvalue())

    def test_non_repo_cwd_cannot_fake_ready(self):
        """Root readiness must use REPO_ROOT, not a cwd with no manifest/lock."""
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            previous = Path.cwd()
            os.chdir(cwd)
            try:
                with mock.patch.object(WRAPPER, "host_native",
                                       return_value="darwin-arm64"), \
                        mock.patch.object(BUILD, "DRY_RUN", False), \
                        mock.patch.object(BUILD, "kyart_cli",
                                          return_value=(cwd, cwd / "kyart.py")) as cli, \
                        mock.patch.object(BUILD, "run", return_value=0) as run_mock, \
                        redirect_stdout(io.StringIO()) as stdout:
                    self.assertEqual(BUILD.restore_declared_dependencies(), 0)
            finally:
                os.chdir(previous)
            cli.assert_called_once_with(None)
            run_mock.assert_called_once()
            self.assertIn("restoring from", stdout.getvalue())
            self.assertNotIn("skip kyart install", stdout.getvalue())

    def test_unready_restore_uses_scoped_frozen_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli = Path(tmp) / "scripts" / "kyart.py"
            cli.parent.mkdir(parents=True)
            cli.write_text("pass\n", encoding="utf-8")
            with mock.patch.object(BUILD, "DRY_RUN", False), \
                    mock.patch.object(BUILD, "dependency_action",
                                      return_value=("install", "unit-unready")), \
                    mock.patch.object(BUILD, "kyart_cli", return_value=(Path(tmp), cli)), \
                    mock.patch.object(BUILD.shutil, "which",
                                      return_value="/usr/bin/python"), \
                    mock.patch.object(BUILD.subprocess, "run",
                                      return_value=mock.Mock(returncode=0, stdout="")) as run_mock, \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(BUILD.restore_declared_dependencies(strict=True), 0)
            argv = run_mock.call_args.args[0]
            self.assertIn("install", argv)
            self.assertIn("--frozen", argv)
            self.assertIn("--strict", argv)
            self.assertEqual(
                run_mock.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                "credential.helper")

    def test_explicit_skip_and_conflict_paths(self):
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(BUILD.restore_declared_dependencies(skip_install=True), 0)
        self.assertIn("--skip-install: kyart install skipped", stdout.getvalue())
        with redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit):
                BUILD.cmd_deps(argparse.Namespace(
                    force_install=True, skip_install=True, strict=False,
                    kylinartifacts_dir=None))
        self.assertIn("mutually exclusive", stderr.getvalue())

    def test_main_rejects_conflicting_flags_before_dispatch(self):
        with mock.patch.object(BUILD.sys, "argv",
                               ["build.py", "deps", "--force-install",
                                "--skip-install"]), \
                redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as caught:
                BUILD.main()
            self.assertEqual(caught.exception.code, 2)
        self.assertIn("mutually exclusive", stderr.getvalue())

    def test_restore_flags_are_registered_only_on_restore_commands(self):
        for command, handler in (("build", "cmd_build"), ("test", "cmd_test"),
                                 ("deps", "cmd_deps")):
            with self.subTest(command=command), \
                    mock.patch.object(BUILD.sys, "argv",
                                      ["build.py", command, "--force-install"]), \
                    mock.patch.object(BUILD, handler, return_value=0) as called:
                self.assertEqual(BUILD.main(), 0)
                called.assert_called_once()
        for command in ("clean", "package", "publish", "dev"):
            with self.subTest(command=command), \
                    mock.patch.object(BUILD.sys, "argv",
                                      ["build.py", command, "--force-install"]), \
                    redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as caught:
                    BUILD.main()
                self.assertEqual(caught.exception.code, 2)
            self.assertIn("unrecognized arguments", stderr.getvalue())

    def test_unit_gate_fails_loud_when_case_file_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(BUILD, "REPO_ROOT", Path(tmp)), \
                    mock.patch.object(BUILD, "run") as runner, \
                    redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as caught:
                    BUILD.run_python_unit_gate()
                self.assertEqual(caught.exception.code, 1)
            self.assertIn("test/unit/test_non_interactive_git_env.py", stderr.getvalue())
            runner.assert_not_called()

    def test_unit_gate_runs_committed_case_and_test_entry_wires_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = root / "test" / "unit" / "test_non_interactive_git_env.py"
            case.parent.mkdir(parents=True)
            case.write_text("pass\n", encoding="utf-8")
            with mock.patch.object(BUILD, "REPO_ROOT", root), \
                    mock.patch.object(BUILD, "run") as runner:
                BUILD.run_python_unit_gate()
            runner.assert_called_once_with(
                [BUILD.sys.executable, str(case)], cwd=str(root))
        args = argparse.Namespace(
            lang="none", strict=False, platform="auto", allow_cross=False,
            config="release", version="v0.1.0", force_install=False,
            skip_install=False)
        with mock.patch.object(BUILD, "run_python_unit_gate") as gate, \
                mock.patch.object(BUILD, "restore_declared_dependencies"), \
                mock.patch.object(BUILD, "select_langs", return_value=[]), \
                mock.patch.object(BUILD, "resolve_platform",
                                  return_value="darwin-arm64"), \
                mock.patch.object(BUILD, "ensure_layout",
                                  return_value=Path("unused")), \
                mock.patch.object(BUILD, "resolve_version", return_value="v0.1.0"), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(BUILD.cmd_test(args), 0)
        gate.assert_called_once_with()


class ContractTests(unittest.TestCase):
    GITHUB = (
        ".github/workflows/ci.yml",
        ".github/workflows/release.yml",
        ".github/workflows/e2e-verify.yml",
    )
    WOODPECKER = (
        ".woodpecker/ci-hub.yaml",
        ".woodpecker/release-hub.yaml",
    )

    def test_ci_git_and_kyart_steps_use_wrapper_without_global_helper(self):
        for rel in self.GITHUB + self.WOODPECKER:
            text = (ROOT / rel).read_text(encoding="utf-8")
            with self.subTest(path=rel):
                clone_lines = [
                    line for line in text.splitlines()
                    if "git clone" in line and not line.lstrip().startswith("#")]
                self.assertTrue(clone_lines)
                for line in clone_lines:
                    self.assertIn("with_git_env.py", line)
                    self.assertNotIn("${GH_TOKEN}@", line)
                    self.assertNotIn("$${GITEE_RELEASE_TOKEN}@", line)
                guard_lines = [line for line in text.splitlines()
                               if "kyart.py\" guard" in line or "kyart.py guard" in line]
                for line in guard_lines:
                    self.assertIn("with_git_env.py", line)
                self.assertNotIn("git config --global credential.helper", text)
                # No step here uses gh auth setup-git or a static helper;
                # token rewrites work with the default empty helper.
                self.assertNotIn("gh auth setup-git", text)
                self.assertNotIn("KYLIN_ALLOW_GUI_CRED", text)

    @staticmethod
    def _top_level_env(text):
        lines, inside = [], False
        for line in text.splitlines():
            if line == "env:":
                inside = True
                continue
            if inside and line and not line.startswith("  "):
                break
            if inside:
                lines.append(line)
        return "\n".join(lines)

    @staticmethod
    def _job_blocks(text):
        blocks, name, current = {}, None, []
        for line in text.splitlines():
            match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
            if match:
                if name:
                    blocks[name] = "\n".join(current)
                name, current = match.group(1), [line]
            elif name:
                current.append(line)
        if name:
            blocks[name] = "\n".join(current)
        return blocks

    def test_ci_token_rewrite_is_step_scoped_only(self):
        key = ("GIT_CONFIG_KEY_0: url.https://x-access-token:"
               "${{ secrets.GH_CI_PUBLIC_TOKEN }}@github.com/.insteadOf")
        value = "GIT_CONFIG_VALUE_0: https://github.com/"
        for rel in self.GITHUB:
            text = (ROOT / rel).read_text(encoding="utf-8")
            with self.subTest(path=rel):
                top = self._top_level_env(text)
                for marker in ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0",
                               "GIT_CONFIG_VALUE_0", "GH_CI_PUBLIC_TOKEN"):
                    self.assertNotIn(marker, top)
                for name, block in self._job_blocks(text).items():
                    lines = block.splitlines()
                    for i, line in enumerate(lines):
                        if line != "    env:":
                            continue
                        j = i + 1
                        while j < len(lines) and (lines[j].startswith("      ")
                                                  or not lines[j].strip()):
                            self.assertNotIn("GIT_CONFIG_COUNT", lines[j])
                            self.assertNotIn("GIT_CONFIG_KEY_0", lines[j])
                            j += 1
                relevant_steps = [
                    block for block in self._step_blocks(text)
                    if "with_git_env.py git clone" in block
                    or "kyart.py\" guard" in block
                    or "deps --kylinartifacts-dir" in block
                    or "publish --version" in block]
                self.assertTrue(relevant_steps)
                for block in relevant_steps:
                    self.assertIn("GIT_CONFIG_COUNT: 1", block)
                    self.assertIn(key, block)
                    self.assertIn(value, block)
                uses_steps = [block for block in self._step_blocks(text)
                              if block.startswith("      - uses:")]
                self.assertTrue(uses_steps)
                for block in uses_steps:
                    self.assertNotIn("GIT_CONFIG_COUNT", block)
        for rel in self.WOODPECKER:
            text = (ROOT / rel).read_text(encoding="utf-8")
            with self.subTest(path=rel):
                self.assertRegex(text, r"GIT_CONFIG_KEY_2=.*insteadOf")
                self.assertIn("GITEE_RELEASE_TOKEN", text)

    def test_e2e_web_skips_dependency_restore(self):
        text = (ROOT / ".github/workflows/e2e-verify.yml").read_text(encoding="utf-8")
        job = self._job_blocks(text)["e2e-web"]
        self.assertIn("does NOT consume KylinMask", job)
        for command in (
            "build --lang js-lite --strict --skip-install",
            "build --platform wasm32 --lang rust --strict --allow-cross --skip-install",
            "test --lang js-lite --strict --skip-install",
        ):
            with self.subTest(command=command):
                self.assertIn(command, job)
        self.assertNotIn("deps --kylinartifacts-dir", job)

    def test_bootstrap_log_uploads_match_jobs_that_produce_logs(self):
        expected = {
            ".github/workflows/ci.yml": (
                "test", "e2e-core", "build-test-package",
                "publish-test-package"),
            ".github/workflows/release.yml": (
                "build-libs", "publish-kylinartifacts"),
            ".github/workflows/e2e-verify.yml": (
                "e2e-desktop", "ios-slices", "e2e-ios-arm64",
                "e2e-ohos-arm64"),
        }
        marker = "name: Upload sanitized bootstrap diagnostics"
        path = "path: ${{ runner.temp }}/kylinlogger/bootstrap-logs/"
        for rel, jobs in expected.items():
            blocks = self._job_blocks((ROOT / rel).read_text(encoding="utf-8"))
            with self.subTest(path=rel):
                for job in jobs:
                    with self.subTest(path=rel, job=job):
                        self.assertIn(marker, blocks[job])
                        self.assertIn("if: always()", blocks[job])
                        self.assertIn(path, blocks[job])
                for job in ("kyart-guard", "e2e-parity", "e2e-web"):
                    if job in blocks and job not in jobs:
                        self.assertNotIn(marker, blocks[job])

    @staticmethod
    def _step_blocks(text):
        blocks, current = [], []
        for line in text.splitlines():
            if re.match(r"^      - (?:name:|uses:)", line):
                if current:
                    blocks.append("\n".join(current))
                current = [line]
            elif current:
                current.append(line)
        if current:
            blocks.append("\n".join(current))
        return blocks

    def test_temp_pins_are_step_level_only(self):
        for rel in self.GITHUB:
            text = (ROOT / rel).read_text(encoding="utf-8")
            lines = text.splitlines()
            with self.subTest(path=rel):
                for i, line in enumerate(lines):
                    if line != "    env:":
                        continue
                    j = i + 1
                    while j < len(lines) and (lines[j].startswith("      ")
                                              or not lines[j].strip()):
                        self.assertNotIn("runner.temp", lines[j])
                        j += 1
                kyart_steps = [
                    block for block in self._step_blocks(text)
                    if "deps --kylinartifacts-dir" in block
                    or "publish --version" in block]
                self.assertTrue(kyart_steps)
                for block in kyart_steps:
                    for key in ("TMPDIR", "TEMP", "TMP"):
                        self.assertIn("%s: ${{ runner.temp }}" % key, block)

    def test_operator_docs_state_the_contract(self):
        scripts = (ROOT / "scripts" / "README.md").read_text(encoding="utf-8")
        suite = (ROOT / "test" / "README.md").read_text(encoding="utf-8")
        e2e = (ROOT / "test" / "e2e" / "README.md").read_text(encoding="utf-8")
        self.assertIn("==> deps already satisfy kylinlogger kylinartifacts.lock; "
                      "skip kyart install", scripts)
        self.assertIn("KYLIN_ALLOW_GUI_CRED=1", scripts)
        self.assertIn("--force-install", scripts)
        self.assertIn("--skip-install", scripts)
        self.assertIn(
            "[non-interactive dependency bootstrap best practice]("
            "../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/"
            "non-interactive-dependency-bootstrap-keychain-popups.md)", scripts)
        self.assertIn("test/unit/test_non_interactive_git_env.py", suite)
        self.assertIn("no KyArt or Git invocation", e2e)
        self.assertIn("KYLIN_ALLOW_GUI_CRED=1", e2e)
        self.assertIn("jobs that create no such log", e2e)


if __name__ == "__main__":
    unittest.main()
