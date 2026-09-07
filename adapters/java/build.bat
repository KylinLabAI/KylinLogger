@echo off
rem KylinLogger Java adapter - plain JDK 21 build (no Maven, no Gradle, no deps).
setlocal
cd /d "%~dp0"
if not exist out mkdir out
javac -encoding UTF-8 -d out src\ai\kylinlab\kylinlogger\*.java
if errorlevel 1 (
  echo BUILD FAILED 1>&2
  exit /b 1
)
echo KylinLogger Java adapter compiled to out\
endlocal

