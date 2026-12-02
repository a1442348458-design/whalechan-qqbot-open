@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "DEPLOY_ARGS=%*"
if "%~1"=="" set "DEPLOY_ARGS=--interactive"
if not exist "backend\.venv\Scripts\python.exe" (
  echo [ERROR] Project Python environment not found: backend\.venv
  echo Run uv sync in the backend directory first.
  pause
  exit /b 1
)
"backend\.venv\Scripts\python.exe" -X utf8 "%~dpn0.py" %DEPLOY_ARGS%
set "DEPLOY_EXIT_CODE=%ERRORLEVEL%"
echo.
if not "%DEPLOY_EXIT_CODE%"=="0" echo [ERROR] Deployment failed. See the output above.
"backend\.venv\Scripts\python.exe" -X utf8 -c "print('\u6309\u4efb\u610f\u952e\u5173\u95ed\u7a97\u53e3\u2026')"
pause >nul
exit /b %DEPLOY_EXIT_CODE%
