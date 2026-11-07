# KylinLogger cross-language E2E entry (Windows) — plan §3.1/§5.3.
# Thin wrapper: one comparator lives in test/e2e/lib/runner.py so the CI matrix
# never inlines per-language commands (plan R-14).
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (Get-Command python -ErrorAction SilentlyContinue) {
    $py = 'python'
} elseif (Get-Command python3 -ErrorAction SilentlyContinue) {
    $py = 'python3'
} else {
    Write-Error 'python (or python3) is required by run-core.ps1'
    exit 1
}
& $py (Join-Path $here 'lib\runner.py') @args
exit $LASTEXITCODE
