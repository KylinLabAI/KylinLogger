#!/usr/bin/env python3
"""Run sampleWinKotlinTest.

Assembly differs from the Java sample because the Kotlin facade's classes live
in a second output dir and the Kotlin stdlib has to be on the classpath. The
stdlib jar is located from the installed `kotlinc` (never a hardcoded path).
"""
import os
import re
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
    # `kotlinc` on PATH may be a wrapper script that execs the real distribution
    # binary (e.g. a JetBrains IDE plugin copy, or a symlink). Follow it so we
    # resolve the real KOTLIN_HOME/lib, not the wrapper's parent directory.
    target = Path(kotlinc).resolve()
    if target.is_file() and not target.is_symlink():
        try:
            text = target.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        m = re.search(r'exec\s+["\']([^"\']+)["\']', text)
        if m:
            candidate = Path(m.group(1))
            if candidate.is_absolute() and candidate.is_file():
                target = candidate.resolve()
    jar = target.parent.parent / "lib" / "kotlin-stdlib.jar"
    if not jar.is_file() and os.environ.get("KOTLIN_HOME"):
        jar = Path(os.environ["KOTLIN_HOME"]) / "lib" / "kotlin-stdlib.jar"
    if not jar.is_file():
        print(f"kotlin stdlib not found near {target.parent.parent}", file=sys.stderr)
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
