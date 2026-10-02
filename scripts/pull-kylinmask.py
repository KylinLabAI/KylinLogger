#!/usr/bin/env python3
"""Consume the published KylinMask binary package for KylinLogger (one-way dep).

KylinLogger -> KylinMask is a one-way binary dependency: the core's redaction
sink delegates masking to the published KylinMask cdylib over its C ABI
(`logger-v1` profile). This wrapper is the ONLY place the product name is
hard-coded; it resolves `kyart` (artifact-cli) and installs the pinned version
from KylinArtifacts — never a git clone of the repo, never a hand-copied
binary, never source.

Run from the repo root:
    python scripts/pull-kylinmask.py            # dev: declare + install + lock
    python scripts/pull-kylinmask.py --frozen    # dev / single-platform CI: strict, lock-pinned

After a successful run the package is linked at vendor/kylinmask/ and the
loader reads it via KYLINMASK_DIR (see core/src/redaction_sink.rs). When the
package is absent the sink stays FAIL-CLOSED (values masked to '***').

Copied from the consume-kylin-sdk skill helper; product/version pinned below.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# GitHub-hosted CI runners reach GitHub reliably; gitee can be blocked there.
# This mirrors the publish job's `KYLINARTIFACTS_REPO` default (KylinLabAI/KylinArtifacts).
KYLINARTIFACTS_REPO = "https://github.com/KylinLabAI/KylinArtifacts.git"
MANIFEST_SCHEMA_VERSION = "1.0.0"

PRODUCT = "kylinmask"
VERSION = "v0.1.0-rc1"
LINK_DIR = Path("vendor") / "kylinmask"


def log(msg):
    print("[pull-kylinmask] " + str(msg), file=sys.stderr)


def resolve_kyart(explicit_dir):
    candidates = []
    if explicit_dir:
        candidates.append(Path(explicit_dir))
    env = os.environ.get("KYLINARTIFACTS_DIR", "").strip()
    if env:
        candidates.append(Path(env))
    opc = os.environ.get("KYLIN_OPC_DIR", "").strip()
    if opc:
        candidates.append(Path(opc) / "KylinArtifacts")
    for base in candidates:
        cli = base / "scripts" / "kyart.py"
        if cli.is_file():
            return cli
    dest = Path.cwd() / ".cache" / "kylinartifacts"
    cli = dest / "scripts" / "kyart.py"
    if cli.is_file():
        return cli
    if not shutil.which("git"):
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    log("provisioning KylinArtifacts tooling -> %s" % dest)
    r = subprocess.run(
        ["git", "clone", "--depth", "1", KYLINARTIFACTS_REPO, str(dest)],
        capture_output=True, text=True, check=False)
    if r.returncode != 0:
        log("git clone failed: " + (r.stderr or "").strip())
        return None
    return cli if cli.is_file() else None


def ensure_manifest(repo_root, product, version):
    path = repo_root / "kylinartifacts.json"
    data = {"schema_version": MANIFEST_SCHEMA_VERSION, "dependencies": []}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            log("WARNING: %s is not valid JSON; leaving it untouched" % path)
            return
        if not isinstance(data.get("dependencies"), list):
            data["dependencies"] = []
        if "schema_version" not in data:
            data["schema_version"] = MANIFEST_SCHEMA_VERSION
    for d in data["dependencies"]:
        if isinstance(d, dict) and d.get("product") == product:
            # The committed manifest is the source of truth (version / link /
            # languages). Leave it COMPLETELY alone -- this script must never
            # re-declare it, or a stale pin here silently overrides the repo and
            # breaks the build once that release is gone.
            return
    # Not declared yet: add it WITHOUT a version, so kyart resolves the latest
    # published release instead of a stale hardcoded pin.
    data["dependencies"].append({"product": product})
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    log("declared %s@%s in %s" % (product, version, path))


def main():
    ap = argparse.ArgumentParser(description="Consume KylinMask via kyart.")
    ap.add_argument("--kylinartifacts-dir")
    ap.add_argument("--frozen", action="store_true",
                    help="CI: run `kyart install --frozen` (strict, lock-pinned)")
    args = ap.parse_args()

    repo_root = Path.cwd()
    kyart = resolve_kyart(args.kylinartifacts_dir)
    if kyart is None:
        log("ERROR: KylinArtifacts CLI (kyart) not found. Set --kylinartifacts-dir, "
            "KYLINARTIFACTS_DIR, or KYLIN_OPC_DIR; git is required to auto-provision.")
        return 2

    ensure_manifest(repo_root, PRODUCT, VERSION)

    # `install` reads the committed kylinartifacts.json, resolves the runtime
    # dependency CLOSURE (each package declares its own requirements in its
    # in-package `<product>.json`), pulls + links it into vendor/, and writes the
    # lock. NON-frozen on purpose: a single committed lock records one host platform,
    # so `--frozen` would link THAT platform's binary on every runner (a silently
    # wrong arch rather than an error). Non-frozen resolves each host's own arch and
    # still verifies sha256 (fail-closed, built into kyart).
    if args.frozen:
        cmd = [sys.executable, str(kyart), "install", "--frozen"]
    else:
        cmd = [sys.executable, str(kyart), "install"]
    log("running: " + " ".join(cmd))
    r = subprocess.run(cmd, check=False)
    if r.returncode != 0:
        log("ERROR: kyart failed (exit %d)" % r.returncode)
        return r.returncode

    link = Path(LINK_DIR)
    log("binary ready at %s — load it via: export KYLINMASK_DIR=%s" % (link, link))
    print("export KYLINMASK_DIR=%s" % link.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
