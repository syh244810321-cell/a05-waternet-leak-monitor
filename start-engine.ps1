# 智慧水务 — 单独启动 C++ 实时计算引擎（ZMQ PUB :15555）
#
# 用途：只拉起 cpp-engine（联调栈里的 [4/5]），不动 IoT/Java/AI/Vue。
# 前置：PostgreSQL :5432 已启动（引擎启动即连库跑第一轮计算）。
#
# 用法：
#   右键「使用 PowerShell 运行」，或在项目根目录执行：
#     .\start-engine.ps1              # 新开一个独立终端窗口跑
#     .\start-engine.ps1 -Foreground  # 就在当前窗口跑（Ctrl+C 退出，便于看日志）
#     .\start-engine.ps1 -Check       # 只做前置检查，不启动

[CmdletBinding()]
param(
    [switch]$Foreground,
    [switch]$Check
)

Set-Location $PSScriptRoot
. (Join-Path $PSScriptRoot 'scripts\stack-common.ps1')

$root   = Get-StackRoot
$build  = Join-Path $root 'cpp-engine\build'
$exe    = Join-Path $build 'waternet_engine.exe'
$envCfg = Join-Path $build 'config\engine.env'

Write-Host ''
Write-Host '========================================' -ForegroundColor Green
Write-Host '  WaterNet C++ 实时计算引擎' -ForegroundColor Green
Write-Host '========================================' -ForegroundColor Green
Write-Host ''

# ---- 1) 二进制是否存在 ----
if (-not (Test-Path $exe)) {
    Write-Host "[错误] 未找到可执行文件：$exe" -ForegroundColor Red
    Write-Host '       请先编译 cpp-engine，命令见 cpp-engine\README.md：' -ForegroundColor Yellow
    Write-Host '       前置工具链（cmake + ninja + MinGW g++ + vcpkg）不随项目附带，需自行安装。' -ForegroundColor DarkYellow
    Write-Host '       cd cpp-engine' -ForegroundColor DarkGray
    Write-Host '       cmake -B build -G "Ninja" -DCMAKE_BUILD_TYPE=Release `' -ForegroundColor DarkGray
    Write-Host '         -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++ `' -ForegroundColor DarkGray
    Write-Host '         -DCMAKE_TOOLCHAIN_FILE=<你的 vcpkg 根目录>\scripts\buildsystems\vcpkg.cmake `' -ForegroundColor DarkGray
    Write-Host '         -DVCPKG_TARGET_TRIPLET=x64-mingw-dynamic' -ForegroundColor DarkGray
    Write-Host '       cmake --build build -j8' -ForegroundColor DarkGray
    exit 1
}

# ---- 2) 运行时依赖（POST_BUILD 拷进来的三个 DLL + MinGW 静态运行时）----
$missing = @()
foreach ($dll in @('libzmq.dll', 'libpq.dll', 'libpqxx.dll')) {
    if (-not (Test-Path (Join-Path $build $dll))) { $missing += $dll }
}
if ($missing.Count -gt 0) {
    Write-Host "[错误] build 目录缺少运行时 DLL：$($missing -join ', ')" -ForegroundColor Red
    Write-Host '       重新执行 cmake --build build -j8 即可（CMakeLists 有 POST_BUILD 自动拷贝）。' -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path $envCfg)) {
    # ⚠ 这里必须写明兜底端口是 5555：exe 里硬编码的默认值就是 5555，
    #   而 5555 与 Android 模拟器的 adb 口冲突（会让 HBuilderX 报"没有检测到设备"）。
    #   只说"将使用内置默认值"的话，用户不会意识到冲突要回来了。
    Write-Host "[警告] 缺少配置文件 $envCfg" -ForegroundColor Yellow
    Write-Host "       引擎将回退到**内置默认端口 5555** —— 该端口与 Android 模拟器 adb 冲突，" -ForegroundColor Yellow
    Write-Host "       HBuilderX 会报「没有检测到设备」。请恢复该文件（应为 ZMQ_BIND=tcp://127.0.0.1:15555）" -ForegroundColor Yellow
    Write-Host "       或从 local-runtime\zmq-port-backup\ 里取回。" -ForegroundColor DarkYellow
} else {
    # ---- 配置完整性校验（2026-09-21 加的，因为踩过坑）----
    # 演示脚本的还原逻辑曾把 engine.env 清空成只剩一行 AGG_INTERVAL_SEC，
    # 引擎读不到 ZMQ_BIND 就**静默**绑到内置的 5555 —— 表面"启动成功"，
    # 实际端口错了，之后排查要绕很大一圈。
    # 所以这里主动检查必需项，缺了就**直接报错退出**，不给静默降级的机会。
    $cfgText = [System.IO.File]::ReadAllText($envCfg)
    $requiredKeys = @('PG_CONN', 'ZMQ_BIND', 'AGG_INTERVAL_SEC', 'NOISE_QUERY_MIN', 'EPANET_INP')
    $lostKeys = @($requiredKeys | Where-Object { $cfgText -notmatch ("(?m)^" + [regex]::Escape($_) + "\s*=") })

    if ($lostKeys.Count -gt 0) {
        Write-Host ''
        Write-Host "[错误] engine.env 不完整，缺少：$($lostKeys -join ', ')" -ForegroundColor Red
        Write-Host "       文件：$envCfg" -ForegroundColor Red
        Write-Host '       继续启动的话，引擎会静默回退到内置端口 5555（与模拟器 adb 冲突）。' -ForegroundColor Yellow
        Write-Host '       修复：.\\scripts\\set-zmq-port.ps1 -Port 15555   （或从备份恢复整份文件）' -ForegroundColor Yellow
        Write-Host '       备份目录：local-runtime\zmq-port-backup\' -ForegroundColor DarkYellow
        Write-Host ''
        exit 1
    }

    $bind = [regex]::Match($cfgText, '(?m)^ZMQ_BIND\s*=\s*(\S+)').Groups[1].Value
    if ($bind -match ':5555$') {
        Write-Host "[警告] ZMQ_BIND 指向 5555（$bind）—— 与 Android 模拟器 adb 端口冲突。" -ForegroundColor Yellow
        Write-Host '       建议改为 15555：.\\scripts\\set-zmq-port.ps1 -Port 15555' -ForegroundColor Yellow
    } else {
        Write-Host "[OK] 配置完整，ZMQ_BIND=$bind" -ForegroundColor DarkGreen
    }
}

# ---- 3) 前置与端口占用检查 ----
if (-not (Confirm-DatabasePortOpen)) {
    Write-Host '[警告] 未检测到本机 5432 监听，PostgreSQL 可能没启动 —— 引擎会连不上库。' -ForegroundColor Yellow
} else {
    Write-Host '[OK] PostgreSQL :5432 已就绪' -ForegroundColor DarkGreen
}

foreach ($busyPid in @(Get-ListeningProcessIds -Port 15555 | Select-Object -First 1)) {
    if ($busyPid) {
        Write-Host "[警告] 15555 已被 PID $busyPid 占用（引擎可能已在运行）。" -ForegroundColor Yellow
    }
    Write-Host '       如要重启，先执行 .\stop-engine.ps1' -ForegroundColor DarkGray
}

# ---- 4) 仅检查模式 ----
if ($Check) {
    Write-Host ''
    Write-Host '[-Check] 仅检查，未启动。' -ForegroundColor Cyan
    Write-Host ''
    exit 0
}

# ---- 5) 启动 ----
$cmd = '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; .\waternet_engine.exe'

if ($Foreground) {
    Write-Host '[启动] 当前窗口运行（Ctrl+C 退出）' -ForegroundColor Cyan
    Write-Host "WorkDir: $build" -ForegroundColor DarkGray
    Write-Host ''
    Set-Location -LiteralPath $build
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    & $exe
} else {
    # 新开独立终端窗口。
    # ⚠ 注意：Start-Process 返回了 PID ≠ 子进程真的起来了。
    #   受限环境（沙箱 / 桌面堆耗尽 / 进程数上限）下 CreateProcess 会异步失败，
    #   表现为弹出 [出现错误 2147942632 (0x800700e8) (启动"..."时)]，
    #   0x800700e8 = ERROR_NOT_ENOUGH_MEMORY。所以必须回头验证引擎是否真的活着。
    $info = Start-StackTerminal -Title 'WaterNet [4/5] C++ Engine ZMQ:15555' `
                                -WorkDir $build -CommandBlock $cmd

    Start-Sleep -Seconds 3
    $alive = Get-Process -Name 'waternet_engine' -ErrorAction SilentlyContinue

    if ($alive) {
        Write-Host "[启动] 已在新终端窗口运行，PID=$($alive[0].Id)" -ForegroundColor Cyan
        Write-Host '       ZMQ PUB :15555 → Java 后端订阅 FLOW_AGG，每 300s 推送一轮' -ForegroundColor DarkGray
        Write-Host '       停止：.\stop-engine.ps1' -ForegroundColor DarkGray
    } else {
        Write-Host '[警告] 新终端窗口未能拉起引擎（窗口进程已退出）。' -ForegroundColor Yellow
        Write-Host '       若刚才弹出 0x800700e8，说明当前环境无法创建新控制台窗口' -ForegroundColor Yellow
        Write-Host '       （ERROR_NOT_ENOUGH_MEMORY / 受限会话），不是引擎本身的问题。' -ForegroundColor Yellow
        Write-Host '       → 改为在当前窗口直接运行（Ctrl+C 退出）：' -ForegroundColor Yellow
        Write-Host ''
        Set-Location -LiteralPath $build
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
        & $exe
    }
}

Write-Host ''
