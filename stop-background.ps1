# WaterNet 后台服务停止脚本
# 只停止本项目使用的本地服务端口，不停止 PostgreSQL。

$ErrorActionPreference = 'SilentlyContinue'
. (Join-Path $PSScriptRoot 'scripts\stack-common.ps1')
$ports = @(5173, 15555, 5556, 8081, 5020, 1883)

foreach ($port in $ports) {
    foreach ($processId in @(Get-ListeningProcessIds -Port $port)) {
        if ($processId -and $processId -ne 0) {
            $null = & taskkill.exe /PID $processId /T /F 2>$null
        }
    }
}

Write-Host 'WaterNet background services stopped.' -ForegroundColor Green
Write-Host 'PostgreSQL was left running.' -ForegroundColor DarkGray
