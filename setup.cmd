@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo === BayRent one-click setup ===
echo.

where py >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=py -3"
) else (
    where python >nul 2>&1
    if errorlevel 1 goto missing_python
    set "PYTHON_CMD=python"
)

%PYTHON_CMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 goto old_python

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 goto setup_failed
)

echo Installing Python dependencies...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto setup_failed

echo Installing Playwright Chromium...
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 goto setup_failed

echo Installing and starting local Ollama...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_ollama.ps1" -StartService
if errorlevel 1 goto setup_failed

echo.
set "PULL_MODEL=N"
set /p "PULL_MODEL=Download the default analysis model gemma3:4b now? [y/N]: "
if /I not "%PULL_MODEL%"=="Y" goto completed

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_ollama.ps1" -StartService -PullModel -Model "gemma3:4b"
if errorlevel 1 goto setup_failed

:completed
echo.
echo Setup complete. Start BayRent with start.cmd.
echo AI analysis remains disabled until analysis.enabled is set to true in config.json.
pause
exit /b 0

:missing_python
echo Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/windows/ and retry.
pause
exit /b 1

:old_python
echo Python 3.10 or newer is required.
pause
exit /b 1

:setup_failed
echo Setup failed. Check the message above, then retry setup.cmd.
pause
exit /b 1
