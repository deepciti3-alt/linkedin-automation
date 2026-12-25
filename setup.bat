@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title LinkedIn Ghostwriter - setup
echo.
echo  ==========================================================
echo    LinkedIn Ghostwriter - one-click setup
echo    Just wait. It tells you if it needs anything from you.
echo  ==========================================================
echo.

rem --- running from inside a ZIP? (Windows extracts to a temp folder that gets deleted)
echo "%~dp0" | find /i "\Temp\" >nul && (
  echo  It looks like you opened this from inside the ZIP file.
  echo  Please right-click the ZIP, choose "Extract All", open the extracted folder
  echo  and double-click setup.bat there.
  echo.
  pause
  exit /b 1
)

echo  Step 1 of 6: Looking for Python 3.10 or newer...
set "PY="
call :findpy
if not defined PY (
  echo  Python is not installed. Installing it for you now ^(about 2 minutes^)...
  where winget >nul 2>nul
  if errorlevel 1 (
    echo.
    echo  Could not install Python automatically on this PC.
    echo  1. A download page will open. Click the yellow "Download Python" button.
    echo  2. Run the installer and TICK "Add python.exe to PATH" at the bottom.
    echo  3. When it finishes, double-click setup.bat again.
    start "" "https://www.python.org/downloads/"
    pause
    exit /b 1
  )
  winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
  call :findpy
)
if not defined PY (
  echo.
  echo  Python was installed, but this window can't see it yet.
  echo  Close this window and double-click setup.bat again.
  pause
  exit /b 1
)
echo  Found: %PY%
echo.

echo  Step 2 of 6: Creating a private Python space for the app (.venv)...
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul || rmdir /s /q ".venv"
)
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv
  if not exist ".venv\Scripts\python.exe" goto failed
)
echo  Done.
echo.

echo  Step 3 of 6: Installing what the app needs (1-2 minutes the first time)...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip >nul 2>nul
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed
echo  Done.
echo.

echo  Step 4 of 6: Preparing your private settings file...
if not exist ".env" copy /Y ".env.example" ".env" >nul
if not exist ".env" goto failed
echo  Done. (Your keys are added later in the app. They stay on this computer.)
echo.

echo  Step 5 of 6: Adding optional Claude Code commands...
if exist "claude_setup" ".venv\Scripts\python.exe" -c "from bot.cli import install_claude_files as f; f()" >nul 2>nul
echo  Done.
echo.

echo  Step 6 of 6: Turning on automatic posting and opening the app...
".venv\Scripts\python.exe" main.py install-schedule
if errorlevel 1 (
  echo  Note: automatic start could not be turned on. The app still works;
  echo  you can turn it on later in the app: Settings - Start with the laptop.
)
".venv\Scripts\python.exe" main.py open
if errorlevel 1 goto failed

echo.
echo  ==========================================================
echo    Setup is ready! Your browser shows the setup screens.
echo    Follow them (about 5 minutes). Next time, open the app
echo    with the "LinkedIn Ghostwriter" icon on your desktop.
echo  ==========================================================
echo.
pause
exit /b 0

:failed
echo.
echo  Setup stopped because a step failed (see the message above).
echo  - Check your internet connection and double-click setup.bat again.
echo  - Still failing? Open an issue on GitHub and paste the message above
echo    (never paste your keys).
pause
exit /b 1

rem ---------------------------------------------------------------- helpers
:findpy
set "PY="
rem 1) the py launcher (most reliable, never the Microsoft Store stub)
py -3 -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul && (set "PY=py -3" & goto :eof)
rem 2) python on PATH (the Store stub fails this check, so it is skipped)
python -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul && (set "PY=python" & goto :eof)
rem 3) standard per-user install folders (PATH is not refreshed right after winget)
for %%V in (313 312 311 310) do (
  if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" (
    set "PY="%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe""
    goto :eof
  )
)
goto :eof
