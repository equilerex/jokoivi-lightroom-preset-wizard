@echo off
rem Double-click to set up or update Preset Wizard on Windows.
setlocal
cd /d "%~dp0"
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo Python 3.10 or newer isn't installed. Get it from https://www.python.org/downloads/ and run this again.
  if not defined CI pause
  exit /b 1
)
%PY% install.py %*
set "RESULT=%ERRORLEVEL%"
if not defined CI pause
exit /b %RESULT%
