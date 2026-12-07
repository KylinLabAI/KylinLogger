#!/usr/bin/env python3
"""Build sampleAndroidCppTest for the Android emulator ABI.

The core is cross-compiled from `core/` with the NDK's x86_64 clang, then the
C++ sample is compiled with the same NDK and both artifacts are pushed to the
device. `run.py` never builds — it only executes on the device.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]  # test/e2e/samples/<name> -> repo root
ABI = "x86_64-linux-android"
DEVICE_DIR = "/data/local/tmp/kylinlogger-e2e"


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
    if os.name == "nt" and Path(argv[0]).suffix.lower() in (".bat", ".cmd"):
        argv = [os.environ.get("COMSPEC", "cmd.exe"), "/c"] + argv
    print("+ " + " ".join(str(item) for item in argv), flush=True)
    completed = subprocess.run([str(item) for item in argv], env=env,
                               capture_output=True, text=True)
    if completed.returncode != 0:
        print(completed.stdout, file=sys.stderr)
        print(completed.stderr, file=sys.stderr)
        raise SystemExit(f"command failed: {argv[0]} (exit {completed.returncode})")


def main() -> int:
    ndk = _ndk()
    clang = _ndk_tool(ndk, "x86_64-linux-android21-clang")
    clangxx = _ndk_tool(ndk, "x86_64-linux-android21-clang++")
    build = HERE / "build"
    build.mkdir(parents=True, exist_ok=True)

    core_target = build / "core"
    env = dict(os.environ)
    env["CARGO_TARGET_DIR"] = str(core_target)
    env["CARGO_TARGET_X86_64_LINUX_ANDROID_LINKER"] = clang
    _run([_which("cargo"), "build", "--locked", "--release",
          "--manifest-path", REPO / "core" / "Cargo.toml", "--target", ABI], env=env)

    lib_dir = core_target / ABI / "release"
    lib = lib_dir / "libkylinlogger.so"
    if not lib.is_file():
        print(f"core library not built: {lib}", file=sys.stderr)
        return 1

    exe = build / "sample"
    _run([clangxx, "-std=c++17", "-O2", "-fPIE", "-pie",
          "-I", REPO / "include", "-I", REPO / "wrappers" / "cpp" / "include",
          HERE / "sample.cpp", "-o", exe,
          "-L", lib_dir, "-lkylinlogger", "-Wl,-rpath,$ORIGIN"])

    adb = _which("adb")
    _run([adb, "shell", f"mkdir -p {DEVICE_DIR}"])
    _run([adb, "push", exe, f"{DEVICE_DIR}/sample"])
    _run([adb, "push", lib, f"{DEVICE_DIR}/libkylinlogger.so"])
    # clang++ links libc++ dynamically by default; ship the matching runtime.
    cxx_shared = (ndk / "toolchains" / "llvm" / "prebuilt"
                  / sorted(item.name for item in (ndk / "toolchains" / "llvm" / "prebuilt").iterdir() if item.is_dir())[-1]
                  / "sysroot" / "usr" / "lib" / "x86_64-linux-android" / "libc++_shared.so")
    if not cxx_shared.is_file():
        print(f"libc++_shared.so not found: {cxx_shared}", file=sys.stderr)
        return 1
    _run([adb, "push", cxx_shared, f"{DEVICE_DIR}/libc++_shared.so"])
    _run([adb, "shell", f"chmod 755 {DEVICE_DIR}/sample"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
