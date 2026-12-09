# switch-to-jdk21.ps1
# Make Oracle JDK 21 the default java for the CURRENT USER.
# No admin needed: User-level PATH is prepended to Machine-level PATH,
# so it wins even if a stale jdk-25 entry remains in the Machine PATH.
#
# 本机 JDK 21 装在 E:\jdk（不是作者机器的 C:\Program Files\Java\jdk-21.0.12.1），
# 所以改成按候选列表自动探测，避免换机后写死路径失效。

$candidates = @(
    'E:\jdk',
    'C:\Program Files\Java\jdk-21.0.12.1',
    'C:\Program Files\Java\jdk-21',
    'C:\Program Files\Eclipse Adoptium\jdk-21*',
    'C:\Program Files\Microsoft\jdk-21*'
)

$jdk21 = $null
foreach ($c in $candidates) {
    $hit = Get-Item -Path $c -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($hit -and (Test-Path (Join-Path $hit.FullName 'bin\java.exe'))) {
        $jdk21 = $hit.FullName
        break
    }
}

if (-not $jdk21) {
    Write-Host 'ERROR: 未找到 JDK 21。请编辑本脚本的 $candidates 列表填入实际路径。' -ForegroundColor Red
    $candidates | ForEach-Object { Write-Host "  已尝试: $_" -ForegroundColor DarkGray }
    exit 1
}

Write-Host "[0/2] 使用 JDK: $jdk21" -ForegroundColor Cyan

# 1) JAVA_HOME (User scope)
[Environment]::SetEnvironmentVariable("JAVA_HOME", $jdk21, "User")
Write-Host "[1/2] JAVA_HOME(User) => $jdk21"

# 2) PATH (User scope): drop jdk-25 entries, put JDK21 bin first
$bin = Join-Path $jdk21 "bin"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
$parts = @()
if ($userPath) {
    $parts = $userPath -split ';' |
             Where-Object {
                 $t = $_.Trim()
                 $t -ne "" -and
                 $t -notmatch 'jdk-25' -and
                 $t -notmatch 'jdk-21\.0\.12' -and
                 $t.TrimEnd('\') -ne $bin.TrimEnd('\')
             }
}
$parts = @($bin) + $parts
[Environment]::SetEnvironmentVariable("Path", ($parts -join ';'), "User")
Write-Host "[2/2] PATH(User)  => $bin moved to front, stale jdk entries removed"

Write-Host ""
Write-Host "Done. Open a NEW terminal and run: java -version" -ForegroundColor Green
Write-Host "Current JAVA_HOME(User) = $([Environment]::GetEnvironmentVariable('JAVA_HOME','User'))"
