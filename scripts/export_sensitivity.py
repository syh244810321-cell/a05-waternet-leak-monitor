#!/usr/bin/env python3
"""导出压力灵敏度矩阵到 AI 侧（`ai-python/config/pipe_sensitivity.json`）。

## 为什么离线算

灵敏度矩阵只取决于**管网拓扑**，与实时数据无关。在线反解每来一条告警都重算
一遍是浪费；而且 AI 侧没有数据库驱动（venv 是 uv 管理的、装不了 psycopg），
拿不到 `pipe_topology`，所以由这个脚本用 `IOT-Simulate/demo_network.py`
（与模拟器生成压力时**同一份模型**）离线算好落盘。

## 什么时候要重跑

改了以下任何一项后都要重新导出，否则在线反解用的是**过期的矩阵**：

- `demo_network.PIPE_TEMPLATE`（管网拓扑）
- `demo_network.PRESSURE_SENSOR_NODE`（压力计布点）
- `demo_network.TERMINAL_DEMAND_M3H` / `SOURCE_HEAD_M`（工况）

用法：
  python scripts/export_sensitivity.py
  python scripts/export_sensitivity.py --leak-q 30 --check
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "IOT-Simulate"))

import demo_network as D  # noqa: E402

OUTPUT_PATH = REPO_ROOT / "ai-python" / "config" / "pipe_sensitivity.json"
SCHEMA_VERSION = 1


def build_document(leak_q: float) -> dict:
    zones = {}
    for zone_id in sorted(D.ZONE_PREFIX):
        sensors = list(D.PRESSURE_SENSOR_NODE)
        monitor_nodes = [D.node_id(zone_id, D.PRESSURE_SENSOR_NODE[s]) for s in sensors]
        matrix, pipes = D.sensitivity_matrix(zone_id, monitor_nodes, leak_q)

        net = D.build_network(zone_id)
        segments = {seg["pipe_no"]: seg for seg in net.segments}

        zones[str(zone_id)] = {
            "monitors": sensors,                       # 压力传感器后缀，与设备号末段对应
            "monitorNodes": monitor_nodes,             # 每个传感器实际测量的管网节点
            "pipes": [
                {
                    "pipeNo": pipe,
                    "fromNode": segments[pipe]["u"],
                    "toNode": segments[pipe]["v"],
                    "lengthM": segments[pipe]["length_m"],
                }
                for pipe in pipes
            ],
            "matrix": matrix,                          # S[监测点][管段]，MPa/(m³/h)
        }

    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "generatedBy": "scripts/export_sensitivity.py",
        "sourceModel": "IOT-Simulate/demo_network.py",
        "unit": "MPa/(m3/h)",
        "probeLeakQm3h": leak_q,
        "zones": zones,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="导出压力灵敏度矩阵")
    parser.add_argument("--leak-q", type=float, default=30.0, help="探测漏量 m³/h")
    parser.add_argument("--out", type=Path, default=OUTPUT_PATH)
    parser.add_argument("--check", action="store_true", help="只校验，不写文件")
    args = parser.parse_args()

    document = build_document(args.leak_q)
    payload = json.dumps(document, ensure_ascii=False, indent=2) + "\n"

    if args.check:
        if not args.out.exists():
            print(f"✗ 缺少 {args.out}，请先运行 python scripts/export_sensitivity.py", file=sys.stderr)
            return 1
        try:
            existing = json.loads(args.out.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"✗ {args.out} 无法解析：{exc}", file=sys.stderr)
            return 1
        # 比对时剔除 generatedAt —— 它每次都变，否则永远判定为过期
        existing.pop("generatedAt", None)
        fresh = dict(document)
        fresh.pop("generatedAt", None)
        if existing != fresh:
            print(
                f"✗ {args.out} 已过期（模型改动后未重新导出）。"
                "请运行 python scripts/export_sensitivity.py",
                file=sys.stderr,
            )
            return 1
        print(f"✓ {args.out} 与当前模型一致")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(payload, encoding="utf-8")

    print(f"已导出 {args.out}")
    for zone_id, zone in document["zones"].items():
        print(f"  分区 {zone_id}：{len(zone['monitors'])} 个监测点 × {len(zone['pipes'])} 条管段")
        for sensor, node in zip(zone["monitors"], zone["monitorNodes"]):
            print(f"    {sensor} → 测点节点 {node}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
