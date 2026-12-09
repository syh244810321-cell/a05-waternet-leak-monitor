# 智慧水务 — 单独启动 Python AI 研判模块（ZMQ SUB :15555 / PUB :5556）
#
# 用途：只拉起 ai-python（联调栈里的 [3/5]），不动 IoT/Java/C++/Vue。
# 前置：C++ 引擎在跑 —— AI 订阅它的 FLOW_AGG，没有引擎就没有数据可研判。
#
# 用法：
#   .\start-ai.ps1               # 新开独立终端窗口跑
#   .\start-ai.ps1 -Foreground   # 在当前窗口跑（Ctrl+C 退出，便于看日志）
#   .\start-ai.ps1 -Check        # 只做前置检查，不启动

[CmdletBinding()]
param(
    [switch]$Foreground,
    [switch]$Check
)

Set-Location $PSScriptRoot
. (Join-Path $PSScriptRoot 'scripts\stack-common.ps1')

# 复用 start-all.ps1 的服务定义，保证 Dir / 启动命令永远一致
$svc = Get-StackServices | Where-Object { $_.Name -eq 'ai' } | Select-Object -First 1
if (-not $svc) {
    Write-Host '[错误] 在 scripts\stack-common.ps1 里找不到 name=ai 的服务定义' -ForegroundColor Red
    exit 1
}

$aiDir  = $svc.Dir
$mainPy = Join-Path $aiDir 'main.py'
$keyEnv = Join-Path $aiDir 'apikey.env'
$projectRuntimePy = Join-Path (Split-Path -Parent $aiDir) 'runtime-venv\Scripts\python.exe'
$venvPy = Join-Path $aiDir '.venv\Scripts\python.exe'

Write-Host ''
Write-Host '========================================' -ForegroundColor Green
Write-Host '  WaterNet Python AI 研判模块' -ForegroundColor Green
Write-Host '========================================' -ForegroundColor Green
Write-Host ''

$fatal = $false

# ---- 1) 入口文件 ----
if (-not (Test-Path $mainPy)) {
    Write-Host "[错误] 未找到入口文件：$mainPy" -ForegroundColor Red
    $fatal = $true
} else {
    Write-Host "[OK] 入口 main.py" -ForegroundColor DarkGreen
}

# ---- 2) 运行时（uv / 已有 .venv / 裸 python 三级回退）----
$hasUv   = [bool](Get-Command uv.cmd -ErrorAction SilentlyContinue) -or `
           [bool](Get-Command uv -ErrorAction SilentlyContinue)
$hasProjectRuntime = Test-Path $projectRuntimePy
$hasVenv = Test-Path $venvPy

if ($hasProjectRuntime) {
    Write-Host '[OK] 项目 runtime-venv 可用（照片质检依赖已包含）' -ForegroundColor DarkGreen
} elseif ($hasUv) {
    Write-Host '[OK] uv 可用（首选）' -ForegroundColor DarkGreen
} elseif ($hasVenv) {
    Write-Host '[OK] 已有 .venv，直接用 .venv\Scripts\python.exe' -ForegroundColor DarkGreen
} else {
    # 裸 python 兜底，但依赖大概率不全
    $sysPy = Get-Command python -ErrorAction SilentlyContinue
    if ($sysPy) {
        Write-Host '[警告] 既没有 uv 也没有 .venv，将回退到系统 python。' -ForegroundColor Yellow
        Write-Host '       依赖（pyzmq / scikit-learn / numpy / httpx）可能缺失。' -ForegroundColor Yellow
        Write-Host '       建议：scoop install uv 或 pip install uv' -ForegroundColor DarkGray
    } else {
        Write-Host '[错误] 找不到 uv，也找不到 python，无法启动。' -ForegroundColor Red
        $fatal = $true
    }
}

if (-not $hasProjectRuntime -and -not $hasVenv) {
    Write-Host '[提示] 首次运行会创建 .venv 并下载依赖（scipy 约 35MB），约需 3 分钟。' -ForegroundColor Yellow
}

# ---- 3) Deepseek API Key（决定 AI_ALARM 发不发得出来）----
$key = ''
if (Test-Path $keyEnv) {
    $line = Get-Content -LiteralPath $keyEnv -Encoding UTF8 |
            Where-Object { $_ -match '^\s*DEEPSEEK_API_KEY\s*=' } | Select-Object -First 1
    if ($line) { $key = ($line -split '=', 2)[1].Trim().Trim('"').Trim("'") }
}

if ([string]::IsNullOrWhiteSpace($key)) {
    Write-Host '[警告] apikey.env 里没有 DEEPSEEK_API_KEY。' -ForegroundColor Yellow
    Write-Host '       → Deepseek 调用会失败，置信度停在规则分，AI_ALARM 发不出来。' -ForegroundColor Yellow
    Write-Host "       文件：$keyEnv" -ForegroundColor DarkGray
} else {
    $hint = if ($key.Length -gt 12) { $key.Substring(0, 8) + '...' + $key.Substring($key.Length - 4) } else { '（已配置）' }
    Write-Host "[OK] Deepseek key = $hint（有效性无法离线判断，401 会在运行日志里报）" -ForegroundColor DarkGreen
}

# ---- 4) 上游引擎是否在跑（没有它 AI 收不到数据）----
$engineUp = Test-ListeningPort -Port 15555
if ($engineUp) {
    Write-Host '[OK] C++ 引擎 :15555 在运行（AI 能收到 FLOW_AGG）' -ForegroundColor DarkGreen
} else {
    Write-Host '[警告] 15555 没有监听 —— C++ 引擎没起，AI 收不到任何 FLOW_AGG。' -ForegroundColor Yellow
    Write-Host '       先跑 .\start-engine.ps1' -ForegroundColor DarkGray
}

# ---- 5) 端口占用 ----
foreach ($busyPid in @(Get-ListeningProcessIds -Port 5556 | Select-Object -First 1)) {
    if ($busyPid) {
        Write-Host "[警告] 5556 已被 PID $busyPid 占用（AI 模块可能已在运行）。" -ForegroundColor Yellow
    }
    Write-Host '       如要重启，先执行 .\stop-ai.ps1' -ForegroundColor DarkGray
}

if ($fatal) { Write-Host ''; exit 1 }

if ($Check) {
    Write-Host ''
    Write-Host '[-Check] 仅检查，未启动。' -ForegroundColor Cyan
    Write-Host ''
    exit 0
}

# ---- 6) 启动 ----
$cmd = if ($hasProjectRuntime) {
    "& '$projectRuntimePy' -u main.py"
} else {
    $svc.Command
}

if ($Foreground) {
    Write-Host '[启动] 当前窗口运行（Ctrl+C 退出）' -ForegroundColor Cyan
    Write-Host "WorkDir: $aiDir" -ForegroundColor DarkGray
    Write-Host ''
    Set-Location -LiteralPath $aiDir
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Invoke-Expression $cmd
} else {
    # ⚠ Start-Process 返回了 PID ≠ 子进程真的起来了（受限环境会异步失败，报 0x800700e8）
    $block = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $cmd"
    $info = Start-StackTerminal -Title $svc.Title -WorkDir $aiDir -CommandBlock $block

    $ok = $false
    if ($hasProjectRuntime -or $hasVenv) {
        # 环境已就绪 → 秒级应能绑上 5556
        for ($i = 0; $i -lt 10; $i++) {
            Start-Sleep -Seconds 1
            if (Test-ListeningPort -Port 5556) { $ok = $true; break }
        }
    }

    if ($ok) {
        Write-Host "[启动] 已在新终端窗口运行，PID=$($info.pid)" -ForegroundColor Cyan
        Write-Host '       SUB :15555 ← C++ FLOW_AGG   PUB :5556 → Java AI_ALARM' -ForegroundColor DarkGray
        Write-Host '       停止：.\stop-ai.ps1' -ForegroundColor DarkGray
    } elseif ($hasProjectRuntime -or $hasVenv) {
        Write-Host '[警告] 新终端窗口未能拉起 AI 模块（窗口进程已退出）。' -ForegroundColor Yellow
        Write-Host '       若弹出 0x800700e8，说明当前环境无法创建新控制台窗口，' -ForegroundColor Yellow
        Write-Host '       不是模块本身的问题。改为在当前窗口直接运行：' -ForegroundColor Yellow
        Write-Host ''
        Set-Location -LiteralPath $aiDir
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
        Invoke-Expression $cmd
    } else {
        Write-Host "[启动] 已在新终端窗口运行，PID=$($info.pid)" -ForegroundColor Cyan
        Write-Host '       首次运行正在创建 .venv 并下载依赖（约 3 分钟），无法秒级校验。' -ForegroundColor Yellow
        Write-Host "       判定成功：窗口里出现 'ZMQ PUB 已绑定: tcp://127.0.0.1:5556' 即已就绪。" -ForegroundColor DarkGray
        Write-Host '       停止：.\stop-ai.ps1' -ForegroundColor DarkGray
    }
}

Write-Host ''
