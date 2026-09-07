@echo off
rem KylinLogger Java conformance runner - plain JDK 21 (no Maven, no Gradle).
rem Compiles the Java adapter + this runner, then runs every E2E-* case from
rem ../../fixtures/conformance.json against the real KylinMask engine (SC8).
setlocal
cd /d "%~dp0"

set ROOT=%~dp0..\..\..
set ADAPTER_SRC=%ROOT%\adapters\java\src
set ADAPTER_OUT=%ROOT%\adapters\java\out
set RUNNER_OUT=%~dp0out

rem JNA is the only dependency of the runner; the adapter itself is dependency-free
rem (it reaches the KylinMask engine via reflection into this runner's KylinMask class).
set JNA_JAR=C:\Users\kylin\.gradle\caches\modules-2\files-2.1\net.java.dev.jna\jna\5.14.0\67bf3eaea4f0718cb376a181a629e5f88fa1c9dd\jna-5.14.0.jar
if not exist "%JNA_JAR%" (
  echo JNA jar not found: %JNA_JAR% 1>&2
  exit /b 1
)

if not exist "%ADAPTER_OUT%" mkdir "%ADAPTER_OUT%"

set ADAPTER_SOURCES=
for /f "delims=" %%f in ('dir /b "%ADAPTER_SRC%\ai\kylinlab\kylinlogger\*.java" 2^>nul') do call set ADAPTER_SOURCES=%%ADAPTER_SOURCES%% "%ADAPTER_SRC%\ai\kylinlab\kylinlogger\%%f"
if "%ADAPTER_SOURCES%"=="" (
  echo no adapter sources found under %ADAPTER_SRC% 1>&2
  exit /b 1
)
javac -encoding UTF-8 -d "%ADAPTER_OUT%" %ADAPTER_SOURCES%
if errorlevel 1 (
  echo ADAPTER BUILD FAILED 1>&2
  exit /b 1
)

if not exist "%RUNNER_OUT%" mkdir "%RUNNER_OUT%"
javac -encoding UTF-8 -cp "%ADAPTER_OUT%;%JNA_JAR%" -d "%RUNNER_OUT%" Main.java ai\kylinlab\kylinmask\KylinMask.java
if errorlevel 1 (
  echo RUNNER BUILD FAILED 1>&2
  exit /b 1
)

if "%KYLINMASK_DIR%"=="" set KYLINMASK_DIR=C:\Users\kylin\dev\Workspace\KylinMask\KylinMask
set JNA_PATH=%KYLINMASK_DIR%\target\release

java -Djna.library.path="%JNA_PATH%" -cp "%RUNNER_OUT%;%ADAPTER_OUT%;%JNA_JAR%" Main
set CODE=%ERRORLEVEL%
exit /b %CODE%