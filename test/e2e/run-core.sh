#!/usr/bin/env bash
# KylinLogger cross-language E2E entry (plan §3.1/§5.3).
# Thin wrapper: one comparator lives in test/e2e/lib/runner.py so the CI matrix
# never inlines per-language commands (plan R-14).
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  PY=python3
else
  PY=python
fi
exec "$PY" "$HERE/lib/runner.py" "$@"
