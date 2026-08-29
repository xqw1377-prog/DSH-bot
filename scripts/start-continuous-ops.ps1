# 双市场持续值守（Windows）：关终端后仍保持 Shadow 运行。
# 不启动 6celue live14 / restart_live14，不碰 zisu.db，不开放 live。
# 用法：
#   .\scripts\start-continuous-ops.ps1
#   .\scripts\start-continuous-ops.ps1 -Command status
#   .\scripts\start-continuous-ops.ps1 -Command stop
#   .\scripts\start-continuous-ops.ps1 -Foreground   # 调试用，占住当前控制台
param(
    [ValidateSet("start", "status", "stop")]
    [string]$Command = "start",
    [switch]$Foreground
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$EnvFile = Join-Path $Root ".env.shadow"
if (-not (Test-Path $EnvFile)) {
    if (Test-Path (Join-Path $Root ".env.shadow.example")) {
        Copy-Item (Join-Path $Root ".env.shadow.example") $EnvFile
        Write-Host "created .env.shadow from example; fill DSH_CRYPTO_STATE_JSON first"
        exit 1
    }
    throw "missing .env.shadow"
}

Get-Content $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#") -or $line -notmatch "=") { return }
    $parts = $line.Split("=", 2)
    $name = $parts[0].Trim()
    $value = $parts[1].Trim().Trim("'").Trim('"')
    Set-Item -Path "Env:$name" -Value $value
}

if ($env:DSH_LOCAL_PAPER -eq "1") {
    throw "DSH_LOCAL_PAPER must be 0 for continuous-ops"
}
if ($env:QUANT_GATEWAY_READ_ONLY -ne "1") {
    throw "QUANT_GATEWAY_READ_ONLY must be 1"
}
if ($env:DSH_CRYPTO_MODE -eq "live" -or $env:DSH_A_SHARE_MODE -eq "live") {
    throw "continuous-ops refuses live"
}
if (-not $env:QUANT_GATEWAY_SNAPSHOT_DIR) {
    throw "QUANT_GATEWAY_SNAPSHOT_DIR is required"
}
if (-not $env:DSH_CRYPTO_STATE_JSON) {
    throw "DSH_CRYPTO_STATE_JSON is required"
}

$env:DSH_CRYPTO_MODE = "shadow"
$env:DSH_A_SHARE_MODE = "shadow"
$env:DSH_LOCAL_PAPER = "0"

if ($env:QUANT_GATEWAY_SNAPSHOT_DIR -notmatch '^[A-Za-z]:\\' -and -not $env:QUANT_GATEWAY_SNAPSHOT_DIR.StartsWith("/")) {
    $env:QUANT_GATEWAY_SNAPSHOT_DIR = Join-Path $Root $env:QUANT_GATEWAY_SNAPSHOT_DIR
}
New-Item -ItemType Directory -Force -Path $env:QUANT_GATEWAY_SNAPSHOT_DIR | Out-Null

$OpsDir = if ($env:DSH_OPS_DIR) { $env:DSH_OPS_DIR } else { Join-Path $Root ".data\continuous-ops" }
if ($OpsDir -notmatch '^[A-Za-z]:\\' -and -not $OpsDir.StartsWith("/")) {
    $OpsDir = Join-Path $Root $OpsDir
}
New-Item -ItemType Directory -Force -Path $OpsDir | Out-Null
$env:DSH_OPS_DIR = $OpsDir
if (-not $env:DSH_OPS_STATUS_FILE) {
    $env:DSH_OPS_STATUS_FILE = Join-Path $OpsDir "status.json"
}

$python = if (Test-Path (Join-Path $Root ".venv\Scripts\python.exe")) {
    Join-Path $Root ".venv\Scripts\python.exe"
} else { "python" }

$runner = Join-Path $Root "scripts\run_continuous_ops.py"

if ($Command -eq "status" -or $Command -eq "stop") {
    & $python $runner $Command
    exit $LASTEXITCODE
}

Write-Host "DSH continuous-ops: Shadow only. Does NOT start 6celue live14, ZISU docker, broker, or live."
Write-Host "Fault domains are isolated: control-plane / crypto / a-share"

$supPidFile = Join-Path $OpsDir "supervisor.pid"
if ((-not $Foreground) -and (Test-Path $supPidFile)) {
    $existing = (Get-Content $supPidFile | Select-Object -First 1).Trim()
    if ($existing -and (Get-Process -Id $existing -ErrorAction SilentlyContinue)) {
        Write-Host "already running pid=$existing"
        exit 0
    }
}

if ($Foreground) {
    & $python $runner start
    exit $LASTEXITCODE
}

# 分离进程：关闭当前控制台后值守继续。不是 start-local.sh 那种共享 EXIT trap。
$outLog = Join-Path $OpsDir "supervisor.out.log"
$errLog = Join-Path $OpsDir "supervisor.err.log"
$proc = Start-Process -FilePath $python -ArgumentList @($runner, "start") `
    -WorkingDirectory $Root `
    -WindowStyle Hidden `
    -RedirectStandardOutput $outLog `
    -RedirectStandardError $errLog `
    -PassThru
$pidFile = Join-Path $OpsDir "launcher.pid"
$proc.Id | Set-Content -Path $pidFile -Encoding ascii
Write-Host "continuous-ops detached pid=$($proc.Id)"
Write-Host "status: .\scripts\start-continuous-ops.ps1 -Command status"
Write-Host "stop:   .\scripts\start-continuous-ops.ps1 -Command stop"
Write-Host "task:   .\scripts\register-continuous-ops-task.ps1"
