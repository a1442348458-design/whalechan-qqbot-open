# WhaleChan 后端 · 停止脚本
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$proj      = Split-Path -Parent (Split-Path -Parent $scriptDir)
$backend   = Join-Path $proj 'backend'

$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
         Where-Object { $_.CommandLine -and $_.CommandLine -like "*$backend*main.py*" }

if ($procs) {
    foreach ($p in $procs) {
        try {
            Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
            Write-Host ("  已停止后端进程 PID " + $p.ProcessId)
        } catch {
            Write-Host ("  停止 PID " + $p.ProcessId + " 失败: " + $_.Exception.Message)
        }
    }
    Write-Host "WhaleChan 后端已停止。"
} else {
    Write-Host "没有找到运行中的 WhaleChan 后端进程。"
}
