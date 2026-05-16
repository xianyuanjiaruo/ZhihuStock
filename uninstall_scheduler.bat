@echo off
chcp 65001 >nul
echo ============================================
echo  zhihuStock — 卸载定时任务
echo ============================================
echo.

schtasks /delete /tn "zhihuStock-monitor" /f >nul 2>&1
if %errorlevel% equ 0 (
    echo  ✅ 已删除: zhihuStock-monitor
) else (
    echo  ⚠ 未找到: zhihuStock-monitor
)

schtasks /delete /tn "zhihuStock-aggregate" /f >nul 2>&1
if %errorlevel% equ 0 (
    echo  ✅ 已删除: zhihuStock-aggregate
) else (
    echo  ⚠ 未找到: zhihuStock-aggregate
)

echo.
echo ============================================
echo  卸载完成
echo ============================================
pause
