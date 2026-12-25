@echo off
rem Double-click to set up or update Preset Wizard on Windows.
setlocal
cd /d "%~dp0"
set "PY="
rem The newest Python is tried last: libraries need some months to support it
for %%V in (3.14 3.13 3.12 3.11 3.10) do if not defined PY py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
if not defined PY py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3"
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
