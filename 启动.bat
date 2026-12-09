@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 优先运行打包好的 exe（自带管理员提权）
if exist "%~dp0dist\WinOpt.exe" (
    start "" "%~dp0dist\WinOpt.exe"
    exit /b 0
)

rem 没有 exe 时回退到源码运行
set "PY="
where pythonw >nul 2>nul && set "PY=pythonw"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo.
  echo [错误] 未找到 dist\WinOpt.exe，也未检测到 Python 3。
  echo 请先安装 Python 3.8 或更高版本：https://www.python.org/downloads/
  echo 安装时请勾选 "Add Python to PATH"。
  echo.
  pause
  exit /b 1
)

start "" %PY% "%~dp0app.py"
