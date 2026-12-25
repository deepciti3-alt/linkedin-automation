@echo off
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe main.py open
) else (
  echo Please double-click setup.bat first.
  pause
)
