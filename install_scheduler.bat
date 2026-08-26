@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo  zhihuStock — 安装定时任务
echo ============================================
echo.

set TASK_DIR=%~dp0
set VENV_PYTHON=%TASK_DIR%zhihuStock.venv\Scripts\python.exe
set SCHEDULER=%TASK_DIR%scheduler.py

if not exist "%VENV_PYTHON%" (
    echo [错误] 未找到虚拟环境: %VENV_PYTHON%
    echo 请先运行: python -m venv zhihuStock.venv
    pause
    exit /b 1
)

echo [1/2] 创建定时任务: zhihuStock-monitor
echo   频率: 每 15 分钟
echo   时段: 周一至周五 08:00~18:30
echo.
schtasks /create /tn "zhihuStock-monitor" ^
    /sc minute /mo 15 ^
    /st 08:00 /et 18:30 ^
    /d MON,TUE,WED,THU,FRI ^
    /tr "\"%VENV_PYTHON%\" \"%SCHEDULER%\" monitor" ^
    /f >nul 2>&1

if %errorlevel% equ 0 (
    echo    ✅ 创建成功
) else (
    echo    ⚠ 创建失败（可能需要管理员权限）
)

echo.
echo [2/2] 创建定时任务: zhihuStock-aggregate
echo   频率: 每 1 小时
echo   时段: 周一至周五 08:00~18:30
echo.
schtasks /create /tn "zhihuStock-aggregate" ^
    /sc hourly ^
    /st 08:30 /et 18:30 ^
    /d MON,TUE,WED,THU,FRI ^
    /tr "\"%VENV_PYTHON%\" \"%SCHEDULER%\" aggregate" ^
    /f >nul 2>&1

if %errorlevel% equ 0 (
    echo    ✅ 创建成功
) else (
    echo    ⚠ 创建失败（可能需要管理员权限）
)

echo.
echo.
echo [3/3] 创建定时任务: zhihuStock-hotstocks
   说明: 汇总表推送后 1 分钟推送热点关注表
   频率: 每 1 小时（逢 01 分）
   时段: 周一至周五 08:00~18:30
echo.
schtasks /create /tn "zhihuStock-hotstocks" ^
    /sc hourly ^
    /mo 1 ^
    /st 08:01 /et 18:31 ^
    /d MON,TUE,WED,THU,FRI ^
    /tr "\"%VENV_PYTHON%\" \"%TASK_DIR%hot_stocks.py\"" ^
    /f >nul 2>&1

if %errorlevel% equ 0 (
    echo    ✅ 创建成功
) else (
    echo    ⚠ 创建失败（可能需要管理员权限）
)

echo.
echo ============================================
echo  安装完成！
echo.
echo  手动运行测试:
echo    %VENV_PYTHON% %SCHEDULER% monitor
echo    %VENV_PYTHON% %SCHEDULER% aggregate
echo    %VENV_PYTHON% %TASK_DIR%hot_stocks.py
echo ============================================
pause
