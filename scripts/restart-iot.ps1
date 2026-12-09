# 仅重启 IoT 模拟器（其他服务不动），使新的背景损耗参数生效
$ErrorActionPreference = 'Continue'
$root = 'E:\waibao4\waternet-monitor-system-share-20260915'

# 1. 杀掉占用 1883/5020 的进程（IoT 模拟器独占这两个端口）
foreach ($port in @(1883, 5020)) {
    $ids = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($procId in $ids) {
        if ($procId -and $procId -ne 0) {
            $null = & taskkill.exe /PID $procId /T /F 2>$null
            Write-Host "已停止 PID $procId (端口 $port)"
        }
    }
}
Start-Sleep -Seconds 2

# 2. 重新拉起 IoT 模拟器
$iotDir = Join-Path $root 'IOT-Simulate'
$iotPython = Join-Path $iotDir '.venv\Scripts\python.exe'
$iotLog = Join-Path $root 'local-runtime\service-logs\iot.log'
$inner = @(
    'chcp 65001 | Out-Null'
    '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8'
    "`$host.UI.RawUI.WindowTitle = 'WaterNet [1/5] IoT Simulator'"
    "Set-Location -LiteralPath '$iotDir'"
    "Write-Host '>>> WaterNet [1/5] IoT Simulator' -ForegroundColor Cyan"
    "& '$iotPython' -u iot_sim.py *>> '$iotLog'"
) -join [Environment]::NewLine
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($inner))
Start-Process -FilePath 'powershell.exe' -ArgumentList @(
    '-NoExit',
    '-ExecutionPolicy', 'Bypass',
    '-EncodedCommand', $encoded
) -WindowStyle Hidden | Out-Null

# 3. 等待端口就绪
$ok = $false
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Seconds 1
    $mqtt = Get-NetTCPConnection -LocalPort 1883 -State Listen -ErrorAction SilentlyContinue
    $modbus = Get-NetTCPConnection -LocalPort 5020 -State Listen -ErrorAction SilentlyContinue
    if ($mqtt -and $modbus) { $ok = $true; break }
}
if ($ok) { Write-Host '[OK] IoT 模拟器已重启 :1883/:5020' -ForegroundColor Green }
else { Write-Host '[失败] 端口未就绪，请查看 iot.log' -ForegroundColor Red }
