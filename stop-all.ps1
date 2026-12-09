# 智慧水务 — 一键停止（按与启动相反的顺序关闭终端进程树）
# 顺序: Vue → C++ → Python AI → Java → IoT
# 用法: .\stop-all.ps1

Set-Location $PSScriptRoot
. (Join-Path $PSScriptRoot 'scripts\stack-common.ps1')

Write-Host ''
Write-Host '========================================' -ForegroundColor Yellow
Write-Host '  智慧水务联调栈 — 一键停止' -ForegroundColor Yellow
Write-Host '========================================' -ForegroundColor Yellow
Write-Host ''

$state = Read-StackState
$stopped = 0

if ($state -and $state.services) {
    $stopOrder = @{ vue = 0; cpp = 1; ai = 2; java = 3; iot = 4 }
    $list = @($state.services) | Sort-Object { if ($stopOrder.ContainsKey($_.name)) { $stopOrder[$_.name] } else { 99 } }

    foreach ($svc in $list) {
        $svcPid = [int]$svc.pid
        if ($svcPid -le 0) { continue }
        Write-Host "停止 $($svc.title) (PID $svcPid) ..." -ForegroundColor Cyan
        Stop-ProcessTree -ProcessId $svcPid
        $stopped++
        Start-Sleep -Milliseconds 500
    }
} else {
    Write-Host '未找到运行记录，将按端口清理残留进程 ...' -ForegroundColor Yellow
}

# 端口兜底（与启动顺序相反）
Write-Host '清理常用服务端口 ...' -ForegroundColor DarkGray
Stop-PortListeners -Ports @(5173, 15555, 5556, 8081, 5020, 1883)

if (Test-Path $script:StackStateFile) {
    Remove-Item -LiteralPath $script:StackStateFile -Force
}

Write-Host ''
Write-Host "已停止 $stopped 个终端进程树，并完成端口清理。" -ForegroundColor Green
Write-Host '（PostgreSQL 为系统服务，未自动停止）' -ForegroundColor DarkGray
Write-Host ''
