# zhihuStock — PowerShell Launcher (UTF-8 原生，无乱码)
param(
    [ValidateSet("monitor", "aggregate", "hot_stocks", "deliver", "setup", "scheduler")]
    [string]$Task = "monitor"
)

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $ProjectRoot "zhihuStock.venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[错误] 未找到虚拟环境: $VenvPython" -ForegroundColor Red
    Write-Host "请先运行: python -m venv zhihuStock.venv"
    exit 1
}

$ScriptMap = @{
    monitor    = "monitor.py"
    aggregate  = "aggregate.py"
    hot_stocks = "hot_stocks.py"
    deliver    = "deliver.py"
    setup      = "setup.py"
    scheduler  = "scheduler.py"
}

$ScriptPath = Join-Path $ProjectRoot $ScriptMap[$Task]

Write-Host "╔═══════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "║   zhihuStock — $Task" -ForegroundColor Cyan
Write-Host "╚═══════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

Set-Location $ProjectRoot
& $VenvPython $ScriptPath $args

Write-Host ""
Write-Host "任务完成。按任意键退出..." -ForegroundColor Green
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
