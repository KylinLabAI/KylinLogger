@echo off
rem KylinLogger cross-language E2E entry (plan R-14): the cmd twin of run-core.sh.
rem Both CI systems call ONE comparator (test/e2e/lib/runner.py) and never inline
rem per-language commands; this twin exists because the Windows agent's step
rem shell is cmd, not bash.
setlocal
set "PY=python"
where %PY% >nul 2>nul || set "PY=py"
"%PY%" "%~dp0lib\runner.py" %*
exit /b %ERRORLEVEL%
