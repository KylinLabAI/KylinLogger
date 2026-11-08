#!/usr/bin/env python3
"""Run sampleAndroidDartTest on the connected Android device/emulator.

The Flutter shell is not a console app: results arrive through logcat (Dart
stdout is wired to the "flutter" tag in debug builds). This starts the activity
with the environment and CLI arguments as intent extras, waits for the sample's
completion marker, then replays the JSON lines to stdout exactly as the desktop
runner would read them.
"""
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

APP_ID = "ai.kylinlab.kylin_e2e"
BASE = f"/data/data/{APP_ID}/files/e2e"
# The manifest uses one device-path convention for every Android sample; the
# Dart shell can only write under its own app sandbox, so that prefix is
# remapped here.
DEVICE_PREFIX = "/data/local/tmp/kylinlogger-e2e"
FORWARDED = ("KYLIN_E2E_PLATFORM", "KYLIN_LOG_DIR", "KYLIN_TEST_MODE",
             "KYLIN_TEST_RUN_ID", "KYLINMASK_LIB", "KYLINMASK_DIR")
DONE_MARKER = "KYLIN_E2E_DONE"
ERROR_MARKER = "KYLIN_E2E_ERROR"


def _forwardable(key: str, value: str | None) -> bool:
    if value is None:
        return False
    # A mask package on the host cannot be loaded by the device, so only a
    # device-side path (or the no-mask pass's explicit blank) is exported.
    return not key.startswith("KYLINMASK_") or value == "" or value.startswith("/data/")


def _run(adb: str, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run([adb, *args], capture_output=True, text=True, timeout=timeout)


def _logcat(adb: str) -> str:
    return _run(adb, "logcat", "-d", "-v", "raw", "-s", "flutter").stdout


def _translate(value: str) -> str:
    return value.replace(DEVICE_PREFIX, BASE)


def main() -> int:
    adb = shutil.which("adb")
    if not adb:
        print("missing toolchain: adb", file=sys.stderr)
        return 1
    # The app asserts on exact file counts, so every invocation starts clean.
    _run(adb, "shell", f"run-as {APP_ID} rm -rf files/e2e")
    _run(adb, "logcat", "-c")

    values = {
        "KYLIN_E2E_RUN_DIR": f"{BASE}/run",
    }
    for key in FORWARDED:
        if _forwardable(key, os.environ.get(key)):
            values[key] = _translate(os.environ[key])

    extras = [f"--es kylin_args {shlex.quote(' '.join(sys.argv[1:]))}"]
    for key, value in values.items():
        extras.append(f"--es kylin_env_{key} {shlex.quote(value)}")
    remote = (f"am start -W -n {APP_ID}/.MainActivity {' '.join(extras)}")
    started = _run(adb, "shell", remote)
    if started.returncode != 0:
        print(started.stdout, started.stderr, file=sys.stderr)
        return 1

    deadline = time.time() + 240
    output = ""
    while time.time() < deadline:
        output = _logcat(adb)
        if DONE_MARKER in output:
            break
        time.sleep(1.0)
    if DONE_MARKER not in output:
        print("sample did not report completion within 240s", file=sys.stderr)
        return 1

    failed = False
    for line in output.splitlines():
        if line.startswith("{") and '"case"' in line:
            print(line, flush=True)
        elif ERROR_MARKER in line:
            print(line, file=sys.stderr)
            failed = True
    # `main.dart` always exits 0, so a late error must fail the run here.
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
