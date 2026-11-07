#!/usr/bin/env python3
"""Build the Go sample against the harness-resolved core artifact.

The Go binding is cgo (link time), so the artifact directory must become
CGO_LDFLAGS plus a loader path. Nothing is hard-coded: the runner exports
KYLINLOGGER_DIR / KYLINLOGGER_LIB before this script runs.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]

LIB_NAMES = {
    "win32": ("kylinlogger.dll", "kylinlogger.dll.lib"),
    "darwin": ("libkylinlogger.dylib", "libkylinlogger.dylib"),
    "linux": ("libkylinlogger.so", "libkylinlogger.so"),
}


def main() -> int:
    lib_dir = os.environ.get("KYLINLOGGER_DIR", "").strip()
    if not lib_dir:
        print("KYLINLOGGER_DIR is not set", file=sys.stderr)
        return 2

    key = "win32" if os.name == "nt" else ("darwin" if sys.platform == "darwin" else "linux")
    runtime_name, import_name = LIB_NAMES[key]
    staging = HERE / "build" / "lib"
    staging.mkdir(parents=True, exist_ok=True)
    # cgo's `-lkylinlogger` needs a lib-prefixed archive; the MSVC artifact ships
    # `kylinlogger.dll.lib`, which GNU ld only accepts under that name.
    import_source = Path(lib_dir) / import_name
    if not import_source.is_file():
        print(f"missing import library {import_source}", file=sys.stderr)
        return 2
    archive_name = "libkylinlogger.dll.a" if key == "win32" else import_name
    shutil.copyfile(import_source, staging / archive_name)
    shutil.copyfile(Path(lib_dir) / runtime_name, staging / runtime_name)

    env = dict(os.environ)
    env["CGO_ENABLED"] = "1"
    env["CGO_CFLAGS"] = f"-I{ROOT / 'include'}"
    env["CGO_LDFLAGS"] = f"-L{staging} -lkylinlogger"
    env["GOCACHE"] = str(Path(tempfile.gettempdir()) / "kylinlogger" / "caches" / "go-build")
    env["GOTMPDIR"] = str(Path(tempfile.gettempdir()) / "kylinlogger" / "caches" / "go-tmp")
    Path(env["GOTMPDIR"]).mkdir(parents=True, exist_ok=True)
    Path(env["GOCACHE"]).mkdir(parents=True, exist_ok=True)

    output = HERE / "build" / ("sample.exe" if key == "win32" else "sample")
    return subprocess.run(["go", "build", "-o", str(output), "."], cwd=str(HERE), env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
