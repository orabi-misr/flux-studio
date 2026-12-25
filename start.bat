@echo off
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)

if not defined PY (
  echo.
  echo  Python 3 is not installed on this PC.
  echo  Install it from https://www.python.org/downloads/ and run start.bat again.
  echo  ^(Tick "Add python.exe to PATH" during setup.^)
  echo.
  pause
  exit /b 1
)

%PY% run.py
if errorlevel 1 pause
endlocal
