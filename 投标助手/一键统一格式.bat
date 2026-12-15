@echo off
chcp 65001 >nul
title PROGEN VI Format Tool
cd /d "%~dp0"
if "%~1"=="" (
  echo 用法：把要统一格式的 Word 文件或整个文件夹，拖到本文件图标上。
  echo 统一后的文件放在原文件旁边，名字带 _新版VI，原文件不会被修改。
  echo.
  pause
  exit /b
)
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" "%~dp0vi_tool.py" %*
  goto end
)
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 vi_tool.py %*
  goto end
)
where python >nul 2>nul
if %errorlevel%==0 (
  python vi_tool.py %*
  goto end
)
echo 没有找到 Python。请先安装 Python 3.8 或更高版本，安装时勾选 "Add python.exe to PATH"。
:end
echo.
pause
