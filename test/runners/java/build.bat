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
rem JNA is a repo-owned test dependency (not part of any KylinMask package): fetch it
rem once into the gitignored vendor cache from Maven Central if not already present.
set JNA_VERSION=5.14.0
set JNA_JAR=%ROOT%\vendor\kylinmask\java\jna-%JNA_VERSION%.jar
if not exist "%JNA_JAR%" (
  if not exist "%ROOT%\vendor\kylinmask\java" mkdir "%ROOT%\vendor\kylinmask\java"
  echo Downloading JNA %JNA_VERSION% into the vendor cache...
  curl -fL -o "%JNA_JAR%" "https://repo1.maven.org/maven2/net/java/dev/jna/jna/%JNA_VERSION%/jna-%JNA_VERSION%.jar"
  if errorlevel 1 (
    echo JNA download failed. Fetch it manually and save it as: %JNA_JAR% 1>&2
    exit /b 1
  )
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

rem KylinMask is the BINARY package in the gitignored vendor cache (provisioned
rem by `python tools\build.py kylinmask-pull`); KYLINMASK_DIR overrides it.
if "%KYLINMASK_DIR%"=="" set KYLINMASK_DIR=%ROOT%\vendor\kylinmask
set JNA_PATH=%KYLINMASK_DIR%\lib

java -Djna.library.path="%JNA_PATH%" -cp "%RUNNER_OUT%;%ADAPTER_OUT%;%JNA_JAR%" Main
set CODE=%ERRORLEVEL%
exit /b %CODE%