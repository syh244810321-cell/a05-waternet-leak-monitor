# WaterNet 本机一键启动（已适配新电脑环境）
# 数据库使用系统安装的 PostgreSQL 服务；Python 用各模块 .venv；Node/Java 取自 PATH。
# 日志写入 local-runtime/service-logs/，服务以隐藏窗口运行。

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
. (Join-Path $root 'scripts\stack-common.ps1')
$runtime = Join-Path $root 'local-runtime'
$logDir = Join-Path $runtime 'service-logs'
$null = New-Item -ItemType Directory -Path $logDir -Force

$iotPython  = Join-Path $root 'IOT-Simulate\.venv\Scripts\python.exe'
$aiPython   = Join-Path $root 'ai-python\.venv\Scripts\python.exe'
$vite       = Join-Path $root 'vue-frontend\node_modules\vite\bin\vite.js'
$jar        = Join-Path $root 'java-backend\target\java-backend-0.1.0.jar'
$cpp        = Join-Path $root 'cpp-engine\build\waternet_engine.exe'

foreach ($path in @($iotPython, $aiPython, $vite, $jar, $cpp)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Missing runtime file: $path"
    }
}
$java = (Get-Command java.exe -ErrorAction Stop).Source
$node = (Get-Command node.exe -ErrorAction Stop).Source

# PostgreSQL 使用系统服务（本机 postgresql-x64-16，:5432）
# ⚠ 判据必须查「**服务是否在跑**」，不能只看端口在不在听。
#   踩过的坑（2026-10-05）：postmaster 死后，残留子进程仍持有监听套接字，
#   5432 会一直显示 LISTENING，但没有任何进程 accept —— 客户端 TCP 握手能成，
#   却永远读不到数据，表现为后端 JDBC 卡在 enableSSL 超时、Spring 启动失败、前端 502。
#   只看端口会被这种「僵尸端口」骗过去，从而跳过启动服务这一步。
$pgSvcName = 'postgresql-x64-16'
$pgSvc = Get-Service -Name $pgSvcName -ErrorAction SilentlyContinue
if (-not $pgSvc) {
    throw "找不到服务 $pgSvcName，请确认 PostgreSQL 16 已安装。"
}
if ($pgSvc.Status -ne 'Running') {
    Write-Host "[提示] PostgreSQL 服务状态为 $($pgSvc.Status)，尝试启动 ..." -ForegroundColor Yellow
    try {
        Start-Service -Name $pgSvcName -ErrorAction Stop
    } catch {
        throw @"
启动 $pgSvcName 失败：$($_.Exception.Message)
若 5432 端口被残留的 postgres.exe 占着（netstat 显示 LISTENING 但进程表里没有对应 PID），
请以【管理员身份】先执行： taskkill /F /IM postgres.exe  然后重跑本脚本。
"@
    }
    Start-Sleep -Seconds 5
    $pgSvc = Get-Service -Name $pgSvcName -ErrorAction SilentlyContinue
    if ($pgSvc.Status -ne 'Running') {
        throw "PostgreSQL 服务仍未启动（当前 $($pgSvc.Status)），请手动启动 $pgSvcName 后重试。"
    }
}
Write-Host "[OK] PostgreSQL 服务 $pgSvcName 正在运行（:5432）" -ForegroundColor DarkGreen

function Start-LocalConsole {
    param(
        [string]$Title,
        [string]$WorkDir,
        [string]$CommandBlock
    )

    $inner = @(
        'chcp 65001 | Out-Null'
        '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8'
        '[Console]::InputEncoding = [System.Text.Encoding]::UTF8'
        '$OutputEncoding = [System.Text.Encoding]::UTF8'
        "`$host.UI.RawUI.WindowTitle = '$Title'"
        "Set-Location -LiteralPath '$WorkDir'"
        "Write-Host '>>> $Title' -ForegroundColor Cyan"
        "Write-Host 'WorkDir: $WorkDir'"
        "Write-Host ''"
        $CommandBlock
    ) -join [Environment]::NewLine

    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($inner))
    Start-Process -FilePath 'powershell.exe' -ArgumentList @(
        '-NoExit',
        '-ExecutionPolicy', 'Bypass',
        '-EncodedCommand', $encoded
    ) -WindowStyle Hidden | Out-Null
}

$iotDir = Join-Path $root 'IOT-Simulate'
$aiDir = Join-Path $root 'ai-python'
$javaDir = Join-Path $root 'java-backend'
$cppDir = Join-Path $root 'cpp-engine\build'
$vueDir = Join-Path $root 'vue-frontend'
$iotLog = Join-Path $logDir 'iot.log'
$javaLog = Join-Path $logDir 'java.log'
$aiLog = Join-Path $logDir 'ai.log'
$cppLog = Join-Path $logDir 'cpp.log'
$vueLog = Join-Path $logDir 'vue.log'

if (-not (Test-ListeningPort -Port 1883) -and -not (Test-ListeningPort -Port 5020)) {
    Start-LocalConsole 'WaterNet [1/5] IoT Simulator' $iotDir "& '$iotPython' -u iot_sim.py *>> '$iotLog'"
    Start-Sleep -Seconds 3
} else {
    Write-Host 'IoT Simulator is already running; skip duplicate start.' -ForegroundColor Yellow
}

if (-not (Test-ListeningPort -Port 8081)) {
    # ⚠ 必须显式覆盖 ZMQ 连接地址：这里用的是**预编译 jar**，它内嵌的
    #   BOOT-INF/classes/application-dev.yml 仍是旧端口 5555（jar 构建于端口迁移之前），
    #   而 C++ 引擎已经迁到 15555（见 scripts/set-zmq-port.ps1）。
    #   不覆盖的后果：后端去连 5555 → 收不到 FLOW_AGG / AI_ALARM，
    #   表现为「看板没有聚合曲线、没有 AI 告警、不自动建单」，但服务看起来一切正常。
    #   一劳永逸：停掉后端后 `mvn -o -DskipTests package` 重新打包，内嵌副本会同步。
    Start-LocalConsole 'WaterNet [2/5] Java Backend :8081' $javaDir "& '$java' -jar '$jar' --server.port=8081 --spring.datasource.url=jdbc:postgresql://localhost:5432/waternet_monitor --spring.datasource.password=CHANGE_ME_LOCALLY --waternet.zmq.connect-address=tcp://127.0.0.1:15555 *>> '$javaLog'"
    Write-Host '  等待 18 秒（Spring Boot 启动）...' -ForegroundColor DarkGray
    Start-Sleep -Seconds 18
} else {
    Write-Host 'Java Backend is already running; skip duplicate start.' -ForegroundColor Yellow
}

if (-not (Test-ListeningPort -Port 5556)) {
    Start-LocalConsole 'WaterNet [3/5] Python AI ZMQ:5556' $aiDir "`$env:DEEPSEEK_ENABLED='false'; & '$aiPython' -u main.py *>> '$aiLog'"
    Start-Sleep -Seconds 3
} else {
    Write-Host 'Python AI is already running; skip duplicate start.' -ForegroundColor Yellow
}

if (-not (Test-ListeningPort -Port 15555)) {
    Start-LocalConsole 'WaterNet [4/5] C++ Engine ZMQ:15555' $cppDir "& '$cpp' *>> '$cppLog'"
    Start-Sleep -Seconds 2
} else {
    Write-Host 'C++ Engine is already running; skip duplicate start.' -ForegroundColor Yellow
}

if (-not (Test-ListeningPort -Port 5173)) {
    # 监听局域网，便于维修工手机访问拍照页；浏览器仍可用 localhost 打开。
    # ⚠ 必须加 --strictPort：不加的话 Vite 发现 5173 被临时占用（TIME_WAIT、上一个实例
    #   还没退干净）会自动改跳到 5174，演示地址就跟文档/投屏对不上了。
    Start-LocalConsole 'WaterNet [5/5] Vue Frontend :5173' $vueDir "& '$node' '$vite' --host 0.0.0.0 --port 5173 --strictPort *>> '$vueLog'"
} else {
    Write-Host 'Vue Frontend is already running; skip duplicate start.' -ForegroundColor Yellow
}

Write-Host ''
Write-Host 'WaterNet local startup commands have been issued.' -ForegroundColor Green
Write-Host 'Frontend: http://127.0.0.1:5173/'
Write-Host 'Backend: http://127.0.0.1:8081/'
Write-Host 'Login: admin / Admin@12345'
