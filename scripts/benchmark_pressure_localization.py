#!/usr/bin/env python3
"""压力模型法定位离线基准：同管段命中率 / 位置误差 / 误报率 / 布点对比。

用 `IOT-Simulate/demo_network.py`（**与模拟器生成压力时用的是同一份模型**）
算灵敏度矩阵，再用非负最小二乘反解，评估不同压力计布点方案。

为什么强调"同一份模型"：如果生成数据的模型和反解用的模型不是同一个，
测出来的就是**模型失配误差**，不是算法精度。这里刻意共用，把口径说干净。

口径限制：
  1. 这是「算法 vs 我们自己的水力模型」，不含真实管网的模型误差。
  2. 漏量注入在管段**下游节点**（树网里等价于该管段漏水），
     因此本基准评的是**管段级**命中率，不是管段内里程精度 ——
     后者是声学那一级的职责。
  3. 压力量测噪声 σ=0.007 MPa（与实测逐窗抖动一致）。

用法：
  python scripts/benchmark_pressure_localization.py
  python scripts/benchmark_pressure_localization.py --json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import nnls

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "IOT-Simulate"))

import demo_network as D  # noqa: E402

PRESSURE_NOISE_MPA = 0.007      # 实测逐窗抖动 ≈ 0.007 MPa
LEAK_Q_RANGE = (15.0, 90.0)     # 注入漏量 m³/h

# 布点方案对比：传感器后缀 → 它测的管网节点后缀
SCHEMES = {
    "现状 PA+PB（2 个）": {"PA": "PA", "PB": "PB"},
    "PA/PB + TA/TB/NO（5 个）": {"PA": "PA", "PB": "PB", "PC": "TA", "PD": "TB", "PE": "NO"},
    "PA/PB + TA/TB（4 个）": {"PA": "PA", "PB": "PB", "PC": "TA", "PD": "TB"},
    "全部 6 个设备节点": {
        "PA": "PA", "PB": "PB", "PC": "TA", "PD": "TB", "PE": "NO", "PF": "IN",
    },
}


def evaluate(zone_id: int, scheme: dict[str, str], trials: int, rng: random.Random,
             leak_q: float, noise: float) -> dict:
    """跑一遍布点方案，返回同管段命中率等指标。"""
    monitors = [D.node_id(zone_id, node) for node in scheme.values()]
    matrix, pipes = D.sensitivity_matrix(zone_id, monitors, leak_q)
    # 单位 MPa/(m³/h)，与下面的实测残差（MPa）同量纲，可直接反解
    S = np.asarray(matrix, dtype=np.float64)          # (监测点, 管段)

    base = D.node_pressures_mpa(zone_id)
    base_vec = np.array([base[m] for m in monitors])

    hit1 = hit3 = 0
    leak_trials = 0
    for _ in range(trials):
        pipe = rng.choice(pipes)
        magnitude = rng.uniform(*LEAK_Q_RANGE)
        now = D.node_pressures_mpa(zone_id, pipe, magnitude)
        observed = np.array([now[m] for m in monitors])
        residual = base_vec - observed + np.random.normal(0.0, noise, len(monitors))

        q_hat, _ = nnls(S, residual)
        order = np.argsort(q_hat)[::-1]
        leak_trials += 1
        if pipes[order[0]] == pipe:
            hit1 += 1
        if pipe in [pipes[i] for i in order[:3]]:
            hit3 += 1

    # 正常对照：无漏损时会不会凭空指一条管段。
    # 判据与线上一致 —— 只看反解出来的压力降是否超过 3σ（超过就会被当成有效证据）。
    control_trials = max(20, trials // 4)
    false_alarms = 0
    for _ in range(control_trials):
        residual = -np.random.normal(0.0, noise, len(monitors))
        q_hat, _ = nnls(S, residual)
        if float((S @ q_hat).max()) > 3.0 * noise:
            false_alarms += 1

    return {
        "monitors": len(monitors),
        "rank": int(np.linalg.matrix_rank(S, tol=1e-9)),
        "pipes": len(pipes),
        "top1": hit1 / max(1, leak_trials),
        "top3": hit3 / max(1, leak_trials),
        "false_alarm_rate": false_alarms / control_trials,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="压力模型法定位离线基准")
    parser.add_argument("--zone", type=int, default=1)
    parser.add_argument("--trials", type=int, default=400)
    parser.add_argument("--leak-q", type=float, default=30.0, help="算灵敏度用的基准漏量")
    parser.add_argument("--noise", type=float, default=PRESSURE_NOISE_MPA)
    parser.add_argument("--seed", type=int, default=20260919)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    rows = []
    for name, scheme in SCHEMES.items():
        result = evaluate(args.zone, scheme, args.trials, rng, args.leak_q, args.noise)
        rows.append({"scheme": name, **result})

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    print("=" * 78)
    print("压力模型法定位离线基准")
    print("=" * 78)
    print(f"分区 {args.zone}｜管段 {rows[0]['pipes']} 条｜"
          f"压力量测噪声 σ={args.noise * 1000:.1f} kPa｜漏量 {LEAK_Q_RANGE[0]:.0f}~{LEAK_Q_RANGE[1]:.0f} m³/h")
    print()
    print(f"{'压力计布点':<26}{'数量':>5}{'rank':>6}{'同管段命中':>11}{'Top-3':>9}{'误报率':>9}")
    print("-" * 78)
    for row in rows:
        print(f"{row['scheme']:<26}{row['monitors']:>5}{row['rank']:>6}"
              f"{row['top1'] * 100:>10.1f}%{row['top3'] * 100:>8.1f}%"
              f"{row['false_alarm_rate'] * 100:>8.1f}%")
    print()
    print(f"随机猜基线：同管段 {100.0 / rows[0]['pipes']:.1f}%")
    print()
    print("⚠ 口径：算法 vs 我们自己的水力模型（模拟器生成压力用的就是这一份），")
    print("  不含真实管网模型误差。评的是**管段级**命中，管段内里程由声学那级负责。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
