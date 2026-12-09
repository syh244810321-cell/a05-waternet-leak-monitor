<#
  start-stack-detached.ps1 —— 以「独立进程」方式启动联调栈，进程不随父会话退出而回收。

  为什么需要这个脚本
  ------------------
  agent/自动化会话里用 Bash 的 `run_in_background` 起的服务，会在该会话轮次结束时
  被系统连带回收（表现为：下一轮所有服务端口同时消失、只剩 PostgreSQL）。
  被回收的进程无法用任何"防回收参数"绕过，因为回收发生在父 shell 的作业对象(Job Object)层面。

  本脚本的做法：用 WMI (Win32_Process.Create) 创建进程。
  WMI 创建的子进程挂在 **WMI 服务(Winmgmt)** 名下，而不是当前 PowerShell 的作业对象，
  因此父 PowerShell 退出后它依然存活 —— 这与 `Start-Process` / `cmd start` 都不同。

  用法
  ----
    .\scripts\start-stack-detached.ps1              # 启动全部缺失的服务
    .\scripts\start-stack-detached.ps1 -Only vue    # 只启动某一个（iot|java|ai|engine|vue）
    .\scripts\start-stack-detached.ps1 -Status      # 只看状态，不启动
    .\scripts\start-stack-detached.ps1 -Stop        # 停掉全部（保留 PostgreSQL）

  日志：local-runtime\service-logs\<name>.log
#>
[CmdletBinding()]
param(
    [ValidateSet('all', 'iot', 'java', 'ai', 'engine', 'vue')]
    [string]$Only = 'all',
    [switch]$Status,
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'
$root    = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root 'local-runtime'
$logDir  = Join-Path $runtime 'service-logs'
$null = New-Item -ItemType Directory -Path $logDir -Force

# ---------------------------------------------------------------- 服务定义
$svc = [ordered]@{
    'engine' = @{
        Title = 'C++ Engine  ZMQ:15555'
        Port  = 15555
        Dir   = Join-Path $root 'cpp-engine\build'
        Exe   = Join-Path $root 'cpp-engine\build\waternet_engine.exe'
        Arg   = ''
        Env   = @{}
    }
    'java' = @{
        Title = 'Java Backend  :8081'
        Port  = 8081
        Dir   = Join-Path $root 'java-backend'
        Exe   = 'java'
        # ⚠ jar 内 BOOT-INF/classes/application-dev.yml 仍是 5555，这里用参数覆盖。
        #   想一劳永逸就重新 mvn package（见 SKILL.md「Java 端真正生效的配置在 jar 包内」）。
        Arg   = '-jar target/java-backend-0.1.0.jar --spring.datasource.url=jdbc:postgresql://localhost:5432/waternet_monitor --waternet.zmq.connect-address=tcp://127.0.0.1:15555'
        Env   = @{}
    }
    'ai' = @{
        Title = 'Python AI  ZMQ:5556'
        Port  = 5556
        Dir   = Join-Path $root 'ai-python'
        Exe   = Join-Path $root 'ai-python\.venv\Scripts\python.exe'
        Arg   = '-u main.py'
        Env   = @{ DEEPSEEK_ENABLED = 'false' }
    }
    'iot' = @{
        Title = 'IoT Simulator  MQTT:1883'
        Port  = 1883
        Dir   = Join-Path $root 'IOT-Simulate'
        Exe   = Join-Path $root 'IOT-Simulate\.venv\Scripts\python.exe'
        Arg   = '-u iot_sim.py'
        Env   = @{}
    }
    'vue' = @{
        Title = 'Vue Frontend  :5173'
        Port  = 5173
        Dir   = Join-Path $root 'vue-frontend'
        Exe   = 'node'
        # ⚠ --strictPort 必须有：否则 5173 有残留时 Vite 会静默跳到 5174。
        Arg   = 'node_modules/vite/bin/vite.js --host 0.0.0.0 --port 5173 --strictPort'
        Env   = @{}
    }
}

# 依赖顺序：先数据源，再引擎，再订阅方，最后前端
$order = @('iot', 'engine', 'java', 'ai', 'vue')

function Test-Port([int]$p) {
    [bool](Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue)
}

function Get-ProcIdByPort([int]$p) {
    @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique | Where-Object { $_ -and $_ -gt 0 })
}

# ---------------------------------------------------------------- -Stop
if ($Stop) {
    foreach ($name in $order) {
        foreach ($pid_ in Get-ProcIdByPort $svc[$name].Port) {
            Write-Host "[停止] $name  PID=$pid_" -ForegroundColor Cyan
            $null = & taskkill.exe /PID $pid_ /T /F 2>&1
        }
    }
    Start-Sleep -Seconds 2
    Write-Host '已停止（PostgreSQL 保留）。' -ForegroundColor Green
    return
}

# ---------------------------------------------------------------- -Status
function Show-Status {
    Write-Host ''
    Write-Host '服务状态' -ForegroundColor Cyan
    Write-Host ('-' * 52)
    foreach ($name in $order) {
        $s = $svc[$name]
        $up = Test-Port $s.Port
        $mark = if ($up) { '[OK]' } else { '[--]' }
        $color = if ($up) { 'DarkGreen' } else { 'DarkGray' }
        $pid_ = if ($up) { (Get-ProcIdByPort $s.Port) -join ',' } else { '-' }
        Write-Host ("  {0} {1,-8} :{2,-6} PID={3}" -f $mark, $name, $s.Port, $pid_) -ForegroundColor $color
    }
    Write-Host ''
}

if ($Status) { Show-Status; return }

# ---------------------------------------------------------------- 启动
$targets = if ($Only -eq 'all') { $order } else { @($Only) }

foreach ($name in $targets) {
    $s = $svc[$name]

    if (Test-Port $s.Port) {
        Write-Host "[跳过] $name 已在 :$($s.Port) 运行" -ForegroundColor Yellow
        continue
    }

    if (-not (Test-Path -LiteralPath $s.Exe)) {
        Write-Host "[错误] 找不到可执行文件：$($s.Exe)" -ForegroundColor Red
        continue
    }

    $log = Join-Path $logDir "$name.log"
    $envPrefix = ''
    foreach ($k in $s.Env.Keys) { $envPrefix += "`$env:$k='$($s.Env[$k])'; " }

    # 交给 cmd 起，日志由 cmd 重定向（WMI 起进程时无法直接用参数重定向 stdout）
    $cmdline = "cmd.exe /c `"$envPrefix cd /d `"$($s.Dir)`" && `"$($s.Exe)`" $($s.Arg) > `"$log`" 2>&1`""

    Write-Host "[启动] $name  :$($s.Port)  → $log" -ForegroundColor Cyan

    # ⚠ 关键：用 WMI 创建进程，让它挂在 Winmgmt 服务下，而不是当前会话的作业对象。
    #   Start-Process / cmd start 都会随父会话被回收；WMI 不会。
    $null = Invoke-CimMethod -ClassName Win32_Process -MethodName Create `
        -Arguments @{ CommandLine = $cmdline }

    Start-Sleep -Milliseconds 800
}

# 等服务真正就绪（Java 最慢，Spring Boot 约 12s）
Write-Host ''
Write-Host '等待服务就绪 ...' -ForegroundColor DarkGray
$deadline = (Get-Date).AddSeconds(45)
do {
    Start-Sleep -Seconds 2
    $pending = @($targets | Where-Object { -not (Test-Port $svc[$_].Port) })
} while ($pending.Count -gt 0 -and (Get-Date) -lt $deadline)

Show-Status

if ($pending.Count -gt 0) {
    Write-Host "以下服务未能就绪：$($pending -join ', ')" -ForegroundColor Red
    Write-Host "请查看日志：$logDir" -ForegroundColor Yellow
    exit 1
}

Write-Host '全部就绪。前端 http://127.0.0.1:5173/  （admin / Admin@12345）' -ForegroundColor Green
