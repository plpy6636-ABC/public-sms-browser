@echo off
chcp 65001 >nul
title 公开短信浏览 - 本地同步服务（使用时请勿关闭）
cd /d "%~dp0"

echo.
echo   正在启动「公开短信浏览」本地同步服务...
echo   启动后会自动打开浏览器，这个黑窗口请保持开着。
echo.

py -3 server.py
if errorlevel 1 (
  echo.
  echo   py 启动器不可用，尝试 python ...
  python server.py
)

echo.
echo   服务已停止。如果上面有红色报错，请把窗口截图发给助手。
pause
