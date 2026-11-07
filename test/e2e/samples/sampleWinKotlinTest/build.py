#!/usr/bin/env python3
"""Build sampleWinKotlinTest.

The Kotlin binding is a facade over the Java binding, so the build has two
stages: javac the JVM wrapper classes first, then kotlinc the facade sources
plus this sample against those classes.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]  # test/e2e/samples/<name> -> repo root


def _which(tool: str) -> str:
    found = shutil.which(tool)
    if not found:
        print(f"missing toolchain: {tool}", file=sys.stderr)
        raise SystemExit(1)
    return found


def _run(argv: list[str]) -> None:
    # Windows ships kotlinc as a .bat shim, which CreateProcess cannot launch
    # directly; route it through the command interpreter.
    if os.name == "nt" and Path(argv[0]).suffix.lower() in (".bat", ".cmd"):
        argv = [os.environ.get("COMSPEC", "cmd.exe"), "/c"] + argv
    print("+ " + " ".join(argv), flush=True)
    subprocess.run(argv, check=True)


def main() -> int:
    java_src = REPO / "wrappers" / "java" / "src" / "main" / "java" / "ai" / "kylinlab" / "kylinlogger"
    kotlin_src = REPO / "wrappers" / "kotlin" / "src"
    java_classes = HERE / "build" / "java-classes"
    kotlin_classes = HERE / "build" / "kotlin-classes"
    java_classes.mkdir(parents=True, exist_ok=True)
    kotlin_classes.mkdir(parents=True, exist_ok=True)

    _run([_which("javac"), "--release", "21", "--enable-preview",
          "-d", str(java_classes), str(java_src / "KylinLogger.java")])
    _run([_which("kotlinc"), str(kotlin_src), str(HERE / "src" / "E2E.kt"),
          "-d", str(kotlin_classes), "-classpath", str(java_classes)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
