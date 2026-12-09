# WaterNet algorithm demo launcher
# Usage:
#   .\start-algorithm-demo.ps1 -Scenario gradual
#   .\start-algorithm-demo.ps1 -Scenario burst
#
# This temporarily shortens the C++ aggregation interval and injects a reproducible fault scenario.
# Run .\stop-algorithm-demo.ps1 when finished; it restores the original configuration.

[CmdletBinding()]
param(
    [ValidateSet('normal', 'gradual', 'burst', 'mixed')]
    [string]$Scenario = 'gradual',

    # 聚合周期不得小于 60 秒。cpp-engine/src/main.cpp 用
    # flow_window_min = max(1, AGG_INTERVAL_SEC/60) 取查询窗口，周期低于 60s 时
    # 窗口固定为 1 分钟却每 15 秒刷新一次，相邻窗口重叠 4 倍，瞬时爆管会被
    # 抹成每步约 0.05 的斜坡，低于 leak_analyzer.py 的 0.08 变点判定地板，
    # 导致 burst 场景永远只能被判成 GRADUAL。
    [ValidateRange(60, 600)]
    [int]$IntervalSec = 60,

    # 研判器需要 ZONE_MIN_SAMPLES=5 个完整 DMA 窗口才能建立基线。
    [ValidateRange(0, 1200)]
    [int]$WarmupSec = 360
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$config = Join-Path $root 'cpp-engine\build\config\engine.env'
$backup = Join-Path $root '.demo-engine.env.backup'
$stopScript = Join-Path $root 'stop-all.ps1'
$startScript = Join-Path $root 'start-local.ps1'
# 必须在调用子脚本之前算好：stop-all.ps1 会点源 scripts\stack-common.ps1，
# 往本作用域带回同名变量，之后再引用 $root 就可能拿到空值。
$runtimeDir = Join-Path $root 'local-runtime'
$archiveDir = Join-Path $runtimeDir 'demo-records'

foreach ($path in @($config, $stopScript, $startScript)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Missing demo file: $path"
    }
}

if (Test-Path -LiteralPath $backup) {
    # 上次演示未正常收尾（如脚本被中途打断）：先还原 engine.env 再继续，不阻塞本次启动
    #
    # ⚠ 这里曾造成一个很难查的故障（2026-09-21 实测踩坑）：
    #   备份是**整份文件拷贝**，其中包含 ZMQ_BIND。如果备份是几天前留下的
    #   （演示被 Ctrl+C 打断、stop-algorithm-demo.ps1 没跑到），它会把
    #   当时的老端口（5555）一起还原回来 —— 于是"引擎改用 15555"的迁移被
    #   静默撤销，5555 与 Android 模拟器 adb 抢端口，HBuilderX 报"没有检测到设备"。
    #   现象是"改好的配置过一阵自己变回 5555"，极难定位。
    #
    # 因此：**只还原 AGG_INTERVAL_SEC，绝不还原 ZMQ_BIND**（端口属于环境/机器配置，
    # 不是演示参数）。并且备份超过 12 小时就只告警不还原，避免陈旧数据污染。
    $backupAge = (Get-Date) - (Get-Item -LiteralPath $backup).LastWriteTime
    if ($backupAge.TotalHours -gt 12) {
        Write-Warning ("Stale demo backup ({0:N1}h old) ignored - NOT restoring it." -f $backupAge.TotalHours)
        Write-Warning '  (A stale backup used to revert ZMQ_BIND and break the emulator port. See script comments.)'
        Remove-Item -LiteralPath $backup -Force
    } else {
        Write-Warning 'Unfinished demo backup found; restoring AGG_INTERVAL_SEC only (ZMQ_BIND is never restored).'
        $backupText = [System.IO.File]::ReadAllText($backup)
        $curText    = [System.IO.File]::ReadAllText($config)
        $m = [regex]::Match($backupText, '(?m)^AGG_INTERVAL_SEC=\d+\s*$')
        if ($m.Success) {
            $curText = [regex]::Replace($curText, '(?m)^AGG_INTERVAL_SEC=\d+\s*$', $m.Value.Trim())
            [System.IO.File]::WriteAllText($config, $curText, [System.Text.UTF8Encoding]::new($false))
        }
        Remove-Item -LiteralPath $backup -Force
    }
}

$content = [System.IO.File]::ReadAllText($config)
$intervalPattern = '(?m)^AGG_INTERVAL_SEC=\d+\s*$'
$intervalMatches = [regex]::Matches($content, $intervalPattern)
if ($intervalMatches.Count -ne 1) {
    throw "Expected exactly one AGG_INTERVAL_SEC entry in engine.env, found $($intervalMatches.Count)."
}

#> 备份**只记录被改动的那一项**（AGG_INTERVAL_SEC），不整份拷贝文件。
#> 整份拷贝会把 ZMQ_BIND 一起冻进备份，还原时静默撤销端口迁移（见上方注释的踩坑记录）。
$prevInterval = [regex]::Match($content, $intervalPattern).Value.Trim()
[System.IO.File]::WriteAllText($backup, $prevInterval, [System.Text.UTF8Encoding]::new($false))
$updated = [regex]::Replace($content, $intervalPattern, "AGG_INTERVAL_SEC=$IntervalSec")
[System.IO.File]::WriteAllText($config, $updated, [System.Text.UTF8Encoding]::new($false))

# These variables affect child processes only; they are not persisted in the user environment.
# 模拟器与 AI 研判模块各自独立进程，靠这个共同的轮次标识把注入真值和告警留痕对上。
$runStamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$env:SWN_DEMO_RUN_ID = $runStamp
$env:SWN_SIM_SCENARIO = $Scenario
$env:SWN_SIM_LEAK_ZONE_ID = '1'
$env:SWN_SIM_LEAK_START_AFTER_SEC = [string]$WarmupSec
$rampSec = '1'
# 渐进式要跨约 10 个聚合窗口爬坡，每步增量才会低于变点判定地板，
# 否则“渐进”在时间轴上看起来和爆管一样是阶跃，分类失去意义。
# mixed 也必须给长爬坡：它经 SCENARIO_ZONES 把 zone 1 配成 gradual，
# 而 burst 分支本来就无条件立即拉满、忽略 ramp，所以这里对两者同时生效。
if ($Scenario -eq 'gradual' -or $Scenario -eq 'mixed') { $rampSec = '600' }
$maxRate = '0.22'
if ($Scenario -eq 'burst') { $maxRate = '0.28' }
$env:SWN_SIM_LEAK_RAMP_SEC = $rampSec
$env:SWN_SIM_LEAK_MAX_RATE = $maxRate

# mixed：多分区同时注入，一次展示 常态/渐进/突发 三种状态
# 鄞州DMA(1)=渐进，海曙DMA(2)=突发，奉化DMA(3)=正常对照
$env:SWN_SIM_SCENARIO_ZONES = ''
if ($Scenario -eq 'mixed') {
    $env:SWN_SIM_SCENARIO_ZONES = '1=gradual,2=burst'
}

function Clear-DemoEnvironment {
    Remove-Item Env:SWN_DEMO_RUN_ID -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_SCENARIO -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_SCENARIO_ZONES -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_LEAK_ZONE_ID -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_LEAK_START_AFTER_SEC -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_LEAK_RAMP_SEC -ErrorAction SilentlyContinue
    Remove-Item Env:SWN_SIM_LEAK_MAX_RATE -ErrorAction SilentlyContinue
}

try {
    Write-Host "Preparing algorithm demo: scenario=$Scenario, interval=${IntervalSec}s, warmup=${WarmupSec}s" -ForegroundColor Cyan
    & $stopScript

    # 留痕文件是追加写的。归档上一轮（改名而非删除，可回溯），保证本轮两份文件同源。
    # 自带 try/catch：这是锦上添花，绝不能让它搞挂演示启动。
    # acoustic-* 两个也要归档：声学定位是秒级节奏、与产销差链路分开跑，
    # acoustic-locations.jsonl 会被 Java 侧读来做 GIS 图层 ——
    # 不归档的话，新一轮演示刚开始时图上还挂着上一轮的位置。
    # （acoustic-frames.jsonl 即使留着也不会污染：AI 侧的 AcousticWorker
    #   启动时会把读指针顶到文件末尾，只处理启动后新增的帧。）
    try {
        foreach ($leaf in @('ground-truth.jsonl', 'ai-alarms.jsonl',
                            'acoustic-frames.jsonl', 'acoustic-locations.jsonl')) {
            $live = Join-Path $runtimeDir $leaf
            if (-not (Test-Path -LiteralPath $live)) { continue }
            if (-not (Test-Path -LiteralPath $archiveDir)) {
                New-Item -ItemType Directory -Path $archiveDir -Force | Out-Null
            }
            Move-Item -LiteralPath $live -Destination (Join-Path $archiveDir "$runStamp-$leaf") -Force
            Write-Host "Archived previous $leaf -> local-runtime\demo-records\$runStamp-$leaf"
        }
    } catch {
        Write-Warning "留痕归档失败（不影响演示）：$($_.Exception.Message)"
    }

    & $startScript
    Write-Host ''
    Write-Host 'Demo started. Open http://127.0.0.1:5173/ or /screen to view algorithm evidence.' -ForegroundColor Green
    Write-Host 'Expected: normal baseline first, then event type, confidence, evidence, and candidate pipes.' -ForegroundColor Green
    Write-Host 'When finished run: .\stop-algorithm-demo.ps1' -ForegroundColor Yellow
}
catch {
    Write-Warning "Demo startup failed: $($_.Exception.Message)"
    # ⚠ 不要用 Copy-Item / File.Copy 把备份整份盖回 engine.env：
    #   备份只含一行 AGG_INTERVAL_SEC，整份覆盖会清空配置（ZMQ_BIND/PG_CONN 全丢，
    #   引擎静默回退 5555 → 与模拟器抢端口）。统一走 restore-demo-env.ps1。
    $restore = Join-Path $PSScriptRoot 'scripts\restore-demo-env.ps1'
    if (Test-Path -LiteralPath $backup) {
        try {
            & $restore
            Write-Warning 'engine.env restored (AGG_INTERVAL_SEC only).'
        } catch {
            Write-Warning "engine.env 还原失败，请手工检查：$config"
            Write-Warning "  $($_.Exception.Message)"
        }
    }
    Clear-DemoEnvironment
    throw
}
