# 智慧水务联调栈 — 公共定义（启停脚本共用）
$ErrorActionPreference = 'Stop'

function Get-StackRoot {
    if ($PSScriptRoot) {
        return (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    }
    return (Get-Location).Path
}

$script:StackStateFile = Join-Path (Get-StackRoot) '.waternet-stack.json'

$script:IotStartCommand = "if (Get-Command uv.cmd -ErrorAction SilentlyContinue) { uv.cmd run python iot_sim.py } elseif (Get-Command uv -ErrorAction SilentlyContinue) { uv run python iot_sim.py } elseif (Test-Path '.venv\Scripts\python.exe') { .\.venv\Scripts\python.exe iot_sim.py } else { python iot_sim.py }"
$script:AiStartCommand = "if (Test-Path '..\runtime-venv\Scripts\python.exe') { & '..\runtime-venv\Scripts\python.exe' -u main.py } elseif (Get-Command uv.cmd -ErrorAction SilentlyContinue) { uv.cmd run python main.py } elseif (Get-Command uv -ErrorAction SilentlyContinue) { uv run python main.py } elseif (Test-Path '.venv\Scripts\python.exe') { .\.venv\Scripts\python.exe main.py } else { python main.py }"

function Get-StackServices {
    $root = Get-StackRoot
    $cppExe = Join-Path $root 'cpp-engine\build\waternet_engine.exe'
    $cppReady = Test-Path $cppExe

    $list = New-Object System.Collections.Generic.List[object]

    $list.Add([ordered]@{
        Name         = 'iot'
        Title        = 'WaterNet [1/5] IoT Simulator'
        Dir          = (Join-Path $root 'IOT-Simulate')
        Command      = $script:IotStartCommand
        WaitAfterSec = 3
        SkipIf       = $false
    })

    $list.Add([ordered]@{
        Name         = 'java'
        Title        = 'WaterNet [2/5] Java Backend :8081'
        Dir          = (Join-Path $root 'java-backend')
        Command      = 'mvn.cmd spring-boot:run -DskipTests'
        WaitAfterSec = 18
        SkipIf       = $false
    })

    $list.Add([ordered]@{
        Name         = 'ai'
        Title        = 'WaterNet [3/5] Python AI ZMQ:5556'
        Dir          = (Join-Path $root 'ai-python')
        Command      = $script:AiStartCommand
        WaitAfterSec = 3
        SkipIf       = $false
    })

    $cppCmd = if ($cppReady) {
        '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; .\waternet_engine.exe'
    } else {
        "Write-Host 'waternet_engine.exe not found. Build cpp-engine first.' -ForegroundColor Red; pause"
    }
    $list.Add([ordered]@{
        Name         = 'cpp'
        Title        = 'WaterNet [4/5] C++ Engine ZMQ:15555'
        Dir          = (Join-Path $root 'cpp-engine\build')
        Command      = $cppCmd
        WaitAfterSec = 3
        SkipIf       = -not $cppReady
    })

    $list.Add([ordered]@{
        Name         = 'vue'
        Title        = 'WaterNet [5/5] Vue Frontend :5173'
        Dir          = (Join-Path $root 'vue-frontend')
        Command      = 'npm.cmd run dev'
        WaitAfterSec = 0
        SkipIf       = $false
    })

    return $list.ToArray()
}

function Confirm-DatabasePortOpen {
    return Test-ListeningPort -Port 5432
}

function Get-ListeningProcessIds {
    param([int]$Port)

    $ids = @()
    try {
        $ids = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty OwningProcess -Unique |
            Where-Object { $_ -and $_ -ne 0 })
    } catch {
        $ids = @()
    }

    # 部分受限 PowerShell 会返回空结果，但 netstat 仍能读到真实监听者。
    if ($ids.Count -eq 0) {
        $pattern = ":$Port\s+.*LISTENING\s+\d+$"
        $ids = @(netstat -ano -p tcp 2>$null |
            Select-String $pattern |
            ForEach-Object {
                $parts = ($_.ToString().Trim() -split '\s+')
                $last = $parts[-1]
                if ($last -match '^\d+$') { [int]$last }
            } |
            Select-Object -Unique)
    }
    return $ids
}

function Test-ListeningPort {
    param([int]$Port)
    $ids = @(Get-ListeningProcessIds -Port $Port)
    return $ids.Count -gt 0
}

function Start-StackTerminal {
    param(
        [string]$Title,
        [string]$WorkDir,
        [string]$CommandBlock
    )

    if (-not (Test-Path $WorkDir)) {
        throw "Directory not found: $WorkDir"
    }

    $inner = @"
chcp 65001 | Out-Null
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
`$OutputEncoding = [System.Text.Encoding]::UTF8
`$host.UI.RawUI.WindowTitle = '$Title'
Set-Location -LiteralPath '$WorkDir'
Write-Host '>>> $Title' -ForegroundColor Cyan
Write-Host "WorkDir: $WorkDir"
Write-Host ''
$CommandBlock
"@

    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($inner))
    $proc = Start-Process -FilePath 'powershell.exe' -PassThru -ArgumentList @(
        '-NoExit',
        '-ExecutionPolicy', 'Bypass',
        '-EncodedCommand', $encoded
    )

    return @{
        pid   = $proc.Id
        title = $Title
    }
}

function Save-StackState {
    param([array]$Entries)

    $state = @{
        startedAt = (Get-Date).ToString('o')
        services  = $Entries
    }
    $state | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $script:StackStateFile -Encoding UTF8
}

function Read-StackState {
    if (-not (Test-Path $script:StackStateFile)) {
        return $null
    }
    return Get-Content -LiteralPath $script:StackStateFile -Raw -Encoding UTF8 | ConvertFrom-Json
}

function Stop-ProcessTree {
    param([int]$ProcessId)

    if ($ProcessId -le 0) { return }
    $existing = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if (-not $existing) { return }

    try {
        $null = & taskkill.exe /PID $ProcessId /T /F 2>$null
    } catch {
        Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
    }
}

function Stop-PortListeners {
    param([int[]]$Ports)

    foreach ($port in $Ports) {
        foreach ($processId in @(Get-ListeningProcessIds -Port $port)) {
            if ($processId -and $processId -ne 0) {
                Stop-ProcessTree -ProcessId $processId
            }
        }
    }
}
