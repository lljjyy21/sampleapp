@echo off
chcp 65001 >nul
title PROGEN Bid Assistant
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 start.py %*
  goto end
)
where python >nul 2>nul
if %errorlevel%==0 (
  python start.py %*
  goto end
)
echo.
echo 没有找到 Python。请先安装 Python 3.8 或更高版本：
echo   https://www.python.org/downloads/windows/
echo 安装时勾选 "Add python.exe to PATH"，装好后重新双击本文件。
:end
echo.
pause
