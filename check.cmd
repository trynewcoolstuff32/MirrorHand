@rem SPDX-License-Identifier: FSL-1.1-MIT
@echo off
rem All checks before a commit: lint, tests with coverage, project rules.
rem Needs: .venv\Scripts\python.exe -m pip install -r requirements-dev.txt
setlocal
cd /d "%~dp0"
set "PY=%~1"
if "%PY%"=="" set "PY=.venv\Scripts\python.exe"
"%PY%" -m ruff check . || exit /b 1
"%PY%" -m coverage erase
"%PY%" -m coverage run -m unittest discover -s tests || exit /b 1
"%PY%" -m coverage combine -q || exit /b 1
"%PY%" -m coverage json -q -o .coverage.json || exit /b 1
"%PY%" scripts\rules.py .coverage.json || exit /b 1
echo All checks passed.
