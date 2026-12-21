@rem SPDX-License-Identifier: FSL-1.1-MIT
@echo off
rem Starts the Bluetooth keyboard and mouse and the AirPlay receiver in separate windows.
rem Parameter: "keyboard" or "mirror" starts only that part; without a parameter both start.
rem To stop a part, close its window.
setlocal
set "ROOT=%~dp0"
set "UXBIN=C:\msys64\ucrt64\bin"
set "PART=%~1"
if "%PART%"=="" set "PART=both"

if /i "%PART%"=="both" goto keyboard
if /i "%PART%"=="keyboard" goto keyboard
if /i "%PART%"=="mirror" goto mirror
echo Unknown parameter: %PART%. Use keyboard, mirror or no parameter.
exit /b 1

:keyboard
if not exist "%ROOT%.venv\Scripts\python.exe" (
  echo The Python environment is missing. See README, section Install.
  exit /b 1
)
start "MirrorHand keyboard and mouse" /D "%ROOT%." "%ROOT%.venv\Scripts\python.exe" -u hid_peripheral.py
if /i "%PART%"=="keyboard" exit /b 0

:mirror
if not exist "%UXBIN%\uxplay.exe" (
  echo UxPlay is missing in %UXBIN%. Run build.cmd first.
  exit /b 1
)
rem UxPlay finds its DLLs through PATH and keeps the list of known devices (-reg) in HOME.
set "PATH=%UXBIN%;%PATH%"
set "HOME=%USERPROFILE%"
start "MirrorHand mirror" /D "%UXBIN%" "%UXBIN%\uxplay.exe" -n MirrorHand -nh -pin -reg -vs d3d11videosink
exit /b 0
