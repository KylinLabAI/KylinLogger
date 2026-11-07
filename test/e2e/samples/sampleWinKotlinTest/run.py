#!/usr/bin/env python3
"""Run sampleWinKotlinTest.

Assembly differs from the Java sample because the Kotlin facade's classes live
in a second output dir and the Kotlin stdlib has to be on the classpath. The
stdlib jar is located from the installed `kotlinc` (never a hardcoded path).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _kotlin_stdlib() -> Path:
    kotlinc = shutil.which("kotlinc")
    if not kotlinc:
        print("missing toolchain: kotlinc", file=sys.stderr)
        raise SystemExit(1)
    jar = Path(kotlinc).resolve().parent.parent / "lib" / "kotlin-stdlib.jar"
    if not jar.is_file():
        print(f"kotlin stdlib not found at {jar}", file=sys.stderr)
        raise SystemExit(1)
    return jar


def main() -> int:
    java = shutil.which("java")
    if not java:
        print("missing toolchain: java", file=sys.stderr)
        return 1
    classpath = os.pathsep.join(
        str(path) for path in (
            HERE / "build" / "java-classes",
            HERE / "build" / "kotlin-classes",
            _kotlin_stdlib(),
        )
    )
    argv = [java, "--enable-preview", "--enable-native-access=ALL-UNNAMED",
            "-cp", classpath, "E2E"] + sys.argv[1:]
    return subprocess.run(argv).returncode


if __name__ == "__main__":
    raise SystemExit(main())
