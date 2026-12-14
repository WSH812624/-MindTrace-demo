@echo off
call "%~dp0portable\start.cmd" --smoke
if errorlevel 1 ( pause & exit /b 1 )
pause
