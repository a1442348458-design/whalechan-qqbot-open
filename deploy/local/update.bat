@echo off
echo WhaleChan Update Deploy
echo =======================
echo.
"%~dp0..\..\backend\.venv\Scripts\python.exe" "%~dp0update.py"
echo.
pause
