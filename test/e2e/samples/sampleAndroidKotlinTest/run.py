#!/usr/bin/env python3
"""Run sampleAndroidKotlinTest on the connected Android device/emulator."""
import os
import shlex
import shutil
import subprocess
import sys

DEVICE_DIR = "/data/local/tmp/kylinlogger-e2e"
# Host paths are meaningless on the device: the sample's scratch root is always
# remapped under the device staging dir and wiped before each invocation.
FORWARDED = ("KYLIN_E2E_PLATFORM", "KYLIN_LOG_DIR", "KYLIN_TEST_MODE",
             "KYLIN_TEST_RUN_ID", "KYLINMASK_LIB", "KYLINMASK_DIR")


def _forwardable(key: str, value: str | None) -> bool:
    if value is None:
        return False
    # A mask package on the host cannot be loaded by the device, so only a
    # device-side path (or the no-mask pass's explicit blank) is exported.
    return not key.startswith("KYLINMASK_") or value == "" or value.startswith("/data/")


def main() -> int:
    adb = shutil.which("adb")
    if not adb:
        print("missing toolchain: adb", file=sys.stderr)
        return 1
    # Every invocation starts from a clean device tree: the sample asserts on
    # exact file counts, so leftovers from the previous repeat would fail it.
    subprocess.run([adb, "shell", f"rm -rf {DEVICE_DIR}/run {DEVICE_DIR}/custom-logs {DEVICE_DIR}/tmp"],
                   check=False)
    subprocess.run([adb, "shell", f"mkdir -p {DEVICE_DIR}/tmp"], check=False)
    # TMPDIR and java.io.tmpdir must agree: the core's test-mode redirect uses
    # std::env::temp_dir() while the sample asserts on java.io.tmpdir.
    tmp = f"{DEVICE_DIR}/tmp"
    assignments = [
        f"KYLIN_E2E_RUN_DIR={DEVICE_DIR}/run",
        f"KYLINLOGGER_JNI_LIB={DEVICE_DIR}/libkylinlogger_jni.so",
        f"TMPDIR={tmp}",
        "LD_LIBRARY_PATH=.",
    ]
    assignments += [
        f"{key}={shlex.quote(os.environ[key])}"
        for key in FORWARDED if _forwardable(key, os.environ.get(key))]
    args = " ".join(shlex.quote(arg) for arg in sys.argv[1:])
    # No Gradle/AGP on the device: `dalvikvm` runs the dex directly, such as the
    # JVM would run the class files. `E2E` is the @file:JvmName of the shared
    # desktop sample source.
    remote = (f"cd {DEVICE_DIR} && {' '.join(assignments)} "
              f"dalvikvm -cp classes.dex -Djava.io.tmpdir={tmp} E2E {args}").strip()
    return subprocess.run([adb, "shell", remote]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
