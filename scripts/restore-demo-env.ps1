<#
  restore-demo-env.ps1 —— 演示结束后，把 engine.env 里被演示脚本改过的项还原回去。

  背景（务必读完再改这个脚本）
  ---------------------------
  演示脚本 `start-algorithm-demo.ps1` 会把 `AGG_INTERVAL_SEC` 临时改成 60s，
  并把这个"旧值"记到备份 `.demo-engine.env.backup`。演示结束要还原。

  历史上这里出过两次事故，都是因为**还原方式**而不是备份内容：

  1) 最初备份是**整份文件拷贝**（含 ZMQ_BIND）。备份文件若因演示被 Ctrl+C
     打断而残留数天，还原时会把当年的老端口 5555 一起恢复 → 与 Android
     模拟器 adb 抢端口 → HBuilderX 报"没有检测到设备"。
     → 所以现在备份**只存被改的那一项**，端口永不进备份。

  2) 改成"只存一行"之后，`stop-all.bat` 里还留着老的 `Copy-Item 备份 → engine.env`
     整份覆盖逻辑，于是**用那一行把完整配置覆盖掉**，engine.env 只剩
     `AGG_INTERVAL_SEC=60`，ZMQ_BIND/PG_CONN 全丢，引擎静默回退到 5555。
     → 所以现在**所有还原都走本脚本**，且写入前必须校验配置完整性。

  用法：.\scripts\restore-demo-env.ps1 [-Quiet]
#>
[CmdletBinding()]
param([switch]$Quiet)

$ErrorActionPreference = 'Stop'
$root   = Split-Path -Parent $PSScriptRoot
$config = Join-Path $root 'cpp-engine\build\config\engine.env'
$backup = Join-Path $root '.demo-engine.env.backup'

function Say([string]$msg, [string]$color = 'Gray') {
    if (-not $Quiet) { Write-Host $msg -ForegroundColor $color }
}

if (-not (Test-Path -LiteralPath $backup)) {
    Say '[OK] 无演示残留，engine.env 保持原样' 'DarkGray'
    exit 0
}
if (-not (Test-Path -LiteralPath $config)) {
    throw "Missing engine config: $config"
}

# ---- 1) 从备份里只取 AGG_INTERVAL_SEC（新格式=就一行；老格式=整份 .env，同样只抽这一行）----
$backupText = [System.IO.File]::ReadAllText($backup)
$intervalLine = [regex]::Match($backupText, '(?m)^AGG_INTERVAL_SEC=\d+\s*$').Value

if (-not $intervalLine) {
    Write-Warning "备份里没有 AGG_INTERVAL_SEC，不动 engine.env（备份：$backup）"
    Remove-Item -LiteralPath $backup -Force
    exit 0
}

# ---- 2) 只替换那一行，其余原样保留 ----
$cfg = [System.IO.File]::ReadAllText($config)

if ($cfg -notmatch '(?m)^AGG_INTERVAL_SEC=\d+\s*$') {
    # 配置里连这一行都没有（说明已被破坏）——拒绝写，避免越弄越糟
    throw "engine.env 缺少 AGG_INTERVAL_SEC，疑似已损坏，拒绝还原。请手工检查：$config"
}

$newCfg = [regex]::Replace($cfg, '(?m)^AGG_INTERVAL_SEC=\d+\s*$', $intervalLine.Trim())

# ---- 3) ⚠ 写前校验：新内容不得丢失关键配置项 ----
#   这是防"备份把配置文件清空"这类事故的最后一道闸。
$required = @('PG_CONN', 'ZMQ_BIND', 'NOISE_QUERY_MIN', 'EPANET_INP')
$missing = @($required | Where-Object { $newCfg -notmatch ("(?m)^" + [regex]::Escape($_) + "\s*=") })
if ($missing.Count -gt 0) {
    throw ("拒绝写入：还原后的内容会丢失关键配置项 {0}。" -f ($missing -join ', ')) +
          "（这通常意味着备份格式不对，请检查 $backup）"
}

[System.IO.File]::WriteAllText($config, $newCfg, [System.Text.UTF8Encoding]::new($false))
Remove-Item -LiteralPath $backup -Force

Say ("[OK] engine.env 已还原（{0}，其余配置项未动）" -f $intervalLine.Trim()) 'Green'
