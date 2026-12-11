@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHON=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo [ERROR] Project Python not found. Run uv sync in the backend directory.
  pause
  exit /b 1
)
"%PYTHON%" -X utf8 "%~dp0deploy\qq_relogin.py" %*
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
