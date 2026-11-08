#!/usr/bin/env python3
"""Run sampleAndroidRustTest on the connected Android device/emulator."""
import os
import shutil
import subprocess
import sys

DEVICE_DIR = "/data/local/tmp/kylinlogger-e2e"
BIN = "sample-android-rust-test"
# Host paths are meaningless on the device: the sample's scratch root is always
# remapped under the device staging dir and wiped before each invocation.
FORWARDED = ("KYLIN_E2E_PLATFORM", "KYLIN_LOG_DIR", "KYLIN_TEST_MODE",
             "KYLIN_TEST_RUN_ID", "KYLINMASK_LIB", "KYLINMASK_DIR")


def main() -> int:
    adb = shutil.which("adb")
    if not adb:
        print("missing toolchain: adb", file=sys.stderr)
        return 1
    subprocess.run([adb, "shell", f"rm -rf {DEVICE_DIR}/run {DEVICE_DIR}/custom-logs {DEVICE_DIR}/tmp"],
                   check=False)
    subprocess.run([adb, "shell", f"mkdir -p {DEVICE_DIR}/tmp"], check=False)
    # TMPDIR drives the core's test-mode redirect; the Rust sample reads the
    # same variable, so both see one root.
    tmp = f"{DEVICE_DIR}/tmp"
    assignments = [
        f"TMPDIR={tmp}",
        f"KYLIN_E2E_RUN_DIR={DEVICE_DIR}/run",
        f"KYLINLOGGER_DIR={DEVICE_DIR}",
        f"KYLINLOGGER_LIB={DEVICE_DIR}/libkylinlogger.so",
        "LD_LIBRARY_PATH=.",
    ]
    assignments += [
        f"{key}={os.environ[key]}" for key in FORWARDED if os.environ.get(key) is not None]
    args = " ".join(sys.argv[1:])
    remote = f"cd {DEVICE_DIR} && {' '.join(assignments)} ./{BIN} {args}".strip()
    return subprocess.run([adb, "shell", remote]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
