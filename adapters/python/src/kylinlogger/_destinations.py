"""destinations — routes masked envelopes to file (rotation) / console (ACR-6/7,
tech_design §2.4/§5.3). Auto-fallback to console when a destination is
unavailable; test-mode redirects via path-resolver (temp dir).
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone

from . import _path_resolver

DEFAULT_ROTATION = {
    "sizeBytes": 10 * 1024 * 1024,
    "daily": True,
    "keep": 20,
}


class Destinations:
    def __init__(
        self,
        dest: str,
        service: str,
        log_dir: str | None = None,
        test_mode: bool = False,
        container_mode: bool = False,
        rotation: dict | None = None,
    ):
        self.service = service
        self.test_mode = bool(test_mode)
        self.container_mode = bool(container_mode)
        self.rotation = rotation if rotation is not None else DEFAULT_ROTATION
        # Test-mode redirect wins over any explicit logDir: file sinks go
        # to the run-scoped temp dir, never a real log dir (ACR-6/SC5).
        if self.test_mode:
            self.log_dir_path = _path_resolver.log_dir(service)
        else:
            self.log_dir_path = log_dir if log_dir is not None else _path_resolver.log_dir(service)
        self.dests: list[str] = []
        self.file_fallback_to_console = False
        self.configure(dest)

    def configure(self, dest: str) -> None:
        """Resolve dest list; container mode forces stdout/console (contract §11)."""
        if self.container_mode:
            self.dests = ["console"]
            return
        parts = [p.strip() for p in str(dest or "").split(",") if p.strip()]
        self.dests = parts if parts else ["file"]

    def write(self, masked: dict) -> None:
        """Fan-out one masked envelope to every configured sink."""
        line = json.dumps(masked, ensure_ascii=False, separators=(",", ":"))
        for d in self.dests:
            if d == "file":
                self._write_file(line)
            else:
                # console / oslog / logcat echo — stdout/JSON in non-fs environments
                print(line)

    def _write_file(self, line: str) -> None:
        if self.file_fallback_to_console:
            print(line)  # ACR-7 fallback; never silently lost
            return
        try:
            _path_resolver.ensure_dir(self.log_dir_path)
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            base_name = f"{self.service}-{today}.log"
            file_path = os.path.join(self.log_dir_path, base_name)
            with open(file_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            self._rotate_if_needed(file_path, base_name)
        except Exception:
            self.file_fallback_to_console = True
            print(line)  # dest unavailable -> console fallback (ACR-7)

    def _rotate_if_needed(self, file_path: str, base_name: str) -> None:
        """Size rotation (10 MB split) + daily keep (<= 20 files). Best-effort."""
        try:
            size = os.path.getsize(file_path)
            if size >= self.rotation["sizeBytes"]:
                for n in range(self.rotation["keep"] - 1, 0, -1):
                    src = f"{file_path}.{n}"
                    dst = f"{file_path}.{n + 1}"
                    if os.path.exists(src):
                        os.replace(src, dst)
                os.replace(file_path, f"{file_path}.1")
            if self.rotation["daily"]:
                pattern = re.compile(
                    rf"^{re.escape(self.service)}-\d{{4}}-\d{{2}}-\d{{2}}\.log(\.\d+)?$"
                )
                try:
                    names = os.listdir(self.log_dir_path)
                except OSError:
                    names = []
                entries = []
                for name in names:
                    if pattern.match(name):
                        p = os.path.join(self.log_dir_path, name)
                        try:
                            mtime = os.path.getmtime(p)
                        except OSError:
                            mtime = 0
                        entries.append((mtime, p))
                entries.sort(key=lambda e: e[0], reverse=True)
                for _, p in entries[self.rotation["keep"]:]:
                    try:
                        os.remove(p)
                    except OSError:
                        pass  # best-effort
        except Exception:
            pass  # rotation is best-effort; never breaks the log path
