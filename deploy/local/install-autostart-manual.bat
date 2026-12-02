@echo off
chcp 65001 >nul
echo ==========================================
echo  WhaleChan 后端 · 注册开机自启
echo ==========================================
echo.

set "XML_PATH=C:\Users\asd\Desktop\Whale-Chan-QQbot\deploy\local\WhaleChanBackend.xml"

schtasks /Create /TN "WhaleChanBackend" /XML "%XML_PATH%" /F
if %errorlevel% neq 0 (
    echo [错误] 注册计划任务失败，请尝试右键「以管理员身份运行」
    pause
    exit /b 1
)

echo [1/3] 计划任务已注册: WhaleChanBackend
echo.

echo [2/3] 设置电源选项（插电时不睡眠、不休眠、硬盘不关闭）...
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
powercfg /change disk-timeout-ac 0
echo 电源选项已更新。
echo.

echo [3/3] 立即启动 WhaleChan 后端...
start /min wscript.exe "C:\Users\asd\Desktop\Whale-Chan-QQbot\deploy\local\start-hidden.vbs"
timeout /t 3 /nobreak >nul

echo.
echo ==========================================
echo  完成！后端将在每次登录时自动启动。
echo  管理面板: http://127.0.0.1:8001/
echo ==========================================
pause
