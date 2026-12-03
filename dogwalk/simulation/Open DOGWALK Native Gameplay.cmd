@echo off
setlocal
cd /d "%~dp0"
if not exist "%ISAAC_PYTHON%" (
  echo Set ISAAC_PYTHON to the Python executable for Isaac Sim 6.2.
  exit /b 1
)
"%ISAAC_PYTHON%" -u "%~dp0simulation\run_native_gameplay.py" %*
exit /b %ERRORLEVEL%

