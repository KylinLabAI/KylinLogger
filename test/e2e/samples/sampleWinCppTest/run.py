#!/usr/bin/env python3
"""Run the C++ sample binary, forwarding the harness arguments (`--cases`).

The manifest declares one `run` command for every desktop host, so the
multi-config (Windows) and single-config (macOS/Linux) output paths are resolved
here instead of in the manifest.
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _binary() -> Path:
    candidates = [HERE / "build" / "Release" / "kylinlogger_e2e.exe",
                  HERE / "build" / "kylinlogger_e2e.exe",
                  HERE / "build" / "kylinlogger_e2e"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit(f"sample binary not found under {HERE / 'build'} — did build.py run?")


def main() -> int:
    binary = _binary()
    env = dict(os.environ)
    return subprocess.run([str(binary), *sys.argv[1:]], env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
