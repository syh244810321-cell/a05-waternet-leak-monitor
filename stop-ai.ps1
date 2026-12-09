# 智慧水务 — 停止 Python AI 研判模块（ai-python / ZMQ :5556）
# 用法：.\stop-ai.ps1
#
# ⚠ 只杀 AI 模块，绝不动 IoT 模拟器（也是 python.exe），所以不能按进程名 python 杀。

[CmdletBinding()]
param()

Set-Location $PSScriptRoot
. (Join-Path $PSScriptRoot 'scripts\stack-common.ps1')

$targets = New-Object System.Collections.Generic.HashSet[int]

# ---- 1) 5556 端口的持有者（最精确）----
foreach ($processId in @(Get-ListeningProcessIds -Port 5556)) {
    if ($processId -and $processId -gt 0) {
        [void]$targets.Add([int]$processId)
    }
}

# ---- 2) 命令行里同时含 ai-python 与 main.py 的 python 进程（兜底）----
try {
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction Stop |
        Where-Object {
            $_.CommandLine -and
            $_.CommandLine -match 'ai-python' -and
            $_.CommandLine -match 'main\.py'
        } |
        ForEach-Object { [void]$targets.Add([int]$_.ProcessId) }
} catch {
    # CIM 不可用时忽略，靠端口持有者那一路
}

if ($targets.Count -eq 0) {
    Write-Host '[信息] 没有在运行的 Python AI 模块' -ForegroundColor Yellow
    Write-Host ''
    exit 0
}

foreach ($procId in $targets) {
    $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
    $name = if ($p) { $p.ProcessName } else { '?' }
    Write-Host "[停止] $name  PID=$procId" -ForegroundColor Cyan
    $null = & taskkill.exe /PID $procId /T /F 2>&1
}

# ---- 3) 杀掉后必须回头校验 ----
# ⚠ 有过真实教训：taskkill 失败（进程刚退出、权限不足、PID 已被复用）
#   时脚本照样打印 [OK]，用户以为停了，其实 5556 还占着。
#   "打印了 OK" ≠ "真的停了"，所以这里必须重新探测端口。
Start-Sleep -Seconds 2
$still = @(Get-ListeningProcessIds -Port 5556)
if ($still.Count -gt 0) {
    Write-Host "[错误] 5556 仍被 PID $($still -join ', ') 占用 —— AI 模块没停干净。" -ForegroundColor Red
    Write-Host '       手动执行：taskkill /PID <上面的PID> /T /F' -ForegroundColor Yellow
    Write-Host ''
    exit 1
}

Write-Host '[OK] Python AI 模块已停止（5556 已释放）' -ForegroundColor Green
Write-Host ''
