#!/usr/bin/env python3
"""Build sampleAndroidKotlinTest for the Android emulator ABI.

Android has no `java.lang.foreign`, so this sample runs against the JNI backend
of the Java wrapper (`wrappers/java/src/android`). The Kotlin facade and the
shared desktop sample source are compiled unchanged, packaged into a dex with
`d8`, and executed on the device with `dalvikvm` — no Gradle/AGP required.

`run.py` never builds; it only executes what this script pushed.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]  # test/e2e/samples/<name> -> repo root
ABI = "x86_64-linux-android"
MIN_API = "26"  # java.nio.file / kotlin.io.path need API 26+
DEVICE_DIR = "/data/local/tmp/kylinlogger-e2e"
SHARED_SAMPLE = REPO / "test" / "e2e" / "samples" / "sampleWinKotlinTest" / "src" / "E2E.kt"
JAVA_BACKEND = REPO / "wrappers" / "java" / "src" / "android" / "java" / "ai" / "kylinlab" / "kylinlogger" / "KylinLogger.java"
JNI_SHIM = REPO / "wrappers" / "java" / "src" / "android" / "cpp" / "kylinlogger_jni.cpp"
FACADE = REPO / "wrappers" / "kotlin" / "src" / "main" / "kotlin" / "ai" / "kylinlab" / "kylinlogger" / "KylinLogger.kt"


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


def _sdk(ndk: Path) -> Path:
    for key in ("ANDROID_SDK_ROOT", "ANDROID_HOME"):
        root = os.environ.get(key)
        if root and Path(root).is_dir():
            return Path(root)
    adb = shutil.which("adb")
    if adb:
        return Path(adb).resolve().parent.parent
    return ndk.parent.parent


def _ndk_tool(ndk: Path, name: str) -> str:
    prebuilt = ndk / "toolchains" / "llvm" / "prebuilt"
    hosts = sorted(item for item in prebuilt.iterdir() if item.is_dir())
    for candidate in (hosts[-1] / "bin" / (name + ".cmd"), hosts[-1] / "bin" / name):
        if candidate.is_file():
            return str(candidate)
    print(f"NDK tool not found: {name}", file=sys.stderr)
    raise SystemExit(1)


def _latest_dir(root: Path) -> Path:
    entries = sorted(item for item in root.iterdir() if item.is_dir())
    if not entries:
        print(f"empty SDK directory: {root}", file=sys.stderr)
        raise SystemExit(1)
    return entries[-1]


def _run(argv, env=None) -> None:
    argv = [str(item) for item in argv]
    if os.name == "nt" and Path(argv[0]).suffix.lower() in (".bat", ".cmd"):
        argv = [os.environ.get("COMSPEC", "cmd.exe"), "/c"] + argv
    print("+ " + " ".join(argv), flush=True)
    completed = subprocess.run(argv, env=env, capture_output=True, text=True)
    if completed.returncode != 0:
        print(completed.stdout, file=sys.stderr)
        print(completed.stderr, file=sys.stderr)
        raise SystemExit(f"command failed: {argv[0]} (exit {completed.returncode})")


def main() -> int:
    ndk = _ndk()
    sdk = _sdk(ndk)
    clang = _ndk_tool(ndk, "x86_64-linux-android21-clang")
    clangxx = _ndk_tool(ndk, "x86_64-linux-android21-clang++")
    javac = _which("javac")
    java_home_bin = Path(javac).parent
    jar_tool = java_home_bin / ("jar.exe" if os.name == "nt" else "jar")
    if not jar_tool.is_file():
        jar_tool = Path(_which("jar"))
    kotlinc = _which("kotlinc")
    kotlin_lib = Path(kotlinc).resolve().parent.parent / "lib"
    stdlib = kotlin_lib / "kotlin-stdlib.jar"
    if not stdlib.is_file():
        print(f"kotlin-stdlib.jar not found under {kotlin_lib}", file=sys.stderr)
        return 1
    d8 = _latest_dir(sdk / "build-tools") / ("d8.bat" if os.name == "nt" else "d8")
    android_jar = _latest_dir(sdk / "platforms") / "android.jar"
    if not d8.is_file() or not android_jar.is_file():
        print(f"d8/android.jar not found under {sdk}", file=sys.stderr)
        return 1

    build = HERE / "build"
    for stale in (build / "java", build / "kotlin", build / "dex"):
        shutil.rmtree(stale, ignore_errors=True)
    build.mkdir(parents=True, exist_ok=True)

    core_target = build / "core"
    env = dict(os.environ)
    env["CARGO_TARGET_DIR"] = str(core_target)
    env["CARGO_TARGET_X86_64_LINUX_ANDROID_LINKER"] = clang
    _run([_which("cargo"), "build", "--locked", "--release",
          "--manifest-path", REPO / "core" / "Cargo.toml", "--target", ABI], env=env)
    lib_dir = core_target / ABI / "release"
    core_lib = lib_dir / "libkylinlogger.so"
    if not core_lib.is_file():
        print(f"core library not built: {core_lib}", file=sys.stderr)
        return 1

    java_out = build / "java"
    java_out.mkdir(parents=True, exist_ok=True)
    _run([javac, "--release", "11", "-d", java_out, JAVA_BACKEND])

    kotlin_out = build / "kotlin"
    kotlin_out.mkdir(parents=True, exist_ok=True)
    _run([kotlinc, FACADE, SHARED_SAMPLE, "-classpath", java_out,
          "-jvm-target", "11", "-nowarn", "-d", kotlin_out])

    classes_jar = build / "classes.jar"
    _run([jar_tool, "--create", "--file", classes_jar,
          "-C", java_out, ".", "-C", kotlin_out, "."])
    dex_out = build / "dex"
    dex_out.mkdir(parents=True, exist_ok=True)
    _run([d8, "--release", "--min-api", MIN_API, "--lib", android_jar,
          "--output", dex_out, classes_jar, stdlib])
    dex = dex_out / "classes.dex"
    if not dex.is_file():
        print(f"dex not produced: {dex}", file=sys.stderr)
        return 1

    jni_lib = build / "libkylinlogger_jni.so"
    _run([clangxx, "-std=c++17", "-O2", "-shared", "-fPIC",
          "-I", REPO / "include", JNI_SHIM, "-o", jni_lib,
          "-L", lib_dir, "-lkylinlogger", "-Wl,-rpath,$ORIGIN"])

    cxx_shared = (ndk / "toolchains" / "llvm" / "prebuilt"
                  / sorted(item.name for item in (ndk / "toolchains" / "llvm" / "prebuilt").iterdir() if item.is_dir())[-1]
                  / "sysroot" / "usr" / "lib" / "x86_64-linux-android" / "libc++_shared.so")
    if not cxx_shared.is_file():
        print(f"libc++_shared.so not found: {cxx_shared}", file=sys.stderr)
        return 1

    adb = _which("adb")
    _run([adb, "shell", f"mkdir -p {DEVICE_DIR}"])
    _run([adb, "push", dex, f"{DEVICE_DIR}/classes.dex"])
    _run([adb, "push", core_lib, f"{DEVICE_DIR}/libkylinlogger.so"])
    _run([adb, "push", jni_lib, f"{DEVICE_DIR}/libkylinlogger_jni.so"])
    _run([adb, "push", cxx_shared, f"{DEVICE_DIR}/libc++_shared.so"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
