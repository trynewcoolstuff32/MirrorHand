@rem SPDX-License-Identifier: FSL-1.1-MIT
@echo off
rem Builds the AirPlay receiver UxPlay in MSYS2 (UCRT64) and installs it to C:\msys64\ucrt64\bin.
rem Optional parameter: work folder in MSYS2 notation, for example /home/name/uxplay-build.
setlocal
set "MSYS2=C:\msys64"
if not exist "%MSYS2%\usr\bin\bash.exe" (
  echo MSYS2 is missing in %MSYS2%. See README, section Screen mirroring.
  exit /b 1
)
set "MSYSTEM=UCRT64"
set "CHERE_INVOKING=1"
"%MSYS2%\usr\bin\bash.exe" -l "%~dp0uxplay\build.sh" %*
exit /b %ERRORLEVEL%
