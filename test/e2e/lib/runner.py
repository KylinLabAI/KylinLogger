#!/usr/bin/env python3
"""Cross-language E2E runner — the single comparator for every sample.

Plan §3.1/§4.1: one case catalog, one comparator. The runner resolves the core
artifact (build/dist/ or vendor/, never a hard-coded path), runs each sample
manifest in an isolated temp copy, validates the per-case result JSON, normalizes
each emitted log line (`lib/normalize`), and enforces cross-language digest parity
for `XL-PAR-01`.

A missing toolchain/artifact is `SKIP` with a reason; `--strict` makes any SKIP
fatal (a SKIP never masquerades as PASS).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent          # test/e2e/lib
E2E = HERE.parent                                # test/e2e
ROOT = HERE.parents[2]                           # repo root
CATALOG_PATH = E2E / "cases" / "catalog.json"
SAMPLES_DIR = E2E / "samples"

# Loading the extensionless normalizer would leave __pycache__ in the repo tree;
# runtime artifacts must never live in the repository.
sys.dont_write_bytecode = True

ARTIFACT_SLUG = {
    "win-x64": "windows-x64",
    "win-arm64": "windows-arm64",
    "mac-x64": "darwin-x64",
    "mac-arm64": "darwin-arm64",
    "linux-x64": "linux-x64",
    "linux-arm64": "linux-arm64",
    "android-x64": "android-x64",
    "android-arm64": "android-arm64",
    "ohos-arm64": "ohos-arm64",
    "ios-arm64": "ios-arm64",
}
LIB_DIR_OS = {"win": "windows", "mac": "darwin", "linux": "linux",
              "android": "android", "ohos": "ohos", "ios": "ios"}
LIB_NAMES = {
    "win": ["kylinlogger.dll"],
    "mac": ["libkylinlogger.dylib"],
    "linux": ["libkylinlogger.so"],
    "android": ["libkylinlogger.so"],
    "ohos": ["libkylinlogger.so"],
    "ios": ["libkylinlogger.dylib"],
}
MASK_NAMES = {
    "win": ["kylinmask.dll", "libkylinmask.dll"],
    "mac": ["libkylinmask.dylib"],
    "linux": ["libkylinmask.so"],
    "android": ["libkylinmask.so"],
    "ohos": ["libkylinmask.so"],
    "ios": ["libkylinmask.dylib"],
}


def _load_normalize():
    from importlib.machinery import SourceFileLoader

    loader = SourceFileLoader("kylin_normalize", str(HERE / "normalize"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


NORM = _load_normalize()


def host_platform() -> str:
    """Platform the harness runs FOR.

    KYLIN_E2E_PLATFORM overrides detection so a desktop host can drive a
    connected device (e.g. `KYLIN_E2E_PLATFORM=android-x64` runs the Android
    samples on a local emulator); unset, it is the host's own slug.
    """
    override = os.environ.get("KYLIN_E2E_PLATFORM")
    if override:
        return override
    system = sys.platform
    osname = "win" if system.startswith("win") else "mac" if system == "darwin" else "linux"
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    return f"{osname}-{arch}"


def _has_lib(directory: Path, osname: str) -> bool:
    return any((directory / name).is_file() for name in LIB_NAMES[osname])


def _is_mask_path(root: Path, path: Path) -> bool:
    """True for a KylinMask native/profile inside a bundle; never for the core."""
    return "kylinmask" in path.relative_to(root).as_posix().lower()


def _quarantine_mask_files(root: Path, quarantine: Path, tag: str) -> list[tuple[Path, Path]]:
    """Move bundle-owned KylinMask files aside, preserving their relative paths."""
    if not root.is_dir():
        return []
    moved: list[tuple[Path, Path]] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        if not _is_mask_path(root, path):
            continue
        destination = quarantine / tag / path.relative_to(root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(destination))
        moved.append((path, destination))
    return moved


def _restore_mask_files(moved: list[tuple[Path, Path]]) -> None:
    """Restore quarantined files after the dedicated pass finishes."""
    for original, quarantined in reversed(moved):
        if original.exists():
            continue
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(quarantined), str(original))


def _find_core_file(source: Path, osname: str, arch: str) -> Path | None:
    """Find the selected core binary without consulting any module-location env."""
    for directory in (source, source / "lib", source / "lib" / LIB_DIR_OS[osname] / arch):
        for name in LIB_NAMES[osname]:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


def _stage_bundle_into(source: Path, targets: list[Path], osname: str, arch: str) -> bool:
    """Copy the selected bundle beside every binary/wrapper that will load it."""
    core = _find_core_file(source, osname, arch)
    if core is None:
        return False
    mask_files: dict[str, Path] = {}
    for name in MASK_NAMES[osname]:
        for candidate in source.rglob(name):
            if candidate.is_file():
                mask_files[name] = candidate
                break
    profiles = (source / "share" / "kylinmask" / "logger-v1.json",
                source / "lib" / LIB_DIR_OS[osname] / arch / "share" / "kylinmask" / "logger-v1.json")
    profile = next((item for item in profiles if item.is_file()), None)
    seen: set[Path] = set()
    for target in targets:
        resolved = target.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(core, target / core.name)
        for name, mask in mask_files.items():
            shutil.copy2(mask, target / name)
        if profile is not None:
            destination = target / "share" / "kylinmask" / "logger-v1.json"
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(profile, destination)
    return True


def resolve_artifact(explicit: str | None, platform_name: str) -> tuple[dict[str, str], str]:
    """Return (env additions, human description) for the core artifact."""
    osname = platform_name.split("-")[0]
    slug = ARTIFACT_SLUG.get(platform_name, platform_name)

    def as_env(directory: Path, source: str):
        # Bundle selector only: this names the binary under test, not a module
        # location. Samples derive the library path from their own staged bundle.
        return ({"KYLINLOGGER_BUNDLE": str(directory)}, source)

    if explicit:
        candidate = Path(explicit).expanduser()
        if _has_lib(candidate, osname):
            return as_env(candidate, f"--artifact-dir {candidate}")
        if _has_lib(candidate / "lib", osname):
            return as_env(candidate / "lib", f"--artifact-dir {candidate}/lib")
        if _has_lib(candidate / "lib" / LIB_DIR_OS[osname] / platform_name.split("-")[1], osname):
            sub = candidate / "lib" / LIB_DIR_OS[osname] / platform_name.split("-")[1]
            return as_env(sub, f"--artifact-dir {candidate}")
        # An explicit path is a contract: never silently fall through to a
        # different artifact (a CI typo must fail, not test something else).
        raise SystemExit(f"--artifact-dir {candidate}: core library for {platform_name} not found "
                         f"(looked for {LIB_NAMES[osname]})")

    # Only the bundle selector may come from the harness; module-location
    # variables are never consulted.
    for key in ("KYLINLOGGER_BUNDLE",):
        value = os.environ.get(key)
        if not value:
            continue
        path = Path(value).expanduser()
        directory = path if path.is_dir() else path.parent
        for cand in (directory, directory / "lib"):
            if _has_lib(cand, osname):
                return as_env(cand, f"${key}")

    vendor = ROOT / "vendor" / "kylinlogger"
    if vendor.is_dir():
        for cand in (vendor / "lib" / LIB_DIR_OS[osname] / platform_name.split("-")[1],
                     vendor / "lib", vendor):
            if _has_lib(cand, osname):
                return as_env(cand, f"vendor/kylinlogger ({cand})")

    dist = ROOT / "build" / "dist"
    tarballs = sorted(dist.glob(f"kylinlogger-*-{slug}.tar.gz")) if dist.is_dir() else []
    if tarballs:
        tarball = tarballs[-1]
        # Key the extraction cache on content identity, not just the filename:
        # Phase 0 regenerates build/dist in place, so a same-named tarball must
        # never be served from a stale extraction.
        stat = tarball.stat()
        cache_key = f"{tarball.stem}-{stat.st_size}-{int(stat.st_mtime)}"
        extract_root = Path(tempfile.gettempdir()) / "kylinlogger" / "e2e-artifact" / cache_key
        lib_dir = extract_root / "lib" / LIB_DIR_OS[osname] / platform_name.split("-")[1]
        if not _has_lib(lib_dir, osname):
            if extract_root.exists():
                shutil.rmtree(extract_root, ignore_errors=True)
            extract_root.mkdir(parents=True, exist_ok=True)
            with tarfile.open(tarball) as archive:
                archive.extractall(extract_root, filter="data")
        if _has_lib(lib_dir, osname):
            return as_env(lib_dir, f"build/dist/{tarball.name}")

    # CI downloads the release-shaped package into `assets/` and unpacks it there
    # (see .github/workflows/ci.yml e2e-core job); resolve that layout too so the
    # gate works without an explicit --artifact-dir.
    assets = ROOT / "assets"
    if assets.is_dir():
        for cand in (assets / "lib" / LIB_DIR_OS[osname] / platform_name.split("-")[1],
                     assets / "lib", assets):
            if _has_lib(cand, osname):
                return as_env(cand, f"assets/ ({cand.relative_to(ROOT)})")

    for config in ("release", "debug"):
        cand = ROOT / "build" / slug / config / "lib"
        if _has_lib(cand, osname):
            return as_env(cand, f"build/{slug}/{config}/lib")

    return ({}, "no core artifact found (build/dist, vendor/, or --artifact-dir)")


def load_catalog() -> dict:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def discover_samples(platform_name: str) -> list[tuple[Path, dict]]:
    found = []
    if not SAMPLES_DIR.is_dir():
        return found
    for sample_dir in sorted(p for p in SAMPLES_DIR.iterdir() if p.is_dir()):
        manifest = sample_dir / "sample.json"
        if not manifest.is_file():
            continue
        data = json.loads(manifest.read_text(encoding="utf-8"))
        platforms = data.get("platforms") or [data.get("platform")]
        if platform_name not in platforms:
            continue
        found.append((sample_dir, data))
    return found


def _expand(value: str, run_dir: Path, repo: Path) -> str:
    return value.replace("{run_dir}", str(run_dir)).replace("{repo}", str(repo))


def _resolve_tool(tool: str) -> str:
    if tool == "python" and os.name != "nt" and shutil.which("python") is None:
        if shutil.which("python3") is not None:
            return "python3"
    return tool


def _run(argv: list[str], cwd: Path, env: dict[str, str], timeout: int) -> subprocess.CompletedProcess:
    # Resolve via PATHEXT so `npm`/`npx` work on Windows (shims are .cmd files).
    argv = [_resolve_tool(argv[0]), *argv[1:]]
    resolved = shutil.which(argv[0])
    if resolved:
        argv = [resolved, *argv[1:]]
    return subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def _valid_result(obj: dict, lang: str, platform_name: str) -> str | None:
    if not isinstance(obj.get("case"), str):
        return "missing case"
    if obj.get("status") not in ("PASS", "FAIL", "SKIP"):
        return "status must be PASS/FAIL/SKIP"
    if not isinstance(obj.get("detail"), str) or not obj["detail"].strip():
        return "detail/reason must be a non-empty string"
    if obj.get("lang") != lang:
        return f"lang mismatch (expected {lang})"
    if obj.get("platform") != platform_name:
        return f"platform mismatch (expected {platform_name})"
    if obj["status"] == "SKIP" and not obj["detail"].strip():
        return "SKIP requires a reason"
    return None


def _parse_evidence(evidence):
    def parse(item):
        if isinstance(item, str):
            try:
                return json.loads(item)
            except json.JSONDecodeError:
                return item
        if isinstance(item, list):
            return [parse(entry) for entry in item]
        return item

    return parse(evidence)


def _digest_of(result: dict) -> str | None:
    evidence = result.get("evidence")
    if evidence is None:
        return None
    return NORM.digest(_parse_evidence(evidence))


def _write_report(path: str, rows: list[dict]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = [{k: v for k, v in row.items() if not k.startswith("_")} for row in rows]
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _status_rank(status: str) -> int:
    return {"FAIL": 2, "PASS": 1, "SKIP": 0}.get(status, -1)


def run_sample(sample_dir: Path, manifest: dict, artifact_env: dict, artifact_note: str,
               catalog: dict, platform_name: str, strict: bool, keep: bool,
               only_cases: set[str] | None) -> tuple[list[dict], list[str]]:
    lang = manifest["lang"]
    name = manifest["name"]
    case_ids = [c["id"] for c in catalog["cases"]]
    notes: list[str] = []

    missing = [tool for tool in manifest.get("requires", [])
               if shutil.which(_resolve_tool(tool)) is None]
    if missing:
        reason = f"missing toolchain: {', '.join(missing)}"
        return ([{"case": cid, "lang": lang, "platform": platform_name, "status": "SKIP",
                  "detail": reason} for cid in case_ids], notes)
    if not artifact_env and manifest.get("core") != "self":
        return ([{"case": cid, "lang": lang, "platform": platform_name, "status": "SKIP",
                  "detail": f"no core artifact: {artifact_note}"} for cid in case_ids], notes)

    tmp_root = Path(tempfile.mkdtemp(prefix=f"kylinlogger-e2e-{lang}-"))
    layout = tmp_root / "repo"
    sample_copy = layout / "test" / "e2e" / "samples" / name
    try:
        shutil.copytree(sample_dir, sample_copy, dirs_exist_ok=True)
        for rel in manifest.get("copy", []):
            shutil.copytree(ROOT / rel, layout / rel, dirs_exist_ok=True)

        env = os.environ.copy()
        # Pass env must be hermetic: module location is owned by the staged
        # bundle, never inherited from the invoking shell or CI job.
        for key in ("KYLIN_TEST_MODE", "KYLIN_TEST_RUN_ID",
                    "KYLIN_LOG_DIR", "KYLIN_LOG_DEST", "KYLIN_LOG_LEVEL",
                    "KYLIN_CONTAINER", "KUBERNETES_SERVICE_HOST",
                    "DOCKER_CONTAINER", "KYLIN_CONFIG_DIR",
                    "KYLINLOGGER_DIR", "KYLINLOGGER_LIB", "KYLINMASK_DIR",
                    "KYLINMASK_LIB", "KYLINMASK_PROFILE",
                    "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            env.pop(key, None)
        env.update(artifact_env)
        env["PYTHONUTF8"] = "1"
        cache_root = Path(tempfile.gettempdir()) / "kylinlogger" / "caches"
        env.setdefault("CARGO_HOME", str(cache_root / "cargo"))
        env.setdefault("PUB_CACHE", str(cache_root / "pub"))
        timeout = int(manifest.get("timeout", 300))
        build_cwd = manifest.get("build_cwd")

        for argv in manifest.get("build", []):
            cwd = Path(_expand(build_cwd, tmp_root, layout)) if build_cwd else sample_copy
            built = _run([_expand(a, tmp_root, layout) for a in argv], cwd, env, timeout)
            notes.append(f"build {argv[0]}: rc={built.returncode}")
            if built.returncode != 0:
                output = "\n".join(part for part in (built.stderr, built.stdout) if part).strip()
                detail_lines = output.splitlines()[-20:] if output else []
                reason = "\n".join(detail_lines) or "build failed"
                return ([{"case": cid, "lang": lang, "platform": platform_name,
                          "status": "SKIP" if missing else "FAIL",
                          "detail": f"build failed: {reason}"} for cid in case_ids], notes)

        # The wrappers resolve the core from their own package/binary bundle.
        # Stage the selected artifact there (and beside compiled samples) so a
        # clean environment proves the installed shape, not shell inheritance.
        selector = artifact_env.get("KYLINLOGGER_BUNDLE", "")
        bundle_source = Path(selector) if selector else None
        if bundle_source and bundle_source.is_dir():
            osname, _, arch = platform_name.partition("-")
            bundle_targets = [sample_copy / "native", sample_copy / "lib", sample_copy / "bin",
                              sample_copy / "build", sample_copy / "build" / "lib",
                              sample_copy / "build" / "native"]
            bundle_targets += [path for path in layout.glob("wrappers/**/native") if path.is_dir()]
            if not _stage_bundle_into(bundle_source, bundle_targets, osname, arch):
                detail = f"no core library found in selected bundle {bundle_source}"
                notes.append(detail)
                return ([{"case": cid, "lang": lang, "platform": platform_name,
                          "status": "FAIL", "detail": detail} for cid in case_ids], notes)

        results: list[dict] = []
        passes = manifest.get("passes") or [{"name": "default"}]
        # Cases owned by a dedicated pass must not also run in the default pass:
        # they need that pass's environment (KYLIN_LOG_DIR / test mode / no-mask).
        dedicated_cases = {cid for p in passes if p.get("cases") for cid in p["cases"]}
        repeats = int(manifest.get("repeat", 1))
        done = 0
        for p in passes:
            reps = repeats if p.get("name") == "default" else 1
            for rep in range(reps):
                run_dir = tmp_root / "run" / p.get("name", "default") / str(rep)
                run_dir.mkdir(parents=True, exist_ok=True)
                penv = dict(env)
                penv["KYLIN_E2E_RUN_DIR"] = str(run_dir)
                penv["KYLIN_E2E_PLATFORM"] = platform_name
                penv["KYLIN_E2E_REPO"] = str(layout)
                for key, value in (p.get("env") or {}).items():
                    penv[key] = _expand(value, run_dir, layout)
                argv = list(manifest["run"])
                declared = p.get("cases")
                if declared:
                    cases = [c for c in declared if not only_cases or c in only_cases]
                    if not cases:
                        continue  # this dedicated pass is outside --case
                elif only_cases:
                    cases = sorted(c for c in only_cases
                                   if c not in dedicated_cases and c != "XL-PAR-01")
                    if not cases:
                        continue  # every requested case is synthesized or dedicated
                else:
                    cases = []
                if cases:
                    argv += ["--cases", ",".join(cases)]

                mask_moved: list[tuple[Path, Path]] = []
                if (p.get("bundle") or {}).get("mask_module") == "absent":
                    # Fail-closed is proved by removing the module from the
                    # binary-under-test bundle, not by blanking an env var that
                    # the runtime no longer reads.
                    selector = penv.get("KYLINLOGGER_BUNDLE", "")
                    source = Path(selector) if selector else None
                    quarantine = run_dir / "mask-quarantine"
                    roots = [layout]
                    if source and source.is_dir() and source.resolve() != layout.resolve():
                        roots.append(source)
                    seen: set[Path] = set()
                    for root in roots:
                        resolved = root.resolve()
                        if resolved in seen:
                            continue
                        seen.add(resolved)
                        tag = "layout" if root == layout else "bundle"
                        mask_moved += _quarantine_mask_files(root, quarantine, tag)
                    if not mask_moved:
                        detail = ("no KylinMask module/profile found beside the binary under test; "
                                  "XL-RED-03 cannot prove fail-closed from bundle shape")
                        results.extend({"case": cid, "lang": lang, "platform": platform_name,
                                        "status": "FAIL", "detail": detail} for cid in cases)
                        notes.append("no-mask pass: " + detail)
                        continue
                done += 1
                try:
                    proc = _run(argv, sample_copy, penv, timeout)
                except subprocess.TimeoutExpired:
                    crash_case = (p.get("cases") or ["XL-CORE-01"])[0]
                    results.append({"case": crash_case, "lang": lang, "platform": platform_name,
                                    "status": "FAIL", "detail": f"sample timed out after {timeout}s"})
                    notes.append(f"{p.get('name')} rep{rep}: timeout")
                    continue
                finally:
                    _restore_mask_files(mask_moved)
                notes.append(f"pass {p.get('name')} rep{rep}: rc={proc.returncode}")
                if proc.returncode != 0:
                    tail = (proc.stderr or proc.stdout or "").strip().splitlines()
                    notes.append(f"output: {tail[-1] if tail else '(empty)'}")
                start = len(results)
                for line in (proc.stdout or "").splitlines():
                    line = line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(obj, dict) or "status" not in obj:
                        continue
                    error = _valid_result(obj, lang, platform_name)
                    if obj.get("case") not in case_ids:
                        continue
                    if error:
                        obj = {"case": obj.get("case"), "lang": lang, "platform": platform_name,
                               "status": "FAIL", "detail": f"invalid result: {error}"}
                    obj["_rep"] = rep
                    obj["_pass"] = p.get("name")
                    obj["digest"] = _digest_of(obj)
                    results.append(obj)
                # A sample that crashes after emitting results must not pass
                # silently: surface the non-zero exit as a failure row.
                if proc.returncode != 0 and not any(r["status"] == "FAIL" for r in results[start:]):
                    results.append({"case": (p.get("cases") or ["XL-CORE-01"])[0],
                                    "lang": lang, "platform": platform_name,
                                    "status": "FAIL",
                                    "detail": f"sample exited rc={proc.returncode} in pass "
                                              f"'{p.get('name')}' rep {rep}"})
        if not results and done:
            # A sample that ran and emitted nothing must never look like a clean
            # run. (An intentionally filtered-out pass is not a failure.)
            results.append({"case": "XL-CORE-01", "lang": lang, "platform": platform_name,
                            "status": "FAIL", "detail": "sample emitted no result"})
        return results, notes
    finally:
        if keep:
            notes.append(f"kept temp tree: {tmp_root}")
        else:
            shutil.rmtree(tmp_root, ignore_errors=True)


def merge_results(raw: list[dict]) -> dict[tuple[str, str], dict]:
    merged: dict[tuple[str, str], dict] = {}
    for item in raw:
        key = (item["lang"], item["case"])
        current = merged.get(key)
        if current is None or _status_rank(item["status"]) > _status_rank(current["status"]):
            merged[key] = item
    return merged


def compare_reports(paths: list[str], catalog: dict) -> int:
    """Cross-platform parity: one language must produce ONE digest per case.

    `main()` compares languages inside a single platform. This mode compares the
    reports of every platform row, so an OS-specific difference in envelope,
    level gate or redaction output fails the CI gate too.
    """
    reports: dict[str, dict[tuple[str, str], dict]] = {}
    for path in paths:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
        for row in rows:
            reports.setdefault(row["platform"], {})[(row["lang"], row["case"])] = row

    parity_ids = [c["id"] for c in catalog["cases"] if c.get("parity")]
    failures: list[str] = []
    lines: list[str] = []
    compared = 0
    print(f"platforms: {', '.join(sorted(reports))}")
    for case in parity_ids:
        # lang -> {platform: digest} for the runs that actually produced a digest.
        per_lang: dict[str, dict[str, str]] = {}
        for platform_name, rows in reports.items():
            for (lang, cid), row in rows.items():
                if cid != case or row["status"] != "PASS" or not row.get("digest"):
                    continue
                per_lang.setdefault(lang, {})[platform_name] = row["digest"]
        mismatched: list[str] = []
        for lang, digests in sorted(per_lang.items()):
            if len(digests) < 2:
                continue
            compared += 1
            if len(set(digests.values())) > 1:
                mismatched.append(f"{lang} ({', '.join(sorted(digests))})")
        if mismatched:
            lines.append(f"  {case:<10} FAIL  digest divergence: {'; '.join(mismatched)}")
            failures.append(f"{case}: digest divergence across platforms for {', '.join(mismatched)}")
        else:
            shared = sorted(lang for lang, digests in per_lang.items() if len(digests) > 1)
            # A case that ran on only one platform is listed as NOT-COMPARED, never
            # as a silent or implied PASS.
            lines.append(f"  {case:<10} PASS  {', '.join(shared)}" if shared
                         else f"  {case:<10} NOT-COMPARED  no language on two platforms")
    print("\n== cross-platform parity ==")
    print("\n".join(lines))
    print(f"\nsummary: {len(reports)} platform(s), {compared} language comparison(s), "
          f"{len(failures)} FAIL")
    if failures:
        print("\nFAILURES:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    if compared == 0:
        # A parity gate that compared nothing is a broken gate, not a pass.
        print("no language ran a parity case on two platforms", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="KylinLogger cross-language E2E runner")
    parser.add_argument("samples", nargs="*", help="sample names (default: every sample for this host)")
    parser.add_argument("--strict", action="store_true", help="any SKIP fails the run")
    parser.add_argument("--list", action="store_true", help="list host samples and exit")
    parser.add_argument("--case", action="append", default=[], help="restrict to a case id (repeatable)")
    parser.add_argument("--artifact-dir", default=None, help="core package/lib dir")
    parser.add_argument("--report", default=None, help="write collected results as JSON")
    parser.add_argument("--parity", nargs="+", metavar="REPORT",
                        help="compare parity digests across the given report files and exit")
    parser.add_argument("--keep", action="store_true", help="keep temp build trees")
    args = parser.parse_args(argv[1:])

    catalog = load_catalog()
    if args.parity:
        return compare_reports(args.parity, catalog)

    platform_name = host_platform()
    samples = discover_samples(platform_name)
    if args.samples:
        wanted = set(args.samples)
        samples = [(d, m) for d, m in samples if m["name"] in wanted or d.name in wanted]
        if not samples:
            print(f"no matching sample for platform {platform_name}: {', '.join(sorted(wanted))}", file=sys.stderr)
            return 1

    if args.list:
        for directory, manifest in samples:
            print(f"{manifest['name']}  ({manifest['lang']}, {platform_name})")
        return 0
    if not samples:
        # No runner for this host yet: report every (requested) catalog case as
        # SKIP with a reason (a SKIP never masquerades as PASS; --strict fails).
        # An explicit artifact path is still validated so a CI typo cannot pass.
        if args.artifact_dir:
            resolve_artifact(args.artifact_dir, platform_name)
        print(f"no sample manifests for platform {platform_name}", file=sys.stderr)
        requested = set(args.case) if args.case else None
        rows = [{"case": c["id"], "lang": "*", "platform": platform_name,
                 "status": "SKIP",
                 "detail": f"no sample manifest for platform {platform_name}"}
                for c in catalog["cases"] if not requested or c["id"] in requested]
        for row in rows:
            print(json.dumps(row))
        print(f"summary: 0 sample(s), {len(rows)} SKIP")
        if args.report:
            _write_report(args.report, rows)
        if args.strict:
            print("STRICT: SKIP result(s) treated as failure", file=sys.stderr)
            return 1
        return 0

    artifact_env, artifact_note = resolve_artifact(args.artifact_dir, platform_name)
    print(f"platform: {platform_name}")
    print(f"artifact: {artifact_note}")
    # A sample that declares `core: "self"` builds its own core; every other sample
    # needs the artifact resolved above. Without one the whole row SKIPs and the
    # process would exit 0 having tested nothing, so refuse to report that as a pass.
    if not artifact_env and any(str(m.get("core", "")).lower() != "self" for _, m in samples):
        print(f"error: no core artifact for {platform_name} ({artifact_note}); the row would "
              "test nothing", file=sys.stderr)
        return 2

    only_cases = set(args.case) if args.case else None
    all_raw: list[dict] = []
    for directory, manifest in samples:
        print(f"\n== {manifest['name']} ==")
        results, notes = run_sample(directory, manifest, artifact_env, artifact_note, catalog,
                                    platform_name, args.strict, args.keep, only_cases)
        for note in notes:
            print(f"  [{manifest['lang']}] {note}")
        all_raw.extend(results)
        for item in results:
            if item.get("_pass") not in (None, "default"):
                continue
            print(f"  {item['status']:4} {item['case']:<10} {item['detail']}")

    merged = merge_results(all_raw)
    case_order = [c["id"] for c in catalog["cases"]]
    catalog_by_id = {c["id"]: c for c in catalog["cases"]}
    langs = sorted({item["lang"] for item in merged.values()})
    failures: list[str] = []
    skips: list[str] = []

    # Golden expectation + required-evidence checks.
    for (lang, case), item in merged.items():
        meta = catalog_by_id[case]
        if item["status"] == "PASS":
            if meta.get("evidence_required") and item.get("digest") is None:
                item["status"] = "FAIL"
                item["detail"] = "PASS without normalized evidence"
            elif meta.get("expected_digest") and item.get("digest") != meta["expected_digest"]:
                item["status"] = "FAIL"
                item["detail"] = (f"digest {str(item.get('digest'))[:12]} != golden "
                                  f"{meta['expected_digest'][:12]}")
        if item["status"] == "PASS" and case == "XL-DEV-01":
            # The stability check compares digests, so the evidence must expose
            # the RAW id — an envelope whose device_id normalizes to
            # <DEVICE_ID> would make the comparison trivially true.
            canonical = NORM.canonical_json(_parse_evidence(item.get("evidence"))) \
                if item.get("evidence") is not None else ""
            if "<DEVICE_ID>" in canonical or '"device_id"' not in canonical.replace(" ", ""):
                item["status"] = "FAIL"
                item["detail"] = "DEV-01 evidence must expose the raw device_id"
        if item["status"] == "FAIL":
            failures.append(f"{case} [{lang}] {item['detail']}")
        elif item["status"] == "SKIP":
            skips.append(f"{case} [{lang}] {item['detail']}")

    # Every requested case must be reported by every sample (no silent pass).
    # XL-PAR-01 is synthesized by this runner from the per-language digests.
    required_cases = [c for c in case_order if only_cases is None or c in only_cases]
    for lang in langs:
        for case in required_cases:
            if case == "XL-PAR-01":
                continue
            if (lang, case) not in merged:
                failures.append(f"{case} [{lang}] no result reported")

    # Repeat-run stability (XL-DEV-01: the same persisted id in two processes).
    dev = [r for r in all_raw if r["case"] == "XL-DEV-01" and r.get("digest")]
    for lang in sorted({r["lang"] for r in dev}):
        digests = {r.get("_rep") for r in dev if r["lang"] == lang}
        values = {r["digest"] for r in dev if r["lang"] == lang}
        if len(digests) > 0 and len(values) > 1:
            failures.append(f"XL-DEV-01 [{lang}] device_id differs across processes")

    # Cross-language parity (SSoT §6): identical digests for the parity cases.
    # One synthesized row aggregates every parity case: the worst outcome wins
    # (FAIL > PASS > SKIP) so a passing case is not masked by an unrelated
    # mask-dependent SKIP, and a divergence is never overwritten by one.
    #
    # An aggregate is EVIDENCE, not a measurement per language (TODO-007):
    # only languages that actually produced a measured parity leg may carry the
    # aggregate result. A fully-SKIP column must never borrow another column's
    # PASS, and a run with zero measured legs must fail the gate instead of
    # reporting a green parity result. `merge_results` is deliberately
    # untouched — measured legs keep their existing worst-outcome semantics.
    parity_ids = [c["id"] for c in catalog["cases"] if c.get("parity")]
    parity_rank = {"SKIP": 0, "PASS": 1, "FAIL": 2}
    parity_status = "SKIP"
    parity_details: list[str] = []
    measured_langs: set[str] = set()
    parity_requested = only_cases is None or any(cid in only_cases for cid in parity_ids)
    for case in parity_ids:
        digests = {lang: item["digest"] for (lang, cid), item in merged.items()
                   if cid == case and item["status"] == "PASS" and item.get("digest")}
        measured_langs.update(digests)
        if len(digests) < 2:
            parity_details.append(f"{case}: SKIP (fewer than two participating languages)")
            continue
        mismatch = {lang: value for lang, value in digests.items() if value != next(iter(digests.values()))}
        if mismatch:
            parity_status = "FAIL"
            parity_details.append(f"{case}: FAIL (digest divergence between {', '.join(sorted(digests))})")
            failures.append(f"XL-PAR-01 {case}: digest divergence {list(mismatch)}")
        else:
            if parity_rank[parity_status] < parity_rank["PASS"]:
                parity_status = "PASS"
            parity_details.append(f"{case}: PASS (identical digest across {', '.join(sorted(digests))})")
    if not parity_requested:
        # A --case filter that excludes every parity case is a targeted run, not
        # an unmeasured parity gate; do not synthesize a row or add a failure.
        pass
    elif not langs:
        merged[("*", "XL-PAR-01")] = {
            "case": "XL-PAR-01", "lang": "*", "platform": platform_name,
            "status": "SKIP", "detail": "no samples ran"}
        # Same rule as the zero-measured-leg branch: an unmeasured parity gate
        # is never a green result, even when no language reported at all.
        failures.append("XL-PAR-01: no measured parity legs (no languages reported)")
    elif not measured_langs:
        # ZERO measured legs: report a SKIP with a reason and FAIL the gate.
        # A PASS here would be a fabricated measurement.
        merged[("*", "XL-PAR-01")] = {
            "case": "XL-PAR-01", "lang": "*", "platform": platform_name,
            "status": "SKIP",
            "detail": "no measured parity legs; " + ("; ".join(parity_details)
                                                     or "no parity case produced a digest")}
        failures.append("XL-PAR-01: no measured parity legs (gate not evaluated)")
    else:
        for lang in langs:
            if lang in measured_langs:
                status = parity_status
                detail = "; ".join(parity_details)
            else:
                status = "SKIP"
                detail = "no measured parity leg for this language"
            merged[(lang, "XL-PAR-01")] = {
                "case": "XL-PAR-01", "lang": lang, "platform": platform_name,
                "status": status, "detail": detail}


    print("\n== matrix ==")
    for case in case_order:
        row = []
        for lang in langs:
            item = merged.get((lang, case))
            row.append(f"{lang}:{item['status'] if item else 'MISSING'}")
        print(f"  {case:<10} {'  '.join(row)}")

    total = len(merged)
    skipped = sum(1 for item in merged.values() if item["status"] == "SKIP")
    print(f"\nsummary: {len(samples)} sample(s), {total} result(s), "
          f"{sum(1 for item in merged.values() if item['status'] == 'PASS')} PASS, "
          f"{len(failures)} FAIL, {skipped} SKIP")
    if args.report:
        _write_report(args.report, sorted(merged.values(), key=lambda r: (r["case"], r["lang"])))
        print(f"report: {args.report}")

    if failures:
        print("\nFAILURES:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    if args.strict and skipped:
        print(f"\nSTRICT: {skipped} SKIP result(s) treated as failure")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
