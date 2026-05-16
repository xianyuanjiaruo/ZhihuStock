@echo off
chcp 65001 >nul
cd /d "%~dp0"
"%~dp0zhihuStock.venv\Scripts\python.exe" "%~dp0aggregate.py"
pause
