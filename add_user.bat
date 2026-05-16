@echo off
chcp 65001 >nul
title 添加知乎博主监控
cd /d "%~dp0"

echo ====================================
echo   添加知乎博主到股票监控列表
echo ====================================
echo.
echo 步骤：
echo 1. 在浏览器打开知乎博主的个人主页
echo 2. URL 格式: https://www.zhihu.com/people/xxxxx
echo 3. 复制 URL 末尾的那段 ID
echo.
echo 也可以手动编辑 users.json 文件
echo.

set /p NAME=博主昵称: 
if "%NAME%"=="" goto :cancel

set /p TOKEN=URL Token: 
if "%TOKEN%"=="" goto :cancel

set /p NOTE=备注（可选）: 

:: 读取现有配置，追加新用户
python -c "
import json, os
path = r'F:\WEBUIdata\Agent-browserData\zhihuStock\users.json'
with open(path, 'r', encoding='utf-8') as f:
    data = json.load(f)
data['users'].append({
    'name': '%NAME%',
    'url_token': '%TOKEN%',
    'active': True,
    'note': '%NOTE%'
})
with open(path, 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
print('✓ 已添加: %NAME%')
"

echo.
echo 已添加到监控列表，下次轮询（30分钟）生效
echo 如果想立即检查，可以手动运行：
echo   python monitor.py
echo.
pause
goto :eof

:cancel
echo.
echo 已取消
pause
