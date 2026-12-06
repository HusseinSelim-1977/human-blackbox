@echo off
REM Human BlackBox v2 — no-download Gradle wrapper shim.
REM
REM This script NEVER downloads a Gradle distribution and NEVER invokes
REM gradle-wrapper.jar. It only delegates to a Gradle installation that is
REM already present on this machine. The expected version is documented in
REM gradle\wrapper\gradle-wrapper.properties.
REM
REM Use GRADLE_BIN=C:\path\to\gradle\bin\gradle.bat, GRADLE_HOME=C:\path\to\gradle,
REM or a local Gradle on PATH to target an installation.
setlocal

set "GRADLE_CMD="
if defined GRADLE_BIN if exist "%GRADLE_BIN%" set "GRADLE_CMD=%GRADLE_BIN%"
if not defined GRADLE_CMD if defined GRADLE_BIN (
    for /f "delims=" %%G in ('where %GRADLE_BIN% 2^>nul') do if not defined GRADLE_CMD set "GRADLE_CMD=%%G"
)
if not defined GRADLE_CMD if defined GRADLE_HOME if exist "%GRADLE_HOME%\bin\gradle.bat" set "GRADLE_CMD=%GRADLE_HOME%\bin\gradle.bat"
if not defined GRADLE_CMD if defined GRADLE_HOME if exist "%GRADLE_HOME%\bin\gradle.cmd" set "GRADLE_CMD=%GRADLE_HOME%\bin\gradle.cmd"
if not defined GRADLE_CMD (
    for /f "delims=" %%G in ('where gradle.bat 2^>nul') do if not defined GRADLE_CMD set "GRADLE_CMD=%%G"
)
if not defined GRADLE_CMD (
    for /f "delims=" %%G in ('where gradle.cmd 2^>nul') do if not defined GRADLE_CMD set "GRADLE_CMD=%%G"
)

if not defined GRADLE_CMD goto :not_found
call "%GRADLE_CMD%" %*
set "GRADLE_EXIT=%ERRORLEVEL%"
endlocal & exit /b %GRADLE_EXIT%

:not_found
echo ERROR: no installed Gradle found; gradlew.bat is a no-download shim. 1>&2
echo Install Gradle 8.7 (see gradle\wrapper\gradle-wrapper.properties), then re-run 1>&2
echo with GRADLE_BIN=C:\path\to\gradle\bin\gradle.bat, GRADLE_HOME=C:\path\to\gradle, 1>&2
echo or gradle.bat on PATH. 1>&2
echo This script will not download a distribution or use a wrapper JAR automatically. 1>&2
endlocal & exit /b 127
