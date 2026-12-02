@echo off
chcp 65001 >nul
setlocal
REM ==========================================================================
REM  WhaleChan 后端 · 前台启动（有窗口，方便看日志/排查）
REM  双击运行即可；关掉窗口 = 停止服务
REM ==========================================================================

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..\..") do set "PROJ=%%~fI"
set "BACKEND=%PROJ%\backend"

if not exist "%BACKEND%\.venv\Scripts\python.exe" (
    echo [错误] 找不到虚拟环境: %BACKEND%\.venv
    echo        请先在 backend 目录执行依赖安装
    pause
    exit /b 1
)

cd /d "%BACKEND%"
echo ==========================================
echo  WhaleChan 后端启动中 ...
echo  项目目录: %BACKEND%
echo  访问地址: http://127.0.0.1:8001/
echo  停止服务: 关闭本窗口，或运行 stop.bat
echo ==========================================
echo.

".venv\Scripts\python.exe" main.py run --env=dev

echo.
echo [服务已退出]
pause
