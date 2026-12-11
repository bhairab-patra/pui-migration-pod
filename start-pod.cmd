@echo off
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (
  echo First run: see README.md, section Setup.
  pause
  exit /b 1
)
venv\Scripts\python -m pod
pause
