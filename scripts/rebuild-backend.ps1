# WaterNet 后端重打包（安全版）
# 前提：后端已停止（8081 空闲）。java -jar 运行中覆盖 jar 会让 JVM 后续懒加载类失败。
# 用法：双击 scripts\rebuild-backend.bat（.ps1 直接双击是记事本打开，不会执行）。
# 编码：必须存为 UTF-8 with BOM —— PS 5.1 读无 BOM 文件会按 GBK 解码，中文进字符串会破坏语法边界。
$ErrorActionPreference = 'Stop'

$root    = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'java-backend'
$JARNAME = 'java-backend-0.1.0.jar'

Write-Host '=== WaterNet 后端重打包 ===' -ForegroundColor Cyan

# --- 闸门 1：8081 必须空闲 ---
$listen = Get-NetTCPConnection -LocalPort 8081 -State Listen -ErrorAction SilentlyContinue
if ($listen) {
    Write-Host '[拒绝] 8081 正在监听 —— 后端还在运行。' -ForegroundColor Red
    Write-Host '       覆盖运行中的 jar 会导致 JVM 后续 NoClassDefFoundError。' -ForegroundColor Yellow
    Write-Host '       请先运行 stop-background.bat，再重跑本脚本。' -ForegroundColor Yellow
    exit 1
}
Write-Host '  [1/4] 8081 空闲 ............. 通过'

# --- 闸门 2：页面文件余量（红线：< 2GB 时 mvn 会 OOM） ---
$os   = Get-CimInstance Win32_OperatingSystem
$free = [math]::Round($os.FreeVirtualMemory / 1MB, 2)
Write-Host ("  [2/4] 页面文件可用 {0} GB" -f $free)
if ($free -lt 2.0) {
    Write-Host '[拒绝] 页面文件可用 < 2 GB，mvn 打包会 OOM。' -ForegroundColor Red
    Write-Host '       先关掉一些程序（浏览器 / IDEA / 3ds Max）再重跑。' -ForegroundColor Yellow
    exit 1
}

# --- 打包 ---
Write-Host '  [3/4] mvn -o -DskipTests package ...'
Push-Location $backend
try {
    & mvn -o -DskipTests package
    if ($LASTEXITCODE -ne 0) { throw "mvn 退出码 $LASTEXITCODE" }
} finally {
    Pop-Location
}

# --- 核对产物：解包读内嵌 application-dev.yml ---
# 这一步才是本脚本的意义所在：「是否还需要 start-local.ps1 的 -- 覆盖兜底」只能由内嵌值判定。
$jar = Join-Path $backend ("target\" + $JARNAME)
if (-not (Test-Path $jar)) { throw "未找到产物：$jar" }
$mb = [math]::Round((Get-Item $jar).Length / 1MB, 1)

Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead($jar)
try {
    $entry = $zip.Entries | Where-Object { $_.FullName -eq 'BOOT-INF/classes/application-dev.yml' }
    if (-not $entry) { throw 'jar 内未找到 BOOT-INF/classes/application-dev.yml' }
    $sr = New-Object System.IO.StreamReader($entry.Open())
    $yml = $sr.ReadToEnd(); $sr.Close()
    $cls = ($zip.Entries | Where-Object { $_.FullName -like '*.class' }).Count
} finally { $zip.Dispose() }

$db  = ([regex]::Match($yml, 'jdbc:postgresql://[^\s"'']+')).Value
$pw  = ([regex]::Match($yml, 'password:\s*"?([^"\s]+)')).Groups[1].Value
$zmq = ([regex]::Match($yml, 'connect-address:\s*(tcp://[^\s]+)')).Groups[1].Value

$wantDb  = 'jdbc:postgresql://localhost:5432/waternet_monitor'
$wantPw  = '123456'
$wantZmq = 'tcp://127.0.0.1:15555'

Write-Host ''
Write-Host '--- 内嵌配置核对 ---' -ForegroundColor Cyan
$ok = $true
foreach ($pair in @(@('库名', $db, $wantDb), @('口令', $pw, $wantPw), @('ZMQ', $zmq, $wantZmq))) {
    if ($pair[1] -eq $pair[2]) {
        Write-Host ("  [OK] {0,-6} {1}" -f $pair[0], $pair[1]) -ForegroundColor Green
    } else {
        Write-Host ("  [!!] {0,-6} {1}   期望 {2}" -f $pair[0], $pair[1], $pair[2]) -ForegroundColor Red
        $ok = $false
    }
}

Write-Host ''
Write-Host ("  [4/4] 产物 {0}  ({1} MB, {2} 个 class)" -f $JARNAME, $mb, $cls)
if ($ok) {
    Write-Host '完成：内嵌配置已同步，start-local.ps1 里的 -- 覆盖成为冗余双保险。' -ForegroundColor Green
} else {
    Write-Host '注意：内嵌值与目标不一致 —— 请检查 src/main/resources/application-dev.yml 后重打包。' -ForegroundColor Red
    exit 1
}
