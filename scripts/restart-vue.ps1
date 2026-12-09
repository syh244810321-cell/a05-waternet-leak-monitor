# 仅重启 Vue 前端（其他服务不动），让新的 .env.development 生效
$ErrorActionPreference = 'Continue'
$root = 'E:\waibao4\waternet-monitor-system-share-20260915'

# 1. 杀掉当前 5173 监听进程
$ids = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
foreach ($procId in $ids) {
    if ($procId -and $procId -ne 0) {
        $null = & taskkill.exe /PID $procId /T /F 2>$null
    }
}
Start-Sleep -Seconds 2

# 2. 重新拉起前端（与 start-local.ps1 相同方式：隐藏窗口 + 日志重定向）
$vueDir = Join-Path $root 'vue-frontend'
$vueLog = Join-Path $root 'local-runtime\service-logs\vue.log'
$inner = @(
    'chcp 65001 | Out-Null'
    '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8'
    "[Console]::InputEncoding = [System.Text.Encoding]::UTF8"
    "`$host.UI.RawUI.WindowTitle = 'WaterNet [5/5] Vue Frontend :5173'"
    "Set-Location -LiteralPath '$vueDir'"
    "Write-Host '>>> WaterNet [5/5] Vue Frontend :5173' -ForegroundColor Cyan"
    "& node node_modules/vite/bin/vite.js --host 0.0.0.0 --port 5173 --strictPort *>> '$vueLog'"
) -join [Environment]::NewLine
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($inner))
Start-Process -FilePath 'powershell.exe' -ArgumentList @(
    '-NoExit',
    '-ExecutionPolicy', 'Bypass',
    '-EncodedCommand', $encoded
) -WindowStyle Hidden | Out-Null

# 3. 等待并确认端口监听
$ok = $false
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Seconds 1
    if (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue) {
        $ok = $true; break
    }
}
if ($ok) { Write-Host '[OK] Vue 前端已重启 :5173' -ForegroundColor Green }
else { Write-Host '[失败] 5173 未监听，请查看 vue.log' -ForegroundColor Red }
