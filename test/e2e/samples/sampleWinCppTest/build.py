#!/usr/bin/env python3
"""Configure + build the C++ sample with the host's default CMake generator.

The harness cannot branch its `build` command per platform, so this helper
translates the host into the right CMake invocation (Visual Studio is a
multi-config generator on Windows, single-config elsewhere).
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    lib_dir = os.environ.get("KYLINLOGGER_DIR", "").strip()
    if not lib_dir:
        print("KYLINLOGGER_DIR is not set", file=sys.stderr)
        return 2
    build = HERE / "build"
    configure = ["cmake", "-S", str(HERE), "-B", str(build),
                 f"-DKYLINLOGGER_LIB_DIR={lib_dir}"]
    if os.name == "nt":
        configure += ["-A", "x64"]
    result = subprocess.run(configure)
    if result.returncode:
        return result.returncode
    # `--config` is ignored by single-config generators, required by multi-config.
    return subprocess.run(["cmake", "--build", str(build), "--config", "Release"]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
