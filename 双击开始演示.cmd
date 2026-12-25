@echo off
setlocal
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONSTARTUP="
set "PYTHONNOUSERSITE=1"
set "NODE_OPTIONS="
set "BOOT=%~dp0portable\judge_windows.py"
py -3.14 -I -B -c "import sys; assert sys.version_info[:2] == (3,14)" >nul 2>nul
if not errorlevel 1 goto launcher
set "PY=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if exist "%PY%" goto direct
set "PY=%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
if exist "%PY%" goto direct
python -I -B -c "import sys; assert sys.version_info[:2] == (3,14)" >nul 2>nul
if errorlevel 1 goto missing
set "PY=python"
:direct
"%PY%" -I -B "%BOOT%" %*
goto result
:launcher
py -3.14 -I -B "%BOOT%" %*
:result
if not errorlevel 1 exit /b 0
if /i "%~1"=="--offline-smoke" exit /b 1
pause
exit /b 1
:missing
echo Python 3.14 is required. See README.md.
if /i "%~1"=="--offline-smoke" exit /b 1
pause
exit /b 1
