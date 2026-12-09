# 智慧水务 — 停止 C++ 实时计算引擎（waternet_engine.exe / ZMQ :15555）
# 用法：.\stop-engine.ps1

[CmdletBinding()]
param()

Set-Location $PSScriptRoot

$found = $false

# 1) 按进程名收
$procs = Get-Process -Name 'waternet_engine' -ErrorAction SilentlyContinue
if ($procs) {
    $found = $true
    foreach ($p in $procs) {
        Write-Host "[停止] waternet_engine.exe  PID=$($p.Id)" -ForegroundColor Cyan
        $null = & taskkill.exe /PID $p.Id /T /F 2>$null
    }
}

# 2) 兜底：按 15555 端口占用者收
$busy = Get-NetTCPConnection -LocalPort 15555 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
if ($busy) {
    $found = $true
    Write-Host "[停止] 占用 15555 的进程 PID=$($busy.OwningProcess)" -ForegroundColor Cyan
    $null = & taskkill.exe /PID $busy.OwningProcess /T /F 2>$null
}

if ($found) {
    # ⚠ 不要杀了就直接报成功：taskkill 可能失败（进程已退出 / 权限不足 / 受限会话里
    #   被拦），不核实就打印 [OK] 会让人以为停干净了 —— 下次启动撞端口时白排查。
    #   实测踩过：受限会话下 taskkill 抛"无法在管道中间运行文档"，脚本却照样报成功。
    Start-Sleep -Milliseconds 600
    $left = Get-Process -Name 'waternet_engine' -ErrorAction SilentlyContinue
    $stillBusy = Get-NetTCPConnection -LocalPort 15555 -State Listen -ErrorAction SilentlyContinue |
                 Select-Object -First 1
    if ($left -or $stillBusy) {
        Write-Host '[失败] 引擎仍在运行 —— 端口 15555 未释放' -ForegroundColor Red
        if ($left) { Write-Host "        残留进程 PID=$($left.Id -join ',')" -ForegroundColor Red }
        if ($stillBusy) { Write-Host "        15555 仍被 PID=$($stillBusy.OwningProcess) 占用" -ForegroundColor Red }
        Write-Host '        手动处理：Stop-Process -Id <PID> -Force' -ForegroundColor Yellow
        exit 1
    }
    Write-Host '[OK] 引擎已停止（已核实进程与 15555 均已释放）' -ForegroundColor Green
} else {
    Write-Host '[信息] 没有在运行的 C++ 引擎' -ForegroundColor Yellow
}

Write-Host ''
