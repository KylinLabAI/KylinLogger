#!/usr/bin/env python3
"""Run sampleWinSwiftTest from its own bundle (no module-location variables)."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    exe = HERE / "build" / ("sample.exe" if os.name == "nt" else "sample")
    if not exe.is_file():
        print(f"sample binary not built: {exe}", file=sys.stderr)
        return 1
    return subprocess.run([str(exe)] + sys.argv[1:]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
