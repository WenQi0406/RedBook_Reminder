@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto run
py -3 -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1
if errorlevel 1 goto fallback
py -3 -m venv .venv || goto fail
goto run
:fallback
python -c "import sys; assert sys.version_info >= (3,10)" >nul 2>&1 || goto missing
python -m venv .venv || goto fail
:run
".venv\Scripts\python.exe" -c "import playwright.sync_api" >nul 2>&1
if errorlevel 1 (
 ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
)
".venv\Scripts\python.exe" -m playwright install chromium || goto fail
".venv\Scripts\python.exe" monitor.py
pause
exit /b
:missing
echo Install Python 3.12 from python.org with Add to PATH, then retry.
pause
exit /b 1
:fail
echo Setup failed. Check internet and follow README.md.
pause
exit /b 1
