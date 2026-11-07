#!/usr/bin/env python3
"""Run sampleWinSwiftTest with the core library on the loader path."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    lib_dir = os.environ.get("KYLINLOGGER_DIR")
    if not lib_dir:
        print("KYLINLOGGER_DIR is not set", file=sys.stderr)
        return 1
    exe = HERE / "build" / ("sample.exe" if os.name == "nt" else "sample")
    if not exe.is_file():
        print(f"sample binary not built: {exe}", file=sys.stderr)
        return 1
    env = dict(os.environ)
    for key in ("PATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        env[key] = lib_dir + os.pathsep + env.get(key, "")
    return subprocess.run([str(exe)] + sys.argv[1:], env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
