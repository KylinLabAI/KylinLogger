#!/usr/bin/env python3
"""Cross-build sampleAndroidRustTest for the Android emulator ABI.

The Rust binding loads the core through libloading, so the sample binary only
needs the core .so next to it. The case logic is shared with the desktop Rust
sample (`sampleWinRustTest/src/main.rs`) and compiled unchanged.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
ABI = "x86_64-linux-android"
DEVICE_DIR = "/data/local/tmp/kylinlogger-e2e"
BIN = "sample-android-rust-test"


def _which(tool: str) -> str:
    found = shutil.which(tool)
    if not found:
        print(f"missing toolchain: {tool}", file=sys.stderr)
        raise SystemExit(1)
    return found


def _ndk() -> Path:
    for key in ("ANDROID_NDK_HOME", "ANDROID_NDK_ROOT"):
        root = os.environ.get(key)
        if root and Path(root).is_dir():
            return Path(root)
    for key in ("ANDROID_SDK_ROOT", "ANDROID_HOME"):
        sdk = os.environ.get(key)
        if sdk and (Path(sdk) / "ndk").is_dir():
            versions = sorted(item for item in (Path(sdk) / "ndk").iterdir() if item.is_dir())
            if versions:
                return versions[-1]
    print("Android NDK not found; set ANDROID_NDK_HOME or ANDROID_SDK_ROOT", file=sys.stderr)
    raise SystemExit(1)


def _ndk_tool(ndk: Path, name: str) -> str:
    prebuilt = ndk / "toolchains" / "llvm" / "prebuilt"
    hosts = sorted(item for item in prebuilt.iterdir() if item.is_dir())
    for candidate in (hosts[-1] / "bin" / (name + ".cmd"), hosts[-1] / "bin" / name):
        if candidate.is_file():
            return str(candidate)
    print(f"NDK tool not found: {name}", file=sys.stderr)
    raise SystemExit(1)


def _run(argv, env=None) -> None:
    argv = [str(item) for item in argv]
    print("+ " + " ".join(argv), flush=True)
    completed = subprocess.run(argv, env=env, capture_output=True, text=True)
    if completed.returncode != 0:
        print(completed.stdout, file=sys.stderr)
        print(completed.stderr, file=sys.stderr)
        raise SystemExit(f"command failed: {argv[0]} (exit {completed.returncode})")


def main() -> int:
    ndk = _ndk()
    clang = _ndk_tool(ndk, "x86_64-linux-android21-clang")
    build = HERE / "build"
    env = dict(os.environ)
    env["CARGO_TARGET_DIR"] = str(build / "target")
    env["CARGO_TARGET_X86_64_LINUX_ANDROID_LINKER"] = clang
    _run([_which("cargo"), "build", "--locked", "--release",
          "--manifest-path", REPO / "core" / "Cargo.toml", "--target", ABI], env=env)
    _run([_which("cargo"), "build", "--release", "--manifest-path", HERE / "Cargo.toml",
          "--target", ABI], env=env)
    out_dir = build / "target" / ABI / "release"
    core_lib = out_dir / "libkylinlogger.so"
    binary = out_dir / BIN
    if not core_lib.is_file() or not binary.is_file():
        print(f"build outputs missing under {out_dir}", file=sys.stderr)
        return 1

    adb = _which("adb")
    _run([adb, "shell", f"mkdir -p {DEVICE_DIR} {DEVICE_DIR}/tmp"])
    _run([adb, "push", core_lib, f"{DEVICE_DIR}/libkylinlogger.so"])
    _run([adb, "push", binary, f"{DEVICE_DIR}/{BIN}"])
    _run([adb, "shell", f"chmod 755 {DEVICE_DIR}/{BIN}"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
