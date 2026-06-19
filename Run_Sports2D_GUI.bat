@echo off
setlocal

set "ROOT=%~dp0"
set "PYTHON=D:\Application\Anaconda\envs\sports3d\python.exe"

if not exist "%PYTHON%" (
  echo Could not find Python at "%PYTHON%".
  echo Please edit Run_Sports2D_GUI.bat if your sports3d environment moved.
  pause
  exit /b 1
)

echo Checking Python dependencies...
"%PYTHON%" -c "import importlib.util, subprocess, sys; missing=[m for m,p in {'plotly':'plotly','openpyxl':'openpyxl'}.items() if importlib.util.find_spec(m) is None]; print('Missing: '+', '.join(missing) if missing else 'Dependencies OK'); subprocess.check_call([sys.executable, '-m', 'pip', 'install', *missing]) if missing else None"
if errorlevel 1 (
  echo Failed to install required dependencies.
  pause
  exit /b 1
)

cd /d "%ROOT%"
"%PYTHON%" -m sports2d_automation.app

if errorlevel 1 pause
