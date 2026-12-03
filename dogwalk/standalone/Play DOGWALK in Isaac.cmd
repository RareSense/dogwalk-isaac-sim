@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUNBUFFERED=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "%ISAAC_PYTHON%" (
  echo Set ISAAC_PYTHON to the Python executable from your Isaac Sim installation.
  exit /b 1
)
"%ISAAC_PYTHON%" -u "%~dp0launch_isaac.py" %*
set "DOGWALK_EXIT=%ERRORLEVEL%"
if not "%DOGWALK_EXIT%"=="0" if "%~1"=="" pause
exit /b %DOGWALK_EXIT%
