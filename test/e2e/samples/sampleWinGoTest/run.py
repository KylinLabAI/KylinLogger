#!/usr/bin/env python3
"""Run the cgo-linked Go sample, forwarding `--cases`."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    binary = HERE / "build" / ("sample.exe" if os.name == "nt" else "sample")
    if not binary.is_file():
        raise SystemExit(f"sample binary not found at {binary} — did build.py run?")
    env = dict(os.environ)
    # The cgo binary links the core dynamically; the loader needs its directory.
    lib_dir = str(binary.parent / "lib")
    for var in ("PATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        env[var] = lib_dir + os.pathsep + env.get(var, "")
    return subprocess.run([str(binary), *sys.argv[1:]], env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
