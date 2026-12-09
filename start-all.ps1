# 智慧水务 — 一键启动（按联调顺序依次打开终端）
# 顺序: PostgreSQL(前置) → IoT → Java → Python AI → C++ → Vue
# 用法: 双击 start-all.bat，或右键「使用 PowerShell 运行」本文件
# 每个服务在独立的可见终端窗口中运行，关闭对应窗口即停止该服务。

Set-Location $PSScriptRoot
. (Join-Path $PSScriptRoot 'scripts\stack-common.ps1')

Write-Host ''
Write-Host '========================================' -ForegroundColor Green
Write-Host '  智慧水务联调栈 — 一键启动' -ForegroundColor Green
Write-Host '========================================' -ForegroundColor Green
Write-Host ''

$existing = Read-StackState
if ($existing -and $existing.services) {
    Write-Host '检测到已有运行记录 (.waternet-stack.json)。' -ForegroundColor Yellow
    Write-Host '若服务已在运行，请先执行 .\stop-all.ps1 再启动。' -ForegroundColor Yellow
    $ans = Read-Host '仍要继续启动? (y/N)'
    if ($ans -notmatch '^[yY]') { exit 0 }
}

if (-not (Confirm-DatabasePortOpen)) {
    Write-Host '[提示] 未检测到本机 5432 端口监听，请确认 PostgreSQL 已启动。' -ForegroundColor Yellow
} else {
    Write-Host '[OK] PostgreSQL :5432 已就绪' -ForegroundColor DarkGreen
}

$entries = @()
$services = Get-StackServices

foreach ($svc in $services) {
    if ($svc.SkipIf) {
        Write-Host "[跳过] $($svc.Name) — 可执行文件不存在" -ForegroundColor Yellow
        continue
    }

    Write-Host "启动 $($svc.Title) ..." -ForegroundColor Cyan
    try {
        $info = Start-StackTerminal -Title $svc.Title -WorkDir $svc.Dir -CommandBlock $svc.Command
        $entries += @{
            name  = $svc.Name
            title = $svc.Title
            pid   = $info.pid
        }
        if ($svc.WaitAfterSec -gt 0) {
            Write-Host "  等待 $($svc.WaitAfterSec) 秒 ..." -ForegroundColor DarkGray
            Start-Sleep -Seconds $svc.WaitAfterSec
        }
    } catch {
        Write-Host "  启动失败: $_" -ForegroundColor Red
    }
}

Save-StackState -Entries $entries

Write-Host ''
Write-Host '全部启动命令已下发（各服务在独立终端窗口中运行）。' -ForegroundColor Green
Write-Host '  前端: http://localhost:5173' -ForegroundColor White
Write-Host '  后端: http://localhost:8081' -ForegroundColor White
Write-Host '  账号: admin / Admin@12345' -ForegroundColor White
Write-Host ''
Write-Host '停止服务请运行: .\stop-all.ps1' -ForegroundColor DarkGray
Write-Host ''
