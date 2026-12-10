@echo off
rem The DOGWALK gate encounter in NVIDIA Isaac Sim. Options after the name go to the player, for example
rem   "Play the gate encounter.cmd" --controller controllers\gate_blocker.py --attempts 3
setlocal
cd /d "%~dp0"
if not defined ISAAC_PYTHON if exist "C:\isaacsim\python.bat" set "ISAAC_PYTHON=C:\isaacsim\python.bat"
if not defined ISAAC_PYTHON (
  echo NVIDIA Isaac Sim 6.2 was not found at C:\isaacsim. Set ISAAC_PYTHON to its Python and run this again:
  echo   set ISAAC_PYTHON=D:\path\to\isaacsim\python.bat
  echo or, if you installed Isaac Sim with pip, the python.exe of that environment.
  pause
  exit /b 1
)
call "%ISAAC_PYTHON%" -u "%~dp0launch.py" %*
set CODE=%ERRORLEVEL%
if not "%CODE%"=="0" pause
exit /b %CODE%
