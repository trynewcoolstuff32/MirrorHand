@rem SPDX-License-Identifier: FSL-1.1-MIT
@echo off
rem Starts MirrorHand from the source: Bluetooth, screen mirroring and the local API. It runs until this window is closed.
rem With a command, such as .\start.cmd look, it does what .\start.cmd --help tells.
setlocal
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo The Python environment is missing. See docs\SETUP.md.
  exit /b 1
)
cd /d "%~dp0"
"%PY%" -m mirrorhand %*
exit /b %ERRORLEVEL%
