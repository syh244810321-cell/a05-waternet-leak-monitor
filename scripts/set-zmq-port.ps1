<#
  set-zmq-port.ps1 - one-shot switch of the C++ engine ZMQ port across the whole stack.

  WHY THIS EXISTS
    Port 5555 is used by the C++ engine (ZMQ PUB, bound to 127.0.0.1:5555) but it is ALSO
    in the Android emulator range (LDPlayer instance 0 = 5555, instance 1 = 5557, ...).
    Windows lets both bind (engine = 127.0.0.1, emulator adb = 0.0.0.0), but adb's
    `emulator-5554` internally dials 127.0.0.1:5555 -> the more specific binding wins ->
    adb talks to the engine, handshake fails, device shows `offline`,
    and HBuilderX reports "no device detected".
    Moving the engine to an out-of-range port (e.g. 15555) fixes this permanently.

  USAGE
    .\scripts\set-zmq-port.ps1                  # show the port currently configured in each file
    .\scripts\set-zmq-port.ps1 -Port 15555      # switch the whole stack to 15555
    .\scripts\set-zmq-port.ps1 -Port 5555       # switch back to 5555
    .\scripts\set-zmq-port.ps1 -Port 15555 -DryRun   # show what would change, write nothing

  WHAT IT TOUCHES (9 files)
    config values (3)  : cpp-engine/build/config/engine.env        ZMQ_BIND
                         java-backend/src/main/resources/application-dev.yml   connect-address
                         ai-python/config/ai.env                   ZMQ_SUB_CONNECT
    built copy (1)     : java-backend/target/classes/application-dev.yml        (same key, if present)
    start/stop scripts : start-engine.ps1, stop-engine.ps1, start-local.ps1,
                         stop-background.ps1, stop-all.ps1, start-ai.ps1,
                         scripts/stack-common.ps1
    NOT touched        : port 5556 (Python AI_ALARM PUB), 8081, 5432, the .exe,
                         Java/Python source files (their literals are fallback defaults only)

  AFTER RUNNING
    Config is read only at startup, so restart all three:
      .\stop-all.ps1   then   .\start-all.bat
    Then `adb devices` should show `emulator-5554  device` with no `adb connect` needed.

  SAFETY
    Backups: local-runtime\zmq-port-backup\<yyyyMMdd-HHmmss>\ (relative paths mirrored).
    Encoding and BOM of every file are preserved.
#>
[CmdletBinding()]
param(
    [int]$Port = 0,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot

# ---------------------------------------------------------------- file rules
# Anchor  : regex that captures the "prefix" of the value, port digits follow.
# Literal : plain port token, matched with digit boundaries so 5555 never
#           eats part of a longer number like 15555.
$rules = @(
    [pscustomobject]@{ Path = 'cpp-engine/build/config/engine.env'
                       Kind = 'Anchor'
                       Pattern = '(?m)^(ZMQ_BIND\s*=\s*tcp://127\.0\.0\.1:)\d+' }
    [pscustomobject]@{ Path = 'java-backend/src/main/resources/application-dev.yml'
                       Kind = 'Anchor'
                       Pattern = '(?m)^(\s*connect-address:\s*tcp://127\.0\.0\.1:)\d+' }
    [pscustomobject]@{ Path = 'java-backend/target/classes/application-dev.yml'
                       Kind = 'Anchor'
                       Optional = $true
                       Pattern = '(?m)^(\s*connect-address:\s*tcp://127\.0\.0\.1:)\d+' }
    [pscustomobject]@{ Path = 'ai-python/config/ai.env'
                       Kind = 'Anchor'
                       Pattern = '(?m)^(ZMQ_SUB_CONNECT\s*=\s*tcp://127\.0\.0\.1:)\d+' }
    [pscustomobject]@{ Path = 'start-engine.ps1';      Kind = 'Literal' }
    [pscustomobject]@{ Path = 'stop-engine.ps1';       Kind = 'Literal' }
    [pscustomobject]@{ Path = 'start-local.ps1';       Kind = 'Literal' }
    [pscustomobject]@{ Path = 'stop-background.ps1';   Kind = 'Literal' }
    [pscustomobject]@{ Path = 'stop-all.ps1';          Kind = 'Literal' }
    [pscustomobject]@{ Path = 'start-ai.ps1';          Kind = 'Literal' }
    [pscustomobject]@{ Path = 'scripts/stack-common.ps1'; Kind = 'Literal' }
)

# ---------------------------------------------------------------- helpers
function Read-TextFile([string]$path) {
    $bytes = [System.IO.File]::ReadAllBytes($path)
    $hasBom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $offset = if ($hasBom) { 3 } else { 0 }
    $enc = New-Object System.Text.UTF8Encoding($false)
    $text = $enc.GetString($bytes, $offset, $bytes.Length - $offset)
    return [pscustomobject]@{ Text = $text; Bom = $hasBom }
}

function Write-TextFile([string]$path, [string]$text, [bool]$bom) {
    $enc = New-Object System.Text.UTF8Encoding($false)
    $bytes = $enc.GetBytes($text)
    if ($bom) {
        $bomBytes = (New-Object System.Text.UTF8Encoding($true)).GetPreamble()
        $bytes = $bomBytes + $bytes
    }
    [System.IO.File]::WriteAllBytes($path, $bytes)
}

function Get-ConfiguredPort([string]$full) {
    $f = Read-TextFile $full
    $m = [regex]::Match($f.Text, '(?m)^(?:ZMQ_BIND|ZMQ_SUB_CONNECT)\s*=\s*tcp://127\.0\.0\.1:(\d+)')
    if ($m.Success) { return [int]$m.Groups[1].Value }
    $m = [regex]::Match($f.Text, '(?m)^\s*connect-address:\s*tcp://127\.0\.0\.1:(\d+)')
    if ($m.Success) { return [int]$m.Groups[1].Value }
    return $null
}

function Test-PortListening([int]$p) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    return [bool]$c
}

# ---------------------------------------------------------------- mode: report
if ($Port -eq 0) {
    Write-Host ''
    Write-Host 'Current ZMQ engine port per file' -ForegroundColor Cyan
    Write-Host ('-' * 62)

    # Pass 1: read the port out of the config files (source of truth).
    $anchorPorts = @()
    foreach ($r in $rules) {
        if ($r.Kind -ne 'Anchor') { continue }
        $full = Join-Path $root $r.Path
        if (-not (Test-Path -LiteralPath $full)) { continue }
        $p = Get-ConfiguredPort $full
        if ($p) { $anchorPorts += $p }
    }
    $primaryPort = if ($anchorPorts.Count) {
        ($anchorPorts | Group-Object | Sort-Object Count -Descending)[0].Name
    } else { $null }

    # Pass 2: print every file.
    $found = @{}
    foreach ($r in $rules) {
        $full = Join-Path $root $r.Path
        if (-not (Test-Path -LiteralPath $full)) {
            Write-Host ("  {0,-52} (missing)" -f $r.Path) -ForegroundColor DarkGray
            continue
        }
        if ($r.Kind -eq 'Anchor') {
            $p = Get-ConfiguredPort $full
            $label = if ($null -eq $p) { '-' } else { [string]$p }
            if ($p) { $found[$p] = $true }
        } else {
            $file = Read-TextFile $full
            $n = if ($primaryPort) { ([regex]('(?<!\d)' + $primaryPort + '(?!\d)')).Matches($file.Text).Count } else { 0 }
            $label = ("{0} x{1}" -f $primaryPort, $n)
        }
        Write-Host ("  {0,-52} {1}" -f $r.Path, $label)
    }

    Write-Host ('-' * 62)
    if ($found.Count -gt 1) {
        Write-Host '  WARNING: config files disagree on the port (see values above).' -ForegroundColor Yellow
    } elseif ($found.Count -eq 1) {
        Write-Host ("  Config files all agree: {0}" -f @($found.Keys)[0]) -ForegroundColor Green
    }
    Write-Host ''
    Write-Host '  Switch with:  .\scripts\set-zmq-port.ps1 -Port 15555' -ForegroundColor DarkGray
    Write-Host '  Switch back:  .\scripts\set-zmq-port.ps1 -Port 5555' -ForegroundColor DarkGray
    Write-Host ''
    return
}

# ---------------------------------------------------------------- validate
if ($Port -lt 1024 -or $Port -gt 65535) { throw "Port must be between 1024 and 65535 (got $Port)." }
if ($Port -ge 5554 -and $Port -le 5584) {
    Write-Host ''
    Write-Host ("  WARNING: {0} is inside the Android emulator range 5554-5584." -f $Port) -ForegroundColor Yellow
    Write-Host '           LDPlayer instance N uses 5555 + 2N, so this port will collide again' -ForegroundColor Yellow
    Write-Host '           as soon as you start another emulator instance. Use 15555 instead.' -ForegroundColor Yellow
    Write-Host ''
}

$primary = Join-Path $root 'cpp-engine/build/config/engine.env'
if (-not (Test-Path -LiteralPath $primary)) { throw "Not found: $primary (run this from the project root layout)" }
$currentPort = Get-ConfiguredPort $primary
if ($null -eq $currentPort) { throw "Could not read current ZMQ_BIND from $primary" }

# Cross-check every config file. If they disagree (e.g. a previous half-done edit),
# say so and let engine.env drive the literal rewrites in the scripts.
$anchorPorts = @()
foreach ($r in $rules) {
    if ($r.Kind -ne 'Anchor') { continue }
    $full = Join-Path $root $r.Path
    if (-not (Test-Path -LiteralPath $full)) { continue }
    $p = Get-ConfiguredPort $full
    if ($p) { $anchorPorts += $p }
}
$offenders = @($anchorPorts | Where-Object { $_ -ne $Port })
$staleLiterals = 0
foreach ($r in $rules) {
    if ($r.Kind -ne 'Literal') { continue }
    $full = Join-Path $root $r.Path
    if (-not (Test-Path -LiteralPath $full)) { continue }
    $staleLiterals += ([regex]('(?<!\d)' + $currentPort + '(?!\d)')).Matches((Read-TextFile $full).Text).Count
}

if ($offenders.Count -eq 0 -and $staleLiterals -eq 0) {
    Write-Host ("Already on port {0} everywhere - nothing to do." -f $Port) -ForegroundColor Green
    return
}
$distinct = @($anchorPorts | Sort-Object -Unique)
if ($distinct.Count -gt 1) {
    Write-Host ''
    Write-Host ("  WARNING: config files disagree on the port ({0}). engine.env = {1} drives the rewrite." -f ($distinct -join '/'), $currentPort) -ForegroundColor Yellow
}

if (Test-PortListening $Port) {
    Write-Host ("  NOTE: {0} is currently LISTENING (someone already uses it)." -f $Port) -ForegroundColor Yellow
}

Write-Host ''
Write-Host ("Switching ZMQ engine port {0} -> {1}{2}" -f $currentPort, $Port, $(if ($DryRun) { '  [DRY RUN]' } else { '' })) -ForegroundColor Cyan
Write-Host ('-' * 62)

# ---------------------------------------------------------------- backup
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupDir = Join-Path $root ("local-runtime\zmq-port-backup\" + $stamp)
if (-not $DryRun) { New-Item -ItemType Directory -Path $backupDir -Force | Out-Null }

# ---------------------------------------------------------------- rewrite
$changed = 0
$saved = 0
foreach ($r in $rules) {
    $full = Join-Path $root $r.Path
    if (-not (Test-Path -LiteralPath $full)) {
        if (-not $r.Optional) { Write-Host ("  [skip] {0} (not found)" -f $r.Path) -ForegroundColor DarkYellow }
        continue
    }

    $file = Read-TextFile $full
    $text = $file.Text

    if ($r.Kind -eq 'Anchor') {
        $rx = [regex]$r.Pattern
        $n = $rx.Matches($text).Count
        # NOTE: use the 2-arg overload. Regex.Replace(input, replacement, 0) means
        # "replace at most ZERO times" (= no-op), it does NOT mean "replace all".
        $new = $rx.Replace($text, ('${1}' + $Port))
    } else {
        $rx = [regex]('(?<!\d)' + $currentPort + '(?!\d)')
        $n = $rx.Matches($text).Count
        $new = $rx.Replace($text, [string]$Port)
    }

    if ($n -eq 0) {
        Write-Host ("  [--] {0} (no match)" -f $r.Path) -ForegroundColor DarkGray
        continue
    }

    Write-Host ("  [{0}] {1}  ({2} occurrence{3})" -f $(if ($DryRun) { 'dry' } else { 'ok ' }), $r.Path, $n, $(if ($n -eq 1) { '' } else { 's' })) `
        -ForegroundColor $(if ($DryRun) { 'Gray' } else { 'Green' })

    if (-not $DryRun) {
        $dest = Join-Path $backupDir $r.Path
        New-Item -ItemType Directory -Path (Split-Path -Parent $dest) -Force | Out-Null
        Copy-Item -LiteralPath $full -Destination $dest -Force
        $saved++
        Write-TextFile $full $new $file.Bom
    }
    $changed++
}

Write-Host ('-' * 62)
if ($DryRun) {
    Write-Host ("DRY RUN: {0} file(s) would change. Nothing was written." -f $changed) -ForegroundColor Cyan
} else {
    Write-Host ("Done: {0} file(s) updated, {1} backed up to {2}" -f $changed, $saved, $backupDir) -ForegroundColor Green
}
Write-Host ''
Write-Host 'NEXT STEPS (config is read only at startup):' -ForegroundColor Cyan
Write-Host '  1) stop everything   :  .\stop-all.ps1'
Write-Host '  2) start everything  :  .\start-all.bat'
Write-Host ("  3) verify engine     :  netstat -ano | findstr :{0}" -f $Port)
Write-Host '  4) verify adb        :  adb devices      (expect: emulator-5554  device)'
Write-Host ''
if (-not $DryRun) {
    Write-Host ("Roll back with:  .\scripts\set-zmq-port.ps1 -Port {0}" -f $currentPort) -ForegroundColor DarkGray
    Write-Host ("Or restore files from:  {0}" -f $backupDir) -ForegroundColor DarkGray
    Write-Host ''
}
