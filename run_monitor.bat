@echo off
chcp 65001 >nul
cd /d "%~dp0"
set FORCE_FLAG=
if /I "%1"=="--force" set FORCE_FLAG=--force
"%~dp0zhihuStock.venv\Scripts\python.exe" "%~dp0monitor.py" %FORCE_FLAG%
echo.
echo ---
echo 提示: 再次运行 run_monitor --force 可重新扫描当日全部内容
pause
