# ============================================================
# WaterNet 密码重置脚本
#
# 用途：忘记登录密码 / 账号被锁定时，直接把 sys_user 表里的密码
#       重写为指定值（BCrypt 加密），并解锁账号。
#
# 用法：
#   .\scripts\reset-password.ps1                          # 重置 admin 为 Admin@12345
#   .\scripts\reset-password.ps1 -UserName admin -NewPassword "MyPass@123"
#   .\scripts\reset-password.ps1 -List                    # 只列出所有账号，不改动
#   .\scripts\reset-password.ps1 -UnlockOnly              # 只解锁，不改密码
#
# 前提：PostgreSQL 正在运行（默认 localhost:5432，postgres/123456）
# ============================================================

[CmdletBinding()]
param(
    [string]$UserName = 'admin',
    [string]$NewPassword = 'Admin@12345',
    [switch]$List,
    [switch]$UnlockOnly,
    [string]$DbHost = 'localhost',
    [int]$DbPort = 5432,
    [string]$DbName = 'waternet_monitor',
    [string]$DbUser = 'postgres',
    [string]$DbPassword = '123'
)

$ErrorActionPreference = 'Stop'

# ---- 定位 psql ----
$psql = $null
$candidates = @(
    'psql',
    'D:\Program Files\PostgreSQL\16\bin\psql.exe',
    'C:\Program Files\PostgreSQL\16\bin\psql.exe',
    'C:\Program Files\PostgreSQL\15\bin\psql.exe'
)
foreach ($c in $candidates) {
    if ($c -eq 'psql') {
        $found = Get-Command psql -ErrorAction SilentlyContinue
        if ($found) { $psql = $found.Source; break }
    } elseif (Test-Path -LiteralPath $c) {
        $psql = $c; break
    }
}
if (-not $psql) {
    $searched = Get-ChildItem 'C:\Program Files\PostgreSQL', 'D:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName 'bin\psql.exe' } |
        Where-Object { Test-Path -LiteralPath $_ } |
        Select-Object -First 1
    $psql = $searched
}
if (-not $psql) {
    throw "未找到 psql.exe。请确认 PostgreSQL 已安装，或用 -DbHost 等参数指向可用实例。"
}

$env:PGPASSWORD = $DbPassword
# 注意：SQL 语句里**不要写中文**。psql 客户端编码与服务端不一致时，
# 含中文字面量的语句会报 “无效的 UTF8 编码字节顺序: 0xbd”。
# 所有中文说明都放在 PowerShell 侧输出。
$connArgs = @('-h', $DbHost, '-p', $DbPort, '-U', $DbUser, '-d', $DbName, '-t', '-A', '-q')

function Invoke-Sql([string]$sql) {
    & $psql @connArgs -c $sql
    if ($LASTEXITCODE -ne 0) { throw "SQL failed: $sql" }
}

Write-Host "已连接：$DbHost`:$DbPort/$DbName (user=$DbUser)" -ForegroundColor Cyan
Write-Host ''

# ---- 列出账号 ----
if ($List) {
    Write-Host '当前账号列表（user_id | 账号 | 角色 0普通/1超管 | 启用 | 错误次数 | 锁定至）：' -ForegroundColor Yellow
    Invoke-Sql "SELECT user_id || ' | ' || user_name || ' | role=' || user_role || ' | enabled=' || user_status || ' | err=' || login_error_count || ' | locked_until=' || COALESCE(lock_end_time::text, 'none') FROM sys_user ORDER BY user_id;"
    return
}

# ---- 解锁 ----
if ($UnlockOnly) {
    Invoke-Sql "UPDATE sys_user SET login_error_count = 0, lock_end_time = NULL WHERE user_name = '$UserName';"
    Write-Host "已解锁账号：$UserName" -ForegroundColor Green
    return
}

# ---- 生成 BCrypt 哈希 ----
# 用 .NET 侧不可行（Spring 的 BCryptPasswordEncoder 不在标准库里），
# 所以优先用 Python bcrypt；没有则回退到 Java（需要项目 jar）。
$hash = $null

$pyCandidates = @(
    'C:\Users\20443\.workbuddy\binaries\python\envs\default\Scripts\python.exe',
    'C:\Users\20443\.workbuddy\binaries\python\versions\3.13.12\python.exe',
    'C:\Users\pc\.workbuddy-ai\binaries\python\envs\default\Scripts\python.exe',
    'C:\Users\pc\.workbuddy-ai\binaries\python\versions\3.13.12\python.exe',
    'python',
    'python3'
)
foreach ($py in $pyCandidates) {
    $exe = $py
    if ($py -notmatch '[\\/]') {
        $g = Get-Command $py -ErrorAction SilentlyContinue
        if (-not $g) { continue }
        $exe = $g.Source
    } elseif (-not (Test-Path -LiteralPath $py)) { continue }

    $script = "import bcrypt,sys;sys.stdout.write(bcrypt.hashpw(sys.argv[1].encode(),bcrypt.gensalt(rounds=10,prefix=b'2a')).decode())"
    try {
        $out = & $exe -c $script $NewPassword 2>$null
        if ($out -and $out -match '^\$2[aby]\$\d{2}\$.{53}$') {
            $hash = $out.Trim(); break
        }
    } catch { }
}

if (-not $hash) {
    throw @"
无法生成 BCrypt 哈希。
请任选其一后重试：
  1) 安装 bcrypt： C:\Users\pc\.workbuddy-ai\binaries\python\envs\default\Scripts\pip.exe install bcrypt
  2) 用 Java 生成：见 scripts\reset-password.ps1 注释中的 java 命令
"@
}

# ---- 执行更新 ----
$sql = @"
UPDATE sys_user
   SET user_pwd          = '$hash',
       login_error_count = 0,
       lock_end_time     = NULL,
       must_change_pwd   = FALSE
 WHERE user_name = '$UserName';
"@

$before = (Invoke-Sql "SELECT COUNT(*) FROM sys_user WHERE user_name = '$UserName';")
if ("$before".Trim() -eq '0') {
    Write-Host '现有账号：' -ForegroundColor Yellow
    Invoke-Sql "SELECT user_id || ' | ' || user_name FROM sys_user ORDER BY user_id;"
    throw "Account '$UserName' does not exist (list above)."
}

Invoke-Sql $sql

$after = (Invoke-Sql "SELECT user_name || ' | unlocked | hash_prefix=' || left(user_pwd,12) FROM sys_user WHERE user_name = '$UserName';")
Write-Host ''
Write-Host '密码已重置' -ForegroundColor Green
Write-Host "  账号：$UserName"
Write-Host "  新密码：$NewPassword"
Write-Host "  状态：$("$after".Trim())"
Write-Host ''
Write-Host '提示：若后端正在运行，无需重启，直接登录即可。' -ForegroundColor DarkGray
