#!/usr/bin/env python3
"""管网泄漏检测离线回测：把注入真值与 AI 告警对齐，输出可复现的准确率指标。

用法：
  python scripts/backtest_leak_detection.py
  python scripts/backtest_leak_detection.py --detect-grace-min 10 --json

数据来源（均为系统自产，不需要外部数据集）：
  local-runtime/ground-truth.jsonl  由 IOT-Simulate/iot_sim.py 在注入泄漏时写出
  local-runtime/ai-alarms.jsonl     由 ai-python 的 AiAlarmPublisher 在发布时写出

指标口径：
  检出率   注入区间内（宽限期内）至少出现一条同分区告警，记为检出
  误报     告警落在任何注入区间之外
  提前量   首次告警时刻 - 泄漏注入起始时刻（负值表示晚于注入）
  分类正确率 检出事件里 eventType 与注入场景一致的比例

注意：管段级 Top-k 命中率本脚本**不输出**。模拟器的注入是分区级的
（inflow = terminal / (1 - rate)），压力按分区整体下降，不存在“泄漏发生在
某一条具体管段”的真值。要报告 Top-k 必须先在模拟器里注入管段级漏损并在真值
里记录 pipeId，否则等于拿定位层的先验权重自证，数字没有意义。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TRUTH = REPO_ROOT / "local-runtime" / "ground-truth.jsonl"
DEFAULT_ALARMS = REPO_ROOT / "local-runtime" / "ai-alarms.jsonl"
TIME_PATTERN = "%Y-%m-%d %H:%M:%S"


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                print(f"警告：{path.name} 第 {line_number} 行解析失败: {exc}", file=sys.stderr)
    return records


def _parse_time(value: str) -> datetime:
    return datetime.strptime(value, TIME_PATTERN)


def build_leak_intervals(truth: list[dict]) -> dict[int, list[dict]]:
    """按分区把注入真值压成 [起始, 结束) 区间；结束未闭合的取真值末尾时刻。"""
    by_zone: dict[int, list[dict]] = defaultdict(list)
    for record in truth:
        by_zone[int(record["zoneId"])].append(record)

    intervals: dict[int, list[dict]] = {}
    for zone_id, records in by_zone.items():
        records.sort(key=lambda item: _parse_time(item["at"]))
        current: dict | None = None
        for record in records:
            moment = _parse_time(record["at"])
            leaking = float(record.get("leakRate", 0.0)) > 0.0
            if leaking and current is None:
                current = {
                    "start": moment,
                    "scenario": record.get("scenario", "unknown"),
                    "peak_rate": float(record["leakRate"]),
                }
            elif leaking and current is not None:
                current["peak_rate"] = max(current["peak_rate"], float(record["leakRate"]))
            elif not leaking and current is not None:
                current["end"] = moment
                intervals.setdefault(zone_id, []).append(current)
                current = None
        if current is not None:
            # 演示结束前泄漏不会自行归零，区间右端取最后一条真值时刻。
            current["end"] = _parse_time(records[-1]["at"])
            intervals.setdefault(zone_id, []).append(current)
    return intervals


def evaluate(
    intervals: dict[int, list[dict]],
    alarms: list[dict],
    detect_grace: timedelta,
) -> dict:
    """把告警与注入区间对齐，产出各项指标。"""
    events: list[dict] = []
    for zone_id, zone_intervals in sorted(intervals.items()):
        for interval in zone_intervals:
            events.append(
                {
                    "zone_id": zone_id,
                    "start": interval["start"],
                    "end": interval["end"],
                    "scenario": interval["scenario"],
                    "peak_rate": interval["peak_rate"],
                    "alarms": [],
                }
            )

    matched = 0
    for alarm in alarms:
        moment = _parse_time(alarm["alarmTime"])
        zone_id = int(alarm["zoneId"])
        host = next(
            (
                event
                for event in events
                if event["zone_id"] == zone_id
                and event["start"] - detect_grace <= moment <= event["end"] + detect_grace
            ),
            None,
        )
        if host is None:
            matched += 1
            continue
        host["alarms"].append({"at": moment, **alarm})
    false_alarms = matched

    detected = [event for event in events if event["alarms"]]
    latencies = [
        (min(item["at"] for item in event["alarms"]) - event["start"]).total_seconds() / 60.0
        for event in detected
    ]
    type_expected = {"gradual": "GRADUAL", "burst": "BURST"}
    typed = [
        event
        for event in detected
        if type_expected.get(event["scenario"]) is not None
    ]
    type_hits = [
        event
        for event in typed
        if sorted(event["alarms"], key=lambda item: item["at"])[0]["eventType"]
        == type_expected[event["scenario"]]
    ]

    return {
        "events": events,
        "detected": detected,
        "missed": [event for event in events if not event["alarms"]],
        "latencies_min": latencies,
        "total_alarms": len(alarms),
        "false_alarms": false_alarms,
        "typed_events": typed,
        "type_hits": type_hits,
    }


def _pct(numerator: int, denominator: int) -> str:
    return "n/a" if denominator == 0 else f"{numerator / denominator * 100:.1f}%"


def render(result: dict, truth_count: int, alarm_count: int) -> str:
    lines = ["=" * 72, "管网泄漏检测离线回测", "=" * 72]
    lines.append(
        f"真值记录 {truth_count} 条 / 告警记录 {alarm_count} 条 / "
        f"注入事件 {len(result['events'])} 起"
    )
    if not result["events"]:
        lines.append("")
        lines.append("没有注入事件可评估：先运行 start-algorithm-demo.ps1 生成真值与告警留痕。")
        return "\n".join(lines)

    lines.append("")
    lines.append(
        f"检出率      {_pct(len(result['detected']), len(result['events']))}"
        f"  ({len(result['detected'])}/{len(result['events'])})"
    )
    if result["latencies_min"]:
        lines.append(
            f"告警延迟    平均 {sum(result['latencies_min']) / len(result['latencies_min']):.1f} 分钟"
            f"  最短 {min(result['latencies_min']):.1f} 最长 {max(result['latencies_min']):.1f}"
            "   （负值=注入前告警）"
        )
    lines.append(
        f"误报        {result['false_alarms']} 条"
        f"  告警精确率 {_pct(alarm_count - result['false_alarms'], alarm_count)}"
    )
    if result["typed_events"]:
        lines.append(
            f"渐进/突发分类正确率  {_pct(len(result['type_hits']), len(result['typed_events']))}"
            f"  ({len(result['type_hits'])}/{len(result['typed_events'])})"
        )
    lines.append("管段级 Top-k 命中率  未计算（模拟器无管段级真值，见脚本头部说明）")

    lines.append("")
    lines.append(f"{'分区':>4} {'场景':>8} {'峰值泄漏率':>10} {'起始':>20} {'首告':>20} {'条数':>5}")
    for event in result["events"]:
        first = min((item["at"] for item in event["alarms"]), default=None)
        lines.append(
            f"{event['zone_id']:>4} {event['scenario']:>8} {event['peak_rate'] * 100:>9.1f}%"
            f" {event['start'].strftime(TIME_PATTERN):>20}"
            f" {first.strftime(TIME_PATTERN) if first else '未检出':>20}"
            f" {len(event['alarms']):>5}"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="管网泄漏检测离线回测")
    parser.add_argument("--ground-truth", type=Path, default=DEFAULT_TRUTH)
    parser.add_argument("--alarms", type=Path, default=DEFAULT_ALARMS)
    parser.add_argument(
        "--detect-grace-min",
        type=float,
        default=15.0,
        help="判定为同一事件的时间窗容差（分钟），需与聚合周期同量级",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读的汇总")
    args = parser.parse_args()

    truth = _read_jsonl(args.ground_truth)
    alarms = _read_jsonl(args.alarms)
    if not truth:
        print(f"未找到注入真值：{args.ground_truth}", file=sys.stderr)
        return 1
    if not alarms:
        print(f"未找到告警留痕：{args.alarms}", file=sys.stderr)
        return 1

    # 按演示轮次对齐。runId 由 start-algorithm-demo.ps1 同时下发给模拟器和 AI，
    # 两边写进各自的留痕；缺这个字段时多轮数据会无声地搅在一起，指标看着漂亮但不可信。
    truth_ids = {record.get("runId") for record in truth if record.get("runId")}
    alarm_ids = {record.get("runId") for record in alarms if record.get("runId")}
    shared = truth_ids & alarm_ids
    if shared:
        chosen = max(shared)
        if len(truth_ids) > 1 or len(alarm_ids) > 1:
            print(
                f"已按演示轮次 {chosen} 过滤（真值 {len(truth_ids)} 轮 / 告警 {len(alarm_ids)} 轮）",
                file=sys.stderr,
            )
        truth = [record for record in truth if record.get("runId") == chosen]
        alarms = [record for record in alarms if record.get("runId") == chosen]
    elif len(truth_ids) > 1:
        print(
            f"警告：注入真值里混有 {len(truth_ids)} 轮演示，而告警留痕没有 runId 可对齐，"
            "下面的指标是几轮搅在一起的结果。请用 start-algorithm-demo.ps1 启动演示"
            "（它会下发共同的轮次标识并归档上一轮留痕）。",
            file=sys.stderr,
        )

    intervals = build_leak_intervals(truth)
    result = evaluate(intervals, alarms, timedelta(minutes=args.detect_grace_min))

    if args.json:
        summary = {
            "events": len(result["events"]),
            "detected": len(result["detected"]),
            "detectionRate": round(len(result["detected"]) / len(result["events"]), 4)
            if result["events"]
            else None,
            "falseAlarms": result["false_alarms"],
            "alarmPrecision": round((len(alarms) - result["false_alarms"]) / len(alarms), 4)
            if alarms
            else None,
            "meanLatencyMin": round(
                sum(result["latencies_min"]) / len(result["latencies_min"]), 2
            )
            if result["latencies_min"]
            else None,
            "typeAccuracy": round(len(result["type_hits"]) / len(result["typed_events"]), 4)
            if result["typed_events"]
            else None,
            "topKHitRate": None,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(render(result, len(truth), len(alarms)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
