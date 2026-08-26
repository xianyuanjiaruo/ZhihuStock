$proc = Start-Process -FilePath 'F:\GitCode\zhihuStock\zhihuStock.venv\Scripts\python.exe' -ArgumentList 'F:\GitCode\zhihuStock\cron_runner.py','monitor' -NoNewWindow -RedirectStandardOutput 'F:\GitCode\zhihuStock\cron_output.txt' -RedirectStandardError 'F:\GitCode\zhihuStock\cron_error.txt' -PassThru
$timeouted = $false
$sw = [System.Diagnostics.Stopwatch]::StartNew()
while (!$proc.HasExited -and $sw.Elapsed.TotalSeconds -lt 120) {
    Start-Sleep -Milliseconds 1000
}
if (!$proc.HasExited) {
    $proc.Kill()
    $timeouted = $true
}
if ($timeouted) { 'TIMEOUT' } else { 'EXITED' }
