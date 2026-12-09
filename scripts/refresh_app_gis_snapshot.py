#!/usr/bin/env python3
"""刷新 App 管网图的内置离线快照（`gis-map.html` 里的 `const GIS = {...}`）。

## 这个快照是干什么的

`gis-map.html` 拉 `/api/gis/overview` 失败时（后端没起 / 断网 / 令牌失效）
会回退到内置快照，保证演示**永远能打开**而不是一片空白。
代价是快照会过期 —— 比如它还停在 2026-09-15 的 **18 台**设备，
而实时模式已经是 **33 台**，分区名也从「鄞州区DMA」改成了「鄞州DMA」。

## 只换四个键，不碰 pipes

`pipes`（503 段历史管网）是**内嵌的静态底网**，来自 `pipes_web.json`，
不是接口数据，必须原样保留。只替换：

    segments / devices / balance / leaks / generatedAt

用法：
  python scripts/refresh_app_gis_snapshot.py --check
  python scripts/refresh_app_gis_snapshot.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_HTML = REPO_ROOT.parent / "app" / "hybrid" / "html" / "gis-map.html"
APP_HTML_BUILD = (
    REPO_ROOT.parent / "app" / "unpackage" / "dist" / "dev" / "app-plus"
    / "hybrid" / "html" / "gis-map.html"
)
BACKEND = "http://localhost:8081"
SNAPSHOT_START = "const GIS = "

# ⚠ 不要用 `\{.*\}` 这类正则去抓 JSON：贪婪匹配会一路吃到文件末尾，
# 非贪婪又会被字符串里的 `};` 提前截断。按括号配对扫才是对的。
def find_snapshot(source: str) -> tuple[int, int] | None:
    """返回 `const GIS = ` 后面那个 JSON 对象的 [起, 止) 区间。"""
    start = source.find(SNAPSHOT_START)
    if start < 0:
        return None
    begin = source.find("{", start + len(SNAPSHOT_START))
    if begin < 0:
        return None

    depth = 0
    in_string = False
    escaped = False
    for index in range(begin, len(source)):
        char = source[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return begin, index + 1
    return None


def api(path: str, token: str | None = None, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(BACKEND + path, data=data, method="POST" if data else "GET")
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_overview() -> dict:
    login = api("/api/auth/login", payload={"username": "admin", "password": "Admin@12345"})
    token = login["data"]["token"]["accessToken"]
    return api("/api/gis/overview", token=token)["data"]


def slim(overview: dict) -> dict:
    """只保留快照需要的最小字段，避免把一堆后端内部结构塞进 HTML。"""
    return {
        "segments": overview.get("pipeSegments") or [],
        "devices": [
            {
                "deviceId": d.get("deviceId"),
                "deviceName": d.get("deviceName"),
                "zoneId": d.get("zoneId"),
                "deviceType": d.get("deviceType"),
                "avgFlow": d.get("avgFlow"),
                "avgPress": d.get("avgPress"),
                "noiseDb": d.get("noiseDb"),
                "noiseFreq": d.get("noiseFreq"),
                "isAbnormal": d.get("isAbnormal"),
                "abnormalType": d.get("abnormalType"),
                "dataSource": d.get("dataSource"),
                "lng": d.get("lng"),
                "lat": d.get("lat"),
            }
            for d in (overview.get("deviceReadings") or [])
        ],
        "balance": overview.get("balanceRecords") or [],
        "leaks": overview.get("leakPoints") or [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="刷新 App 管网图离线快照")
    parser.add_argument("--check", action="store_true", help="只比对，不写文件")
    args = parser.parse_args()

    if not APP_HTML.exists():
        print(f"找不到 App GIS 页：{APP_HTML}", file=sys.stderr)
        return 1

    source = APP_HTML.read_text(encoding="utf-8")
    span = find_snapshot(source)
    if span is None:
        print("找不到 `const GIS = {...}`，请手工确认文件结构", file=sys.stderr)
        return 1

    try:
        current = json.loads(source[span[0]:span[1]])
    except json.JSONDecodeError as exc:
        print(f"现有快照不是合法 JSON：{exc}", file=sys.stderr)
        return 1

    overview = fetch_overview()
    fresh = slim(overview)

    print(f"现有快照：{len(current.get('devices') or [])} 台设备，生成于 {current.get('generatedAt')}")
    print(f"接口数据：{len(fresh['devices'])} 台设备，"
          f"{len(fresh['segments'])} 条业务管段，{len(fresh['leaks'])} 个噪声异常点")

    if args.check:
        same = len(current.get("devices") or []) == len(fresh["devices"])
        print("  ✓ 设备数一致" if same else "  ✗ 设备数不一致，需刷新")
        return 0 if same else 1

    current.update(fresh)
    import time
    current["generatedAt"] = time.strftime("%Y-%m-%d")
    # 保持 pipes 原样（内嵌历史底网，不是接口数据）

    blob = json.dumps(current, ensure_ascii=False, separators=(",", ":"))
    updated = source[:span[0]] + blob + source[span[1]:]
    APP_HTML.write_text(updated, encoding="utf-8")
    print(f"已刷新 {APP_HTML}")

    if APP_HTML_BUILD.exists():
        APP_HTML_BUILD.write_text(updated, encoding="utf-8")
        print(f"已同步 {APP_HTML_BUILD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
