#!/usr/bin/env python3
"""Build the Go sample against the harness-resolved core artifact.

The Go binding is cgo (link time), so the selected bundle supplies both the
link-time directory and the baked-in executable-relative loader path. Nothing
is hard-coded: the runner exports KYLINLOGGER_BUNDLE before this script runs.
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
    bundle = os.environ.get("KYLINLOGGER_BUNDLE", "").strip()
    if not bundle:
        print("KYLINLOGGER_BUNDLE (binary-under-test selector) is not set", file=sys.stderr)
        return 2
    lib_dir = bundle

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
    if key == "win32":
        # Windows app-local search: the DLL must sit beside the executable.
        shutil.copyfile(Path(lib_dir) / runtime_name, HERE / "build" / runtime_name)

    env = dict(os.environ)
    env["CGO_ENABLED"] = "1"
    env["CGO_CFLAGS"] = f"-I{ROOT / 'include'}"
    rpath = ""
    if key == "linux":
        rpath = " -Wl,-rpath,$ORIGIN/lib"
    elif key == "darwin":
        rpath = " -Wl,-rpath,@executable_path/lib"
    env["CGO_LDFLAGS"] = f"-L{staging} -lkylinlogger" + rpath
    env["GOCACHE"] = str(Path(tempfile.gettempdir()) / "kylinlogger" / "caches" / "go-build")
    env["GOTMPDIR"] = str(Path(tempfile.gettempdir()) / "kylinlogger" / "caches" / "go-tmp")
    Path(env["GOTMPDIR"]).mkdir(parents=True, exist_ok=True)
    Path(env["GOCACHE"]).mkdir(parents=True, exist_ok=True)

    output = HERE / "build" / ("sample.exe" if key == "win32" else "sample")
    return subprocess.run(["go", "build", "-o", str(output), "."], cwd=str(HERE), env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
