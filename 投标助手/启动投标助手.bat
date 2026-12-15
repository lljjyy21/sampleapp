@echo off
chcp 65001 >nul
title PROGEN Bid Assistant
cd /d "%~dp0"
rem 安装包装的版本自带 Python（runtime 文件夹），设置保存在 ProgramData 下，升级和重装不会丢
if exist "%~dp0runtime\python.exe" (
  if not exist "%ProgramData%\ProgenBid" mkdir "%ProgramData%\ProgenBid"
  "%~dp0runtime\python.exe" "%~dp0start.py" --config "%ProgramData%\ProgenBid\config.json" %*
  goto end
)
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
