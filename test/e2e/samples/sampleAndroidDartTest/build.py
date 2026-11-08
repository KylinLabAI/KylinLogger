#!/usr/bin/env python3
"""Build sampleAndroidDartTest for the Android emulator ABI.

Dart has no standalone Android runtime: `dart:ffi` needs the Dart VM, which on
Android ships only inside a Flutter app. So this builds a minimal Flutter shell
around the shared Dart sample (test/e2e/samples/sampleWinDartTest/bin/sample.dart,
copied verbatim at build time) and packages the core .so into the APK's
jniLibs, where the binding's OS-loader fallback finds it.

No Gradle files are committed: `flutter create` generates the skeleton into
build/app and the two files that matter (lib/main.dart and MainActivity.kt) are
overlaid from this sample directory.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
ABI = "x86_64-linux-android"
MIN_API = "26"
APP = HERE / "build" / "app"
PACKAGE = "ai.kylinlab.kylin_e2e"
SHARED_SAMPLE = REPO / "test" / "e2e" / "samples" / "sampleWinDartTest" / "bin" / "sample.dart"
WRAPPER = REPO / "wrappers" / "dart"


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


def _run(argv, env=None, cwd=None) -> None:
    argv = [str(item) for item in argv]
    print("+ " + " ".join(argv), flush=True)
    completed = subprocess.run(argv, env=env, cwd=cwd, capture_output=True, text=True)
    if completed.returncode != 0:
        print(completed.stdout, file=sys.stderr)
        print(completed.stderr, file=sys.stderr)
        raise SystemExit(f"command failed: {argv[0]} (exit {completed.returncode})")


def main() -> int:
    ndk = _ndk()
    clang = _ndk_tool(ndk, "x86_64-linux-android21-clang")
    build = HERE / "build"
    env = dict(os.environ)
    env["CARGO_TARGET_DIR"] = str(build / "core")
    env["CARGO_TARGET_X86_64_LINUX_ANDROID_LINKER"] = clang
    _run([_which("cargo"), "build", "--locked", "--release",
          "--manifest-path", REPO / "core" / "Cargo.toml", "--target", ABI], env=env)
    core_lib = build / "core" / ABI / "release" / "libkylinlogger.so"
    if not core_lib.is_file():
        print(f"core library not built: {core_lib}", file=sys.stderr)
        return 1

    shutil.rmtree(APP, ignore_errors=True)
    APP.parent.mkdir(parents=True, exist_ok=True)
    _run([_which("flutter"), "create", "--platforms=android", "--org", "ai.kylinlab",
          "--project-name", "kylin_e2e", APP])

    shutil.copy2(HERE / "app" / "lib" / "main.dart", APP / "lib" / "main.dart")
    shutil.copy2(SHARED_SAMPLE, APP / "lib" / "sample.dart")
    pubspec = APP / "pubspec.yaml"
    text = pubspec.read_text(encoding="utf-8")
    # Path dependency on the in-tree binding; absolute so the build tree location
    # does not matter.
    text = text.replace(
        "dependencies:\n",
        "dependencies:\n  kylinlogger:\n    path: %s\n" % str(WRAPPER).replace("\\", "/"),
        1,
    )
    pubspec.write_text(text, encoding="utf-8")

    activity = APP / "android" / "app" / "src" / "main" / "kotlin" / "ai" / "kylinlab" / "kylin_e2e"
    activity.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HERE / "app" / "android" / "MainActivity.kt", activity / "MainActivity.kt")

    jni_libs = APP / "android" / "app" / "src" / "main" / "jniLibs" / "x86_64"
    jni_libs.mkdir(parents=True, exist_ok=True)
    shutil.copy2(core_lib, jni_libs / "libkylinlogger.so")

    env["ANDROID_NDK_HOME"] = str(ndk)
    _run([_which("flutter"), "build", "apk", "--debug", "--target-platform", "android-x64"],
         env=env, cwd=APP)
    apk = APP / "build" / "app" / "outputs" / "flutter-apk" / "app-debug.apk"
    if not apk.is_file():
        print(f"apk not produced: {apk}", file=sys.stderr)
        return 1
    _run([_which("adb"), "install", "-r", apk])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
