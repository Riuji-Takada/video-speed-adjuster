@echo off
cd /d "%~dp0"
where pythonw.exe >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Please install Python 3.11 or later.
  pause
  exit /b 1
)
start "" pythonw.exe "%~dp0main.py"
