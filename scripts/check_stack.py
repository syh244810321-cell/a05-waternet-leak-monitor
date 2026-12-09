#!/usr/bin/env python3
"""WaterNet 联调栈自检：端口 → 后端接口 → 数据库 → 前端产物，一条命令跑完。

## 为什么需要它

`start-all.ps1` 在受限会话（agent / 非交互）里是**假成功**：它靠 `Start-StackTerminal`
开新控制台窗口启动，CreateProcess 静默失败，脚本却照样打印"全部启动命令已下发"，
还会写入一份全是死 PID 的 `.waternet-stack.json`。**所以启动完不能信脚本输出，必须核对端口。**

这个脚本把核对流程固化下来，并且**尽量不做有副作用的探测**：
后端那一层故意用"不带 token 请求，期望 401"来判断存活 —— 401 就说明后端活着，
不需要真的登录（后端是**单设备登录**，一登录就会把用户浏览器里的会话挤掉）。

## 用法

    python scripts/check_stack.py                # 四层全检
    python scripts/check_stack.py --ports-only   # 只查端口（最快，演示前随手跑）
    python scripts/check_stack.py --login        # 额外真实登录一次（⚠ 会挤掉浏览器会话）
    python scripts/check_stack.py --psql "D:/Program Files/PostgreSQL/16/bin/psql.exe"

退出码：0 = 核心服务与数据都正常；1 = 有硬性问题需要处理。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 演示必需（缺一个就跑不起来） vs 完整栈（缺了算法/遥测不工作，但页面能开）
CORE_PORTS = {5432: "PostgreSQL", 8081: "Java 后端", 5173: "Vue 前端"}
FULL_PORTS = {
    1883: "IoT 模拟器 (MQTT)",
    5020: "IoT 模拟器 (Modbus)",
    # ⚠ C++ 引擎的 ZMQ PUB 已从 5555 挪到 15555（2026-09-21）：
    #   5555 落在 Android 模拟器端口段（雷电实例 0 = 5555），会和 adb 抢绑定，
    #   导致 HBuilderX 报"没有检测到设备"。改端口用 scripts/set-zmq-port.ps1。
    #   若又改回去了，这里和「演示前检查清单」的端口表都要跟着改。
    15555: "C++ 引擎 (ZMQ PUB)",
    5556: "Python AI (ZMQ PUB)",
}

DEFAULT_PSQL = r"D:\Program Files\PostgreSQL\16\bin\psql.exe"
DB_NAME = "waternet_monitor"
DB_PASSWORD = "123456"

OK = "  [OK]  "
BAD = "  [!!]  "
WARN = "  [~]   "


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _run(
    cmd: list[str], timeout: float = 10.0, env: dict | None = None
) -> tuple[int, str, str]:
    """跑外部命令并**安全解码**，返回 (退出码, stdout, stderr)。

    ⚠ 不要用 `subprocess.run(..., text=True)`：Windows 上 `netstat` / `psql` 的
    中文输出是 **GBK**，而 `text=True` 默认按 UTF-8 解 —— 解码失败会在读取线程里抛
    `UnicodeDecodeError`，**`stdout` 直接变成 `None`**，调用方再 `.splitlines()` 就崩。
    实测踩过：同一个脚本在纯 ASCII 输出下正常、遇到中文表头就炸。

    这里拿 bytes 自己解，`errors="replace"` 保证永不抛异常：
    ASCII 部分（端口号、PID、数字）完好，中文变成替换符，不影响解析。
    """
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env)
    except Exception as ex:
        return -1, "", str(ex)

    def dec(buf: bytes | None) -> str:
        return (buf or b"").decode("utf-8", errors="replace")

    return proc.returncode, dec(proc.stdout), dec(proc.stderr)


def pid_holding(port: int) -> str:
    """Windows 下查端口持有人 PID —— 排查"端口被占"时是第一步。

    查不到就返回空串：这只是辅助信息，不该让整个自检脚本崩掉。
    """
    _, out, _ = _run(["netstat", "-ano"])
    for line in out.splitlines():
        if "LISTENING" not in line:
            continue
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(f":{port}"):
            return parts[-1]
    return ""


def check_ports() -> bool:
    print("\n[1/4] 端口")
    missing_core: list[str] = []
    missing_full: list[str] = []

    for port, name in CORE_PORTS.items():
        up = port_open(port)
        print(f"{OK if up else BAD}{port:<5} {name}")
        if not up:
            missing_core.append(name)

    for port, name in FULL_PORTS.items():
        up = port_open(port)
        print(f"{OK if up else WARN}{port:<5} {name}")
        if not up:
            missing_full.append(name)

    if missing_core:
        print(f"\n  → 核心服务未就绪：{'、'.join(missing_core)}")
        if len(missing_core) == len(CORE_PORTS) - 1 and port_open(5432):
            print("     只有 5432 在听 = 栈根本没起，**不是数据问题**。")
        for port in CORE_PORTS:
            if not port_open(port):
                pid = pid_holding(port)
                if pid:
                    print(f"     :{port} 已被 PID {pid} 占用 → Stop-Process -Id {pid} -Force")
        return False

    if missing_full:
        print(f"\n  → 算法/遥测链路不完整：{'、'.join(missing_full)}")
        print("     页面能开、设备清单来自数据库，但不会有实时遥测和告警。")
    return True


def http_get(path: str, timeout: float = 4.0) -> tuple[int, str]:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(f"http://127.0.0.1:8081{path}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(400).decode("utf-8", "ignore")
    except urllib.error.HTTPError as ex:
        return ex.code, ex.read(400).decode("utf-8", "ignore")
    except Exception as ex:  # 连接被拒 / 超时
        return 0, str(ex)


def check_api(do_login: bool) -> bool:
    print("\n[2/4] 后端接口")
    status, body = http_get("/api/gis/overview")
    if status == 401:
        print(f"{OK}GET /api/gis/overview 未带 token → 401，后端存活（预期行为）")
    elif status == 0:
        print(f"{BAD}连不上 8081：{body[:80]}")
        print("     → 后端没起，或正在停/起。看 java-backend 控制台。")
        return False
    elif status == 502:
        print(f"{BAD}502 —— 后端正在停/起，或已被杀")
        return False
    elif status == 200:
        print(f"{WARN}未带 token 也返回 200 —— 鉴权可能没生效，建议核对 SecurityConfig")
    else:
        print(f"{WARN}返回 HTTP {status}：{body[:80]}")

    if not do_login:
        return True

    # 真实登录：会挤掉浏览器会话（后端单设备登录），所以只在显式要求时做
    import urllib.request

    payload = json.dumps({"username": "admin", "password": "Admin@12345"}).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:8081/api/auth/login",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as ex:
        print(f"{BAD}登录失败：{ex}")
        return False

    # ⚠ 结构是 data.token.accessToken（多嵌一层），拿 data.accessToken 会是空串
    token = ((data.get("data") or {}).get("token") or {}).get("accessToken")
    if not token:
        print(f"{BAD}登录返回里没找到 data.token.accessToken，实际结构：{str(data)[:120]}")
        return False
    print(f"{OK}登录成功，accessToken 长度 {len(token)}")
    print(f"{WARN}注意：后端是单设备登录，本次登录已把浏览器里的会话挤掉，需重新登录")
    return True


def check_db(psql: str) -> bool:
    print("\n[3/4] 数据库")
    if not Path(psql).exists():
        print(f"{WARN}找不到 psql：{psql}")
        print("     用 --psql 指定路径；或跳过本层（端口层已能判断栈是否起来）")
        return True

    sql = (
        "SELECT COUNT(*), COUNT(pipe_geom), "
        "ROUND(SUM(ST_Length(pipe_geom::geography))::numeric,1) FROM pipe_topology;"
    )
    rc, out, err = _run(
        [psql, "-U", "postgres", "-h", "localhost", "-d", DB_NAME, "-t", "-A", "-c", sql],
        timeout=20,
        env={**os.environ, "PGPASSWORD": DB_PASSWORD, "PGCLIENTENCODING": "UTF-8"},
    )
    if rc != 0:
        print(f"{BAD}psql 报错（rc={rc}）：{(err or '').strip()[:160]}")
        print("     （PGPASSWORD=CHANGE_ME_LOCALLY postgres，不是 waternet）")
        return False

    value = out.strip()
    print(f"{OK}pipe_topology: {value}")
    if value.replace(" ", "") == "15|15|2911.0":
        print("     与期望值 15|15|2911.0 一致")
        return True
    print(f"{WARN}与期望值 15|15|2911.0 不一致 —— 可能改过演示数据，确认下是否预期")
    return True


def check_dist() -> bool:
    print("\n[4/4] 前端产物")
    try:
        spec = importlib.util.spec_from_file_location(
            "rebuild_frontend", ROOT / "scripts" / "rebuild_frontend.py"
        )
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    except Exception as ex:
        print(f"{WARN}无法加载 rebuild_frontend.py：{ex}")
        return True

    stale = mod.check_src_newer_than_dist()
    if stale:
        print(f"{WARN}dist 落后于源码（{len(stale)} 个文件更新）")
        for name in stale[:8]:
            print(f"         · {name}")
        if len(stale) > 8:
            print(f"         … 另有 {len(stale) - 8} 个")
        print("     → 跑 python scripts/rebuild_frontend.py 重建")
        print("       （只跑 npm run dev 的话用的是 src，可以忽略本项）")
    else:
        print(f"{OK}dist 比源码新")

    try:
        live, everything, orphans, missing = mod.analyse()
        line = f"入口可达 {len(live)} / assets {len(everything)} / 孤儿 {len(orphans)} / 引用缺失 {len(missing)}"
        if missing:
            print(f"{BAD}{line}")
            print("     → 产物不完整，重建：python scripts/rebuild_frontend.py")
            return False
        print(f"{OK}{line}")
    except SystemExit as ex:
        print(f"{WARN}{ex}")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="WaterNet 联调栈自检")
    ap.add_argument("--ports-only", action="store_true", help="只查端口")
    ap.add_argument("--login", action="store_true", help="真实登录一次（会挤掉浏览器会话）")
    ap.add_argument("--psql", default=DEFAULT_PSQL, help="psql.exe 路径")
    args = ap.parse_args()

    print("=" * 62)
    print("  WaterNet 联调栈自检")
    print("=" * 62)

    ok = check_ports()
    if args.ports_only:
        print("\n" + "=" * 62)
        print("  端口层" + ("正常" if ok else "有问题"))
        return 0 if ok else 1

    api_ok = check_api(args.login) if ok else False
    if not ok:
        print("\n[2/4] 后端接口 —— 跳过（核心端口没起）")
        print("[3/4] 数据库 —— 跳过")
    db_ok = check_db(args.psql) if ok else False
    dist_ok = check_dist()

    print("\n" + "=" * 62)
    if ok and api_ok and db_ok and dist_ok:
        print("  结论：可以演示")
    elif ok and api_ok:
        print("  结论：核心链路正常，上面带 [~] 的项目自行确认")
    else:
        print("  结论：有硬性问题，先处理上面带 [!!] 的项")
    print("=" * 62)
    return 0 if (ok and api_ok and db_ok and dist_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
