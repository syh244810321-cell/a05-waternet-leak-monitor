# Stop the WaterNet algorithm demo and restore the original C++ aggregation configuration.

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$config = Join-Path $root 'cpp-engine\build\config\engine.env'
$backup = Join-Path $root '.demo-engine.env.backup'
$stopScript = Join-Path $root 'stop-all.ps1'

function Clear-DemoEnvironment {
    Remove-Item Env:SWN_SIM_SCENARIO -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_LEAK_ZONE_ID -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_LEAK_START_AFTER_SEC -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_LEAK_RAMP_SEC -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_LEAK_MAX_RATE -ErrorAction SilentlyContinue
}

if (-not (Test-Path -LiteralPath $backup)) {
    Write-Host 'No algorithm demo backup found; stopping services only.' -ForegroundColor Yellow
    if (Test-Path -LiteralPath $stopScript) { & $stopScript }
    Clear-DemoEnvironment
    return
}

if (-not (Test-Path -LiteralPath $config)) {
    throw "Missing engine config: $config"
}

if (Test-Path -LiteralPath $stopScript) {
    & $stopScript
}

# 还原 engine.env 里被演示改过的项。
# ⚠ 必须走 scripts\restore-demo-env.ps1，不要在这里自己写 Copy-Item / WriteAllText：
#   历史上 stop-all.bat 里那份"整份覆盖"的还原逻辑，把只含一行 AGG_INTERVAL_SEC 的
#   备份整个盖到了 engine.env 上，导致 ZMQ_BIND/PG_CONN 全丢、引擎静默回退 5555。
#   统一入口 + 写前完整性校验 = 不会再发生。
& (Join-Path $PSScriptRoot 'scripts\restore-demo-env.ps1')
Clear-DemoEnvironment
