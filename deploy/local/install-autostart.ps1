# ==========================================================================
#  WhaleChan 后端 · 注册开机自启（登录时自动启动，后台无窗口）
#  无需管理员权限，直接运行即可
#  执行方式：右键「使用 PowerShell 运行」，或运行同目录的 install-autostart.bat
# ==========================================================================

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbs       = Join-Path $scriptDir 'start-hidden.vbs'

if (-not (Test-Path $vbs)) {
    Write-Host "[错误] 找不到启动脚本: $vbs" -ForegroundColor Red
    exit 1
}

Write-Host "=== 1/3 注册计划任务（登录时自动启动） ==="
$action    = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('"' + $vbs + '"')
$trigger   = New-ScheduledTaskTrigger -AtLogOn
$principal = New-ScheduledTaskPrincipal -UserId ("$env:USERDOMAIN\$env:USERNAME") -LogonType Interactive -RunLevel Limited
$settings  = New-ScheduledTaskSettingsSet `
                -AllowStartIfOnBatteries `
                -DontStopIfGoingOnBatteries `
                -StartWhenAvailable `
                -MultipleInstances IgnoreNew `
                -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask -TaskName 'WhaleChanBackend' `
                       -Action $action -Trigger $trigger `
                       -Principal $principal -Settings $settings `
                       -Description 'WhaleChan QQ 机器人后端（登录时自启，后台运行）' -Force | Out-Null

$t = Get-ScheduledTask -TaskName 'WhaleChanBackend'
Write-Host ("  已注册: " + $t.TaskName + " | 状态: " + $t.State) -ForegroundColor Green

Write-Host "=== 2/3 关闭睡眠/休眠（保证息屏时程序继续运行） ==="
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
powercfg /change disk-timeout-ac 0
Write-Host "  已设置：插电时【不睡眠、不休眠、硬盘不关闭】（息屏不受影响，程序照常运行）" -ForegroundColor Green

Write-Host "=== 3/3 立即启动一次 ==="
Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + $vbs + '"') -WindowStyle Hidden
Start-Sleep -Seconds 6
$p = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
     Where-Object { $_.CommandLine -and $_.CommandLine -like '*main.py*run*' }
if ($p) {
    Write-Host ("  后端已启动，PID: " + ($p.ProcessId -join ', ')) -ForegroundColor Green
} else {
    Write-Host "  未检测到后端进程，请查看 backend\logs\ 下的日志" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "完成。管理面板: http://127.0.0.1:8001/" -ForegroundColor Cyan
Write-Host "取消自启请运行: uninstall-autostart.ps1"
