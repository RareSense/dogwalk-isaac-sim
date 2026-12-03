@echo off
setlocal
cd /d "%~dp0"
if not exist "%ISAAC_PYTHON%" (
  echo Set ISAAC_PYTHON to the Python executable for your Isaac Sim installation.
  exit /b 1
)
"%ISAAC_PYTHON%" -u "%~dp0run_scene.py" %*
set "SCENE_EXIT=%ERRORLEVEL%"
if not "%SCENE_EXIT%"=="0" if "%~1"=="" pause
exit /b %SCENE_EXIT%
