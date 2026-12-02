@echo off
chcp 65001 >nul
echo ===== WhaleChan 诊断工具 =====
echo.

echo [1/4] 检查 python.exe 进程...
tasklist | findstr "python.exe"
if %errorlevel% == 0 (
    echo    ^| 发现 python.exe 进程
) else (
    echo    ^| 未找到 python.exe 进程
)
echo.

echo [2/4] 检查 8001 端口...
netstat -ano | findstr ":8001"
if %errorlevel% == 0 (
    echo    ^| 8001 端口已被占用
) else (
    echo    ^| 8001 端口未被占用
)
echo.

echo [3/4] 检查虚拟环境...
if exist "C:/Users/asd/Desktop/Whale-Chan-QQbot/backend/.venv/Scripts/python.exe" (
    echo    ^| 虚拟环境存在
) else (
    echo    ^| 虚拟环境不存在！
)
echo.

echo [4/4] 尝试直接启动并捕获日志...
echo    正在启动，请等待 8 秒...
cd /d "C:/Users/asd/Desktop/Whale-Chan-QQbot/backend"
start /B "" ".venv\Scripts\python.exe" main.py run --env=dev > "logs\diagnose.log" 2>&1
timeout /t 8 /nobreak >nul

echo.
echo ===== 启动日志（最后 20 行）=====
type "logs\diagnose.log" | findstr /n "." | findstr "^.*:.*[0-9][0-9]:[0-9][0-9]" | tail -n 20
echo.

echo ===== 再次检查端口 =====
netstat -ano | findstr ":8001"
echo.

echo 诊断完成。请把上面的输出复制给我。
pause
