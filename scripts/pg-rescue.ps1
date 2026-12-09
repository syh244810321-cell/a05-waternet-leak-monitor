# pg-rescue.ps1 - PostgreSQL「服务启动后停止」一键诊断
# 用法：双击同级目录的 pg-rescue.bat（会自动提权到管理员）
# 只做诊断与提示：不自动杀进程、不启停任何服务。
#
# 核心判据只有一条 —— 看 5432 端口有没有监听：
#   有监听 + 服务显示 Stopped  -> 库其实在跑，是状态脱节，【别点启动】
#   无监听 + 有 postgres 残留  -> 真起不来，残留占着共享内存，清掉再启
#   无监听 + 无残留            -> 直接点启动即可

$ErrorActionPreference = 'Continue'
$PORT = 5432
$DATA = 'D:\Program Files\PostgreSQL\16\data'
$PGCTL = 'D:\Program Files\PostgreSQL\16\bin\pg_ctl.exe'
$SVC  = 'postgresql-x64-16'

Write-Host ''
Write-Host '==============================================' -ForegroundColor Cyan
Write-Host '  PostgreSQL 启动故障诊断  (pg-rescue)' -ForegroundColor Cyan
Write-Host '==============================================' -ForegroundColor Cyan
Write-Host ''

# ---- 0 环境 ----
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($isAdmin) { Write-Host '[环境] 管理员权限：有' -ForegroundColor Green }
else { Write-Host '[环境] 管理员权限：无（清理残留进程需要管理员）' -ForegroundColor Yellow }

# ---- 1 服务状态 ----
$svc = Get-Service $SVC -ErrorAction SilentlyContinue
if ($svc) { Write-Host ('[服务] ' + $SVC + ' = ' + $svc.Status) }
else { Write-Host ('[服务] ' + $SVC + ' 未找到') -ForegroundColor Yellow }

# ---- 2 端口监听（关键判据）----
$listen = Get-NetTCPConnection -LocalPort $PORT -State Listen -ErrorAction SilentlyContinue
if ($listen) {
    $lp = ($listen | Select-Object -First 1).OwningProcess
    Write-Host ('[端口] ' + $PORT + ' 正在监听，PID = ' + $lp) -ForegroundColor Green
} else {
    Write-Host ('[端口] ' + $PORT + ' 无监听') -ForegroundColor Yellow
}

# ---- 3 postgres 进程 ----
$procs = @(Get-Process postgres -ErrorAction SilentlyContinue)
Write-Host ('[进程] postgres.exe 共 ' + $procs.Count + ' 个')

# ---- 4 结论 ----
Write-Host ''
Write-Host '---------------- 结论 ----------------' -ForegroundColor Cyan
if ($listen -and $svc -and $svc.Status -eq 'Stopped') {
    Write-Host '数据库其实【正在正常运行】。' -ForegroundColor Green
    Write-Host '服务管理器显示 Stopped 只是状态脱节，库完全能用。'
    Write-Host '【不要点「启动」】点了必报「已存在的共享内存块仍在使用中」。'
    Write-Host ''
    Write-Host '想恢复状态显示（择机做，二选一）：'
    Write-Host '  a) 管理员执行下面这条，再回服务管理器点「启动」：'
    Write-Host ('     & "' + $PGCTL + '" stop -D "' + $DATA + '" -m fast')
    Write-Host '  b) 重启电脑（最彻底）'
}
elseif ((-not $listen) -and $procs.Count -gt 0) {
    Write-Host '真起不来：有残留进程占着共享内存。' -ForegroundColor Yellow
    Write-Host ''
    Write-Host '残留进程：'
    foreach ($p in $procs) {
        $st = '?'
        try { $st = $p.StartTime.ToString('MM-dd HH:mm:ss') } catch { }
        Write-Host ('   PID ' + $p.Id + '   启动于 ' + $st + '   句柄 ' + $p.HandleCount)
    }
    Write-Host ''
    Write-Host '修法（管理员权限执行下面这条）：' -ForegroundColor White
    Write-Host '   Get-Process postgres -ErrorAction SilentlyContinue | Stop-Process -Force' -ForegroundColor White
    Write-Host '然后回服务管理器点「启动」。'
    Write-Host '若杀不掉（进程卡在内核态），只能重启电脑。'
}
elseif ((-not $listen) -and $procs.Count -eq 0) {
    Write-Host '数据库没在跑，也没有残留进程。' -ForegroundColor Green
    Write-Host '直接去服务管理器点「启动」即可。'
}
else {
    Write-Host '一切正常：服务在跑，端口在听。' -ForegroundColor Green
}

# ---- 5 最近一次启动是怎么结束的 ----
Write-Host ''
Write-Host '------ 最近一次启动日志（重点看有没有「没有正确的关闭」）------' -ForegroundColor Cyan
$logDir = Join-Path $DATA 'log'
$log = Get-ChildItem $logDir -Filter 'postgresql-*.log' -ErrorAction SilentlyContinue |
       Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($log) {
    Write-Host ('文件: ' + $log.Name + '   (' + $log.LastWriteTime.ToString('MM-dd HH:mm') + ')')
    Get-Content $log.FullName -TotalCount 6 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host ('   ' + $_) }
} else {
    Write-Host '   （未找到日志文件）' -ForegroundColor Yellow
}

# ---- 6 checkpoint 写盘耗时（内存压力的指纹）----
Write-Host ''
Write-Host '------ 最近几次 checkpoint 写盘耗时（正常 < 1 秒）------' -ForegroundColor Cyan
$logs2 = Get-ChildItem $logDir -Filter 'postgresql-*.log' -ErrorAction SilentlyContinue |
         Sort-Object LastWriteTime -Descending | Select-Object -First 2
foreach ($f in $logs2) {
    Get-Content $f.FullName -ErrorAction SilentlyContinue |
      Where-Object { $_ -match 'checkpoint complete' } |
      Select-Object -Last 5 |
      ForEach-Object {
        if ($_ -match '(\d{2}:\d{2}:\d{2}).*wrote (\d+) buffers.*write=([\d.]+) s') {
            $t = $Matches[1]; $b = $Matches[2]; $w = $Matches[3]
            $col = 'Gray'
            if ([double]$w -gt 5) { $col = 'Red' } elseif ([double]$w -gt 1) { $col = 'Yellow' }
            Write-Host ('   ' + $t + '   wrote ' + $b + ' buffers   write = ' + $w + ' s') -ForegroundColor $col
        }
      }
}
Write-Host '   （> 5 秒标红 = 磁盘被换页拖垮，内存不足的直接指纹）'

# ---- 7 事件日志里的 PG 错误 ----
Write-Host ''
Write-Host '------ Windows 事件日志里的 PG 错误（近 2 小时）------' -ForegroundColor Cyan
try {
    $evts = Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=(Get-Date).AddHours(-2)} -ErrorAction SilentlyContinue |
            Where-Object { $_.ProviderName -match 'PostgreSQL' -and $_.LevelDisplayName -match '错误|Error' } |
            Select-Object -First 5
    if ($evts) {
        foreach ($e in $evts) {
            $m = ($e.Message -replace "`r`n", ' ')
            if ($m.Length -gt 110) { $m = $m.Substring(0, 110) + '...' }
            Write-Host ('   ' + $e.TimeCreated.ToString('HH:mm:ss') + '  ' + $m)
        }
    } else {
        Write-Host '   （近 2 小时无 PG 错误事件）' -ForegroundColor Green
    }
} catch {
    Write-Host '   （读取事件日志失败，跳过）' -ForegroundColor Yellow
}

Write-Host ''
Write-Host '==============================================' -ForegroundColor Cyan
Write-Host '  诊断结束' -ForegroundColor Cyan
Write-Host '==============================================' -ForegroundColor Cyan
Write-Host ''
