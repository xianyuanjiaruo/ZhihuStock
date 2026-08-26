@echo off
chcp 65001 >nul
echo 📊 每日复盘简报生成中...
echo.

cd /d "%~dp0"

set VENV_PYTHON=zhihuStock.venv\Scripts\python.exe
if not exist "%VENV_PYTHON%" (
    echo ❌ 虚拟环境不存在，请先运行 startup.bat
    pause
    exit /b 1
)

"%VENV_PYTHON%" -X utf8 daily_review.py %*

echo.
pause
