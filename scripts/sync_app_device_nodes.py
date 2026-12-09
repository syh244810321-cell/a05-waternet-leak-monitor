#!/usr/bin/env python3
"""把 Web 端的设备落点同步到 App 的 GIS 页（`app/hybrid/html/gis-map.html`）。

## 背景

App 的管网图是独立实现（Leaflet + 高德底图，`web-view` 载本地 HTML），
设备落点**硬编码**在内嵌的 `BAKED_DEVICES` 表里，而不是运行时读 `device_nodes.json`
（web-view 里跨目录取静态资源不方便）。

Web 侧加了 15 台仪表（N1/N2 声学相关仪对、PC/PD/PE 追加压力计）之后，
App 那张表还是 18 台 —— 少 15 个点，两边就不一致了。这个脚本按与 web
完全相同的三步把落点算出来并追加进去：

  1. `device_nodes.json`        设备 → 历史管网节点 id
  2. `pipes_web.json`           节点 id → 北京经纬度（原始 DXF）
  3. `geo.transformOldPipeCoord` 北京 → 宁波（锚点 + ×3.2 + 平移）

## 只追加，不重算已有行

已有 18 行的值是逐位验证过的（复算与 App 现值完全一致），
**保持原样**，只把缺的追加进去 —— 改这个文件不该动到已经对齐的部分。

用法：
  python scripts/sync_app_device_nodes.py --check   # 只报告差异
  python scripts/sync_app_device_nodes.py           # 写入
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_HTML = REPO_ROOT.parent / "app" / "hybrid" / "html" / "gis-map.html"
APP_HTML_BUILD = (
    REPO_ROOT.parent / "app" / "unpackage" / "dist" / "dev" / "app-plus"
    / "hybrid" / "html" / "gis-map.html"
)
DEVICE_NODES = REPO_ROOT / "vue-frontend" / "public" / "models" / "3dtiles" / "device_nodes.json"
PIPES_WEB = REPO_ROOT / "vue-frontend" / "public" / "models" / "3dtiles" / "pipes_web.json"

# 与 vue-frontend/src/utils/geo.ts 严格一致
OLD_PIPE_ANCHOR = (116.397428, 39.90923)
PIPE_NET_SCALE = 3.2
DEMO_CENTER = (121.5504, 29.8746)
METERS_PER_DEG_LAT = 110850

ENTRY_RE = re.compile(r"'([A-Z]{2}\d{2}-[A-Z0-9]{1,2})':\s*\[([0-9.]+),\s*([0-9.]+)\]")


def meters_per_deg_lng(lat: float) -> float:
    return 111320 * math.cos(math.radians(lat))


def transform(lng: float, lat: float) -> tuple[float, float]:
    east_m = (lng - OLD_PIPE_ANCHOR[0]) * meters_per_deg_lng(OLD_PIPE_ANCHOR[1])
    north_m = (lat - OLD_PIPE_ANCHOR[1]) * METERS_PER_DEG_LAT
    return (
        DEMO_CENTER[0] + east_m * PIPE_NET_SCALE / meters_per_deg_lng(DEMO_CENTER[1]),
        DEMO_CENTER[1] + north_m * PIPE_NET_SCALE / METERS_PER_DEG_LAT,
    )


def fmt(value: float) -> str:
    """输出足够精度并去掉尾随零，与文件里既有行的风格一致。"""
    text = f"{value:.9f}".rstrip("0").rstrip(".")
    return text or "0"


def build_entries() -> tuple[dict[str, tuple[float, float]], dict[str, int]]:
    nodes = {n["id"]: n for n in json.loads(PIPES_WEB.read_text(encoding="utf-8"))["nodes"]}
    devices = json.loads(DEVICE_NODES.read_text(encoding="utf-8"))["devices"]
    coords = {
        device_id: transform(nodes[node_id]["lng"], nodes[node_id]["lat"])
        for device_id, node_id in devices.items()
    }
    return coords, devices


def main() -> int:
    parser = argparse.ArgumentParser(description="同步 App GIS 页的设备落点")
    parser.add_argument("--check", action="store_true", help="只报告差异，不写文件")
    args = parser.parse_args()

    if not APP_HTML.exists():
        print(f"找不到 App GIS 页：{APP_HTML}", file=sys.stderr)
        return 1

    coords, devices = build_entries()
    source = APP_HTML.read_text(encoding="utf-8")
    existing = {m[0] for m in ENTRY_RE.findall(source)}

    missing = sorted(k for k in coords if k not in existing)
    extra = sorted(k for k in existing if k not in coords)

    print(f"App 现有 {len(existing)} 台 / 应同步 {len(coords)} 台")
    if extra:
        print(f"  ⚠️ App 里有 {len(extra)} 台已不在映射中：{', '.join(extra)}")
    if not missing:
        print("  ✓ 已是最新，无需改动")
        return 0
    print(f"  需追加 {len(missing)} 台：{', '.join(missing)}")

    if args.check:
        return 1

    # 追加到 BAKED_DEVICES 末尾：定位 'NC03-NO': 那一整行，在它后面插入。
    # 不写死坐标值 —— 行里的数字格式（尾随零/精度）随生成方式变过，硬编码会脆。
    lines = source.splitlines(keepends=True)
    anchor_index = next(
        (i for i, line in enumerate(lines) if re.match(r"\s*'NC03-NO':\s*\[", line)),
        None,
    )
    if anchor_index is None:
        print("找不到 BAKED_DEVICES 的锚点行（'NC03-NO'），请手工确认文件结构", file=sys.stderr)
        return 1

    block = "".join(
        f"  '{key}': [{fmt(coords[key][0])}, {fmt(coords[key][1])}],\n"
        for key in missing
    )
    lines.insert(anchor_index + 1, block)
    updated = "".join(lines)
    updated = updated.replace(
        "/** 18 台设备在历史管网上的落点（与网站 pipeGraph.deviceNodeCoord 同值） */",
        "/**\n"
        " * 33 台设备在历史管网上的落点（与网站 pipeGraph.deviceNodeCoord 同值）。\n"
        " * 前 18 台是管网节点（IN/TA/TB/PA/PB/NO）；后 15 台是仪表：\n"
        " * N1/N2 声学相关仪对、PC/PD/PE 追加压力计。与 web 的 device_nodes.json 同源，\n"
        " * 由 tools/bake-device-nodes.mjs 选点后按 geo.transformOldPipeCoord 换算而来。\n"
        " * 同步脚本：scripts/sync_app_device_nodes.py\n"
        " */",
        1,
    )
    APP_HTML.write_text(updated, encoding="utf-8")
    print(f"已写入 {APP_HTML}")

    # dev 构建产物也同步一份，否则跑构建版还是老图
    if APP_HTML_BUILD.exists():
        APP_HTML_BUILD.write_text(updated, encoding="utf-8")
        print(f"已同步 {APP_HTML_BUILD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
