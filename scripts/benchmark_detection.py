#!/usr/bin/env python3
"""离线大规模回放基准：给出有统计意义的漏检率/检出率/误报率/分类正确率/告警延迟。

与 scripts/backtest_leak_detection.py 的分工：
  backtest  评一次真机演示，样本量 = 注入事件数（个位数），用于验收链路
  benchmark 直接驱动 LeakAnalyzer 合成数百条时间线，样本量可调，用于出指标

物理模型与 IOT-Simulate/iot_sim.py 对齐：
  末梢表流量  uniform(40, 180) m³/h 逐周期独立
  进水表流量  (TA + TB) / (1 - 损耗率)，损耗率 = max(背景 0.02~0.05, 注入泄漏率)
  压力        分区基线 - 0.32 * 注入泄漏率 + N(0, 0.01)
  设备投递顺序 IN, PA, PB, TA, TB（与 cpp-engine pg_reader 的 ORDER BY device_id 一致）

额外引入 --meter-error-pct：给进水表读数乘一个乘性误差，模拟计量误差造成的产销差噪声。
真实 DMA 的产销差不可能像纯仿真那样干净，不给这个噪声的话漏检率会显著偏好。

重要口径限制（写进报告时必须一起说）：
  1. 这是“算法 vs 我们自己的仿真模型”，不代表真实管网泛化能力。
  2. 仿真里注入是分区级的，不存在管段级真值，因此不输出 Top-k 定位命中率。
  3. 未启用告警冷却（mark_published 由 AiPipeline 调用，此处不经流水线），
     所以误报按“时间线是否出现误报”统计，不按告警条数统计。
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai-python"))

import waternet_ai.leak_analyzer as leak_analyzer
from waternet_ai.config import AppConfig
from waternet_ai.leak_analyzer import LeakAnalyzer
from waternet_ai.models import FlowAggMessage

ZONE_PREFIX = {1: "DC01", 2: "XC02", 3: "NC03"}
ZONE_PRESSURE_BASELINE = {1: 0.42, 2: 0.45, 3: 0.40}
PRESS_LEAK_DROP_PER_RATE = 0.32
PRESS_MEASUREMENT_NOISE = 0.01
WINDOW_MINUTES = 1.0  # 对应 AGG_INTERVAL_SEC=60

WARMUP_WINDOWS = 12
TOTAL_WINDOWS = 45


def make_config(min_confidence: float) -> AppConfig:
    return AppConfig(
        deepseek_api_key="", deepseek_base_url="", deepseek_model="",
        deepseek_timeout_sec=1.0, deepseek_enabled=False,
        zmq_sub_connect="", zmq_pub_bind="", zmq_recv_timeout_ms=1, zmq_snd_hwm=1,
        analysis_buffer_size=20, anomaly_contamination=0.15,
        min_confidence_to_publish=min_confidence, alarm_cooldown_sec=0,
        rule_only_fallback=True,
    )


@dataclass
class ZoneState:
    background: float
    severity: float          # 峰值附加泄漏率，0 表示正常对照
    ramp_windows: int        # 爬坡跨度；1 表示瞬时阶跃（突发）

    def rate(self, window: int) -> float:
        """该分区在第 window 个窗口的注入泄漏率（不含背景损耗）。"""
        if window < WARMUP_WINDOWS or self.severity <= 0.0:
            return 0.0
        if self.ramp_windows <= 1:
            return self.severity
        progress = min(1.0, (window - WARMUP_WINDOWS + 1) / self.ramp_windows)
        return self.severity * progress


def run_timeline(
    rng: random.Random,
    severities: dict[int, float],
    ramps: dict[int, int],
    meter_error_pct: float,
    min_confidence: float,
) -> list[dict]:
    """跑一条 3 分区时间线，返回全部已发布告警。"""
    analyzer = LeakAnalyzer(make_config(min_confidence))
    states = {
        zone: ZoneState(
            background=rng.uniform(0.02, 0.05),
            severity=severities[zone],
            ramp_windows=ramps[zone],
        )
        for zone in (1, 2, 3)
    }
    alarms: list[dict] = []
    msg_id = 0
    base_time = datetime(2026, 3, 1, 9, 0, 0)

    for window in range(TOTAL_WINDOWS):
        stamp = base_time + timedelta(minutes=WINDOW_MINUTES * window)
        for zone, state in states.items():
            prefix = ZONE_PREFIX[zone]
            ta_flow = rng.uniform(40.0, 180.0)
            tb_flow = rng.uniform(40.0, 180.0)
            loss = max(state.background, state.rate(window))
            loss = min(loss, 0.60)
            inflow = (ta_flow + tb_flow) / (1.0 - loss)
            inflow *= 1.0 + rng.gauss(0.0, meter_error_pct)

            injected = state.rate(window)
            baseline = ZONE_PRESSURE_BASELINE[zone]
            drop = PRESS_LEAK_DROP_PER_RATE * injected
            noise = lambda: rng.gauss(0.0, PRESS_MEASUREMENT_NOISE)  # noqa: E731
            specs = [
                (f"{prefix}-IN", 4, inflow, baseline - drop + noise()),
                (f"{prefix}-PA", 1, 0.0, baseline - drop + noise()),
                (f"{prefix}-PB", 1, 0.0, baseline - drop - 0.01 + noise()),
                (f"{prefix}-TA", 4, ta_flow, 0.41),
                (f"{prefix}-TB", 4, tb_flow, 0.41),
            ]
            for device_id, device_type, flow, press in specs:
                message = FlowAggMessage(
                    version="1.0", msg_id=str(msg_id), source="CPP",
                    device_id=device_id, zone_id=zone, device_type=device_type,
                    agg_window_sec=int(WINDOW_MINUTES * 60),
                    avg_flow=flow, max_flow=flow * 1.02,
                    avg_press=press, min_press=press - 0.01, max_press=press + 0.01,
                    signal_type="FLOW_PRESS_AGG", abnormal_type="NONE",
                    is_abnormal=False, collect_time=stamp, data_source=3,
                )
                msg_id += 1
                candidate = analyzer.ingest(message)
                if candidate is None:
                    continue
                judgment = analyzer.finalize_judgment(candidate, None)
                if judgment is None:
                    continue
                alarms.append({
                    "zone": zone,
                    "window": window,
                    "event_type": judgment.event_type,
                    "leak_level": judgment.leak_level,
                    "confidence": judgment.confidence,
                })
    return alarms


def score(alarms: list[dict], severities: dict[int, float], ramps: dict[int, int]) -> list[dict]:
    """把一条时间线上的告警归因到各分区。"""
    outcomes = []
    for zone, severity in severities.items():
        zone_alarms = [item for item in alarms if item["zone"] == zone]
        early = [item for item in zone_alarms if item["window"] < WARMUP_WINDOWS]
        after = [item for item in zone_alarms if item["window"] >= WARMUP_WINDOWS]
        outcomes.append({
            "zone": zone,
            "severity": severity,
            "expected": (
                "control" if severity <= 0.0
                else ("BURST" if ramps[zone] <= 1 else "GRADUAL")
            ),
            "alarmed": bool(after),
            "alarm_count": len(after),
            "spurious_before_leak": bool(early),
            "latency_windows": (min(i["window"] for i in after) - WARMUP_WINDOWS) if after else None,
            "event_type": (sorted(after, key=lambda i: i["window"])[0]["event_type"] if after else None),
        })
    return outcomes


def aggregate(rows: list[list[dict]]) -> dict:
    buckets: dict[float, list[dict]] = {}
    controls: list[dict] = []
    for outcomes in rows:
        for item in outcomes:
            if item["expected"] == "control":
                controls.append(item)
            else:
                buckets.setdefault(item["severity"], []).append(item)

    table = []
    for severity in sorted(buckets):
        items = buckets[severity]
        hit = [item for item in items if item["alarmed"]]
        typed = [item for item in hit if item["expected"] in ("GRADUAL", "BURST")]
        type_hits = [item for item in typed if item["event_type"] == item["expected"]]
        latencies = [item["latency_windows"] * WINDOW_MINUTES for item in hit]
        table.append({
            "severity_pp": round(severity * 100, 1),
            "trials": len(items),
            "detected": len(hit),
            "detection_rate": round(len(hit) / len(items), 4),
            "miss_rate": round(1 - len(hit) / len(items), 4),
            "median_latency_min": round(median(latencies), 1) if latencies else None,
            "classification_rate": round(len(type_hits) / len(typed), 4) if typed else None,
            "alarms_per_timeline": (
                round(sum(item["alarm_count"] for item in hit) / len(hit), 1) if hit else None
            ),
        })

    spurious = [item for item in controls if item["alarmed"] or item["spurious_before_leak"]]
    return {
        "leak_table": table,
        "control_timelines": len(controls),
        "control_false_alarms": len(spurious),
        "control_false_alarm_rate": round(len(spurious) / len(controls), 4) if controls else None,
        "control_alarms": sum(item["alarm_count"] for item in controls)
        + sum(1 for item in controls if item["spurious_before_leak"]),
    }


def render(summary: dict, trials: int, meter_error_pct: float, min_confidence: float) -> str:
    lines = ["=" * 78, "管网泄漏检测离线基准（合成回放）", "=" * 78]
    lines.append(
        f"时间线 {trials} 条 × 3 分区（1=渐进, 2=突发, 3=正常对照）｜"
        f"窗口 60s｜进水表计量误差 {meter_error_pct * 100:.1f}%｜发布阈值 {min_confidence:.2f}"
    )
    lines.append("")
    lines.append(
        f"{'附加泄漏率':>10} {'样本':>5} {'检出':>5} {'检出率':>8} "
        f"{'漏检率':>8} {'中位延迟':>9} {'分类正确率':>11}"
    )
    for row in summary["leak_table"]:
        latency = "n/a" if row["median_latency_min"] is None else f"{row['median_latency_min']}min"
        classification = (
            "n/a"
            if row["classification_rate"] is None
            else f"{row['classification_rate'] * 100:.1f}%"
        )
        lines.append(
            f"{row['severity_pp']:>9.1f}pp {row['trials']:>5} {row['detected']:>5}"
            f" {row['detection_rate'] * 100:>7.1f}% {row['miss_rate'] * 100:>7.1f}%"
            f" {latency:>9} {classification:>11}"
            f" {str(row['alarms_per_timeline']) + '/区':>9}"
        )
    lines.append("")
    lines.append(
        f"正常对照：{summary['control_false_alarms']}/{summary['control_timelines']} 条时间线出现误报"
        f"  （误报率 {summary['control_false_alarm_rate'] * 100:.1f}%"
        f"，共 {summary['control_alarms']} 条误报告警）"
    )
    lines.append("管段级 Top-k 命中率：未计算（仿真无管段级真值）")
    return "\n".join(lines)


def run_one(args_tuple: tuple) -> list[dict]:
    """供多进程调用：跑一条时间线并返回归因结果。"""
    trial_seed, severity, ramps, meter_error, min_confidence, level_min_z = args_tuple
    # spawn 出来的子进程各自重新导入模块，所以门限要在工作进程里单独设置。
    leak_analyzer.LEVEL_MIN_Z = level_min_z
    rng = random.Random(trial_seed)
    severities = {1: severity, 2: severity, 3: 0.0}
    alarms = run_timeline(rng, severities, ramps, meter_error, min_confidence)
    return score(alarms, severities, ramps)


def main() -> int:
    parser = argparse.ArgumentParser(description="管网泄漏检测离线基准")
    parser.add_argument("--trials", type=int, default=60)
    parser.add_argument(
        "--severities", type=float, nargs="+",
        default=[0.02, 0.04, 0.06, 0.10, 0.15, 0.22],
        help="附加泄漏率（百分点，以小数表示）网格",
    )
    parser.add_argument("--gradual-ramp", type=int, default=10)
    parser.add_argument("--meter-error-pct", type=float, default=0.015)
    parser.add_argument("--min-confidence", type=float, default=0.55)
    parser.add_argument(
        "--level-min-z", type=float, default=None,
        help="产销差水平显著性门限（标准误倍数）；不给则用 leak_analyzer 默认值",
    )
    parser.add_argument("--seed", type=int, default=20260918)
    parser.add_argument(
        "--jobs", type=int, default=1,
        help="并行进程数；一条时间线约 1 分钟，60 条建议开满核心",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--out", type=str, default=None,
        help="每完成一条时间线就把当前汇总写到该路径，长任务中断也不丢结果",
    )
    args = parser.parse_args()

    ramps = {1: args.gradual_ramp, 2: 1, 3: 1}
    level_min_z = (
        leak_analyzer.LEVEL_MIN_Z if args.level_min_z is None else args.level_min_z
    )
    leak_analyzer.LEVEL_MIN_Z = level_min_z
    jobs = [
        (
            f"{args.seed}-{index}",
            args.severities[index % len(args.severities)],
            ramps,
            args.meter_error_pct,
            args.min_confidence,
            level_min_z,
        )
        for index in range(args.trials)
    ]

    rows: list[list[dict]] = []
    if args.jobs > 1:
        import concurrent.futures

        with concurrent.futures.ProcessPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(run_one, job) for job in jobs]
            for future in concurrent.futures.as_completed(futures):
                rows.append(future.result())
    else:
        for job in jobs:
            rows.append(run_one(job))
            # 一条时间线约 1 分钟，长时间运行需要能看到进度。
            partial = aggregate(rows)
            print(
                f"[{len(rows)}/{args.trials}] 对照误报率 "
                f"{partial['control_false_alarm_rate'] * 100:.1f}%"
                f"  （{partial['control_false_alarms']}/{partial['control_timelines']}）",
                flush=True,
            )
            _write_out(args, partial)

    summary = aggregate(rows)
    _write_out(args, summary)
    if args.json:
        print(json.dumps({"trials": args.trials, **summary}, ensure_ascii=False, indent=2))
    else:
        print(render(summary, args.trials, args.meter_error_pct, args.min_confidence))
    return 0


def _write_out(args, summary: dict) -> None:
    if not args.out:
        return
    Path(args.out).write_text(
        json.dumps({"trials": args.trials, **summary}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    sys.exit(main())
