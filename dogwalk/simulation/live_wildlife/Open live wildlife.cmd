@echo off
setlocal
cd /d "%~dp0"
if not exist "%ISAAC_PYTHON%" (
  echo Set ISAAC_PYTHON to the Isaac Sim 6.2 Python executable.
  pause
  exit /b 1
)
"%ISAAC_PYTHON%" -u "%~dp0run_wildlife.py" "%~dp0.." --view --visitor rover
if errorlevel 1 pause
