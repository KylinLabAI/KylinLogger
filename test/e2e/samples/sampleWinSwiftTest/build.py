#!/usr/bin/env python3
"""Build sampleWinSwiftTest with swiftc (no SwiftPM round-trip).

The Swift wrapper is a plain source file plus the `KylinLoggerC` system-library
module map, so the sample is compiled directly against `include/kylinlogger.h`
and linked to the harness-resolved core artifact. On Windows the Swift SDK lives
inside the per-user toolchain install and must be selected with `-sdk`.
"""
import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]  # test/e2e/samples/<name> -> repo root


def _which(tool: str) -> str:
    found = shutil.which(tool)
    if not found:
        print(f"missing toolchain: {tool}", file=sys.stderr)
        raise SystemExit(1)
    return found


def _windows_sdk(swiftc: str) -> str | None:
    """Resolve the Swift Windows SDK from the toolchain install layout."""
    env = os.environ.get("SDKROOT")
    if env and Path(env).is_dir():
        return env
    root = Path(swiftc).resolve().parents[4]  # .../usr/bin/swiftc -> install root
    matches = sorted(glob.glob(str(root / "Platforms" / "*" / "Windows.platform"
                                    / "Developer" / "SDKs" / "Windows.sdk")))
    return matches[-1] if matches else None


def _stage_windows_import_lib(lib_dir: str, build: Path) -> str:
    """Stage the DLL import library under the name `-lkylinlogger` resolves to.

    The artifact dir also carries the Rust *static* library `kylinlogger.lib`;
    linking that one drags in Rust std objects and fails on ntdll symbols, so
    the import library is copied into an isolated staging dir and searched
    first.
    """
    stage = build / "lib"
    stage.mkdir(parents=True, exist_ok=True)
    source = Path(lib_dir) / "kylinlogger.dll.lib"
    if not source.is_file():
        print(f"import library not found: {source}", file=sys.stderr)
        raise SystemExit(1)
    shutil.copy2(source, stage / "kylinlogger.lib")
    return str(stage)


def main() -> int:
    bundle = os.environ.get("KYLINLOGGER_BUNDLE")
    if not bundle:
        print("KYLINLOGGER_BUNDLE (binary-under-test selector) is not set", file=sys.stderr)
        return 1
    # Link-time search path derived from the selected bundle; not a runtime locator.
    lib_dir = str(Path(bundle))
    wrapper = REPO / "wrappers" / "swift" / "Sources"
    build = HERE / "build"
    build.mkdir(parents=True, exist_ok=True)
    target = build / ("sample.exe" if os.name == "nt" else "sample")
    swiftc = _which("swiftc")
    argv = [
        swiftc, "-O", "-o", str(target),
        str(HERE / "src" / "main.swift"),
        str(wrapper / "KylinLogger" / "KylinLogger.swift"),
        "-I", str(wrapper),
    ]
    if os.name == "nt":
        sdk = _windows_sdk(swiftc)
        if not sdk:
            print("Swift Windows SDK not found", file=sys.stderr)
            return 1
        argv += ["-sdk", sdk, "-L", _stage_windows_import_lib(lib_dir, build)]
    else:
        argv += ["-L", lib_dir]
    argv += ["-lkylinlogger"]
    print("+ " + " ".join(argv), flush=True)
    subprocess.run(argv, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
