@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m unittest discover -p "test*.py" -v
pause
