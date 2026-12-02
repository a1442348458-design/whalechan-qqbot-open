@echo off
chcp 65001 >nul
echo 正在取消 WhaleChan 开机自启...
schtasks /Delete /TN "WhaleChanBackend" /F
echo 已删除计划任务 WhaleChanBackend
echo.
pause
