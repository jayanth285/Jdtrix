@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto deps
where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
if not exist ".venv\Scripts\python.exe" (
  echo Python 3.11 or newer is needed. Get it from https://www.python.org/downloads/ and run this again.
  pause
  exit /b 1
)
:deps
fc /b requirements.txt .venv\installed.txt >nul 2>nul && goto run
echo Setting up Jdtrix. This happens once and takes a minute...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 ( echo Setup failed. Check your internet connection and try again. & pause & exit /b 1 )
copy /y requirements.txt .venv\installed.txt >nul
:run
".venv\Scripts\python.exe" -m jdtrix %*
if errorlevel 1 pause
