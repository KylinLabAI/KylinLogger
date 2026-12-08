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
    # The loader path is baked in at build time (rpath on Unix, app-local DLL on
    # Windows); no module-location variable is set at run time.
    return subprocess.run([str(binary), *sys.argv[1:]]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
