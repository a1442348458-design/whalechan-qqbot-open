@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
REM ==========================================================================
REM  一键更新部署（Windows 双击运行）
REM  用法：双击本文件 = 更新后端； 命令行传 --web 可同时重建前端
REM ==========================================================================

set "SCRIPT_DIR=%~dp0"

REM ---- 定位 Git Bash ----
set "BASH="
for %%P in (
  "%ProgramFiles%\Git\bin\bash.exe"
  "%ProgramFiles(x86)%\Git\bin\bash.exe"
  "%LocalAppData%\Programs\Git\bin\bash.exe"
  "C:\Program Files\Git\bin\bash.exe"
  "D:\Program Files\Git\bin\bash.exe"
) do (
  if not defined BASH if exist %%P set "BASH=%%~P"
)
if not defined BASH (
  for /f "delims=" %%B in ('where bash 2^>nul') do (
    if not defined BASH set "BASH=%%B"
  )
)
if not defined BASH (
  echo [错误] 未找到 Git Bash，请先安装 Git for Windows。
  echo        下载：https://git-scm.com/download/win
  pause
  exit /b 1
)

echo 使用 Git Bash: %BASH%
echo.
"%BASH%" "%SCRIPT_DIR%deploy-update.sh" %*

echo.
pause
