@echo off
chcp 65001 >nul
if /i "%~1"=="--legacy-dev" (
    shift
    call "%~dp0portable\start.cmd" %1 %2 %3 %4 %5 %6 %7 %8 %9
    exit /b %errorlevel%
)
echo [提示] 评委体验请使用「双击开始演示.cmd」（默认关闭原文诊断并启用隔离自检）。正在为您转发至演示入口...
call "%~dp0双击开始演示.cmd" %*
exit /b %errorlevel%
