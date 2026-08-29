# 注册 DSH 自有的 Windows 计划任务。不要复用 6celue 的 register_*_task.ps1。
# 默认当前用户登录时拉起 Shadow 值守；不启动 live14，不开放 live。
param(
    [ValidateSet("logon", "startup")]
    [string]$Trigger = "logon",
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$TaskName = "DSH-ContinuousOps"
$Starter = Join-Path $Root "scripts\start-continuous-ops.ps1"

if ($Unregister) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "unregistered $TaskName"
    } else {
        Write-Host "$TaskName not registered"
    }
    exit 0
}

if (-not (Test-Path $Starter)) {
    throw "missing $Starter"
}

$arg = "-NoProfile -ExecutionPolicy Bypass -File `"$Starter`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg -WorkingDirectory $Root
if ($Trigger -eq "startup") {
    $taskTrigger = New-ScheduledTaskTrigger -AtStartup
} else {
    $taskTrigger = New-ScheduledTaskTrigger -AtLogOn
}
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $taskTrigger `
    -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "registered $TaskName ($Trigger). DSH-owned; not a 6celue task."
Write-Host "start now:  .\scripts\start-continuous-ops.ps1"
Write-Host "status:     .\scripts\start-continuous-ops.ps1 -Command status"
Write-Host "unregister: .\scripts\register-continuous-ops-task.ps1 -Unregister"
