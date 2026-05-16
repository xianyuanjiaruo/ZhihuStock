@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ╔══════════════════════════════════════════╗
echo ║     zhihuStock — 每日一键启动           ║
echo ╚══════════════════════════════════════════╝
echo.
echo 启动时间: %date% %time%

set VENV_PYTHON=%~dp0zhihuStock.venv\Scripts\python.exe

if not exist "%VENV_PYTHON%" (
    echo.
    echo [错误] 未找到虚拟环境
    echo 请先运行: python -m venv zhihuStock.venv
    pause
    exit /b 1
)

echo.
echo ──── [1/2] 检测最新博文 ────
"%VENV_PYTHON%" "%~dp0monitor.py"
echo.

echo ──── [2/2] 汇总今日股票 ────
"%VENV_PYTHON%" "%~dp0aggregate.py"
echo.

echo ╔══════════════════════════════════════════╗
echo ║     今日检测完成！                       ║
echo ║     定时调度: install_scheduler.bat      ║
echo ╚══════════════════════════════════════════╝
pause
