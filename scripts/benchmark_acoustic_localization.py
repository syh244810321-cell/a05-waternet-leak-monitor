#!/usr/bin/env python3
"""声学相关定位离线基准：给出定位误差分布、拒绝率、误报率与波速敏感性。

与另外两个基准脚本的分工：

| 脚本 | 测什么 |
|---|---|
| `backtest_leak_detection.py` | 产销差那条链路：检出率/延迟/误报（一次真机演示） |
| `benchmark_detection.py` | 产销差那条链路：有统计意义的检出率 |
| **本脚本** | **声学定位：位置误差、可信度判据的拒绝/误报、波速标定敏感性** |

## 它测的是真代码，不是重写一份

直接 import `IOT-Simulate/acoustic_sim.py`（波形生成）与
`ai-python/waternet_ai/acoustic_localizer.py`（定位），
所以基准与线上跑的是同一套实现。`acoustic_sim` 是纯 Python 的，
在 AI 的 venv（有 numpy）里也能直接跑。

## 口径限制（必须一起说）

- 这是「算法 vs 我们自己的传播模型」，**不含**真实管道的色散、多路径、
  管材差异、接头反射 —— 那些才是现场精度的主要来源。
- 波速 1200 m/s 是典型值，真实管道必须现场标定（见 `--speed-error` 那一组）。
- 数字用于**方法对比与方案选型**，不是对外宣称的现场精度。

用法：
  python scripts/benchmark_acoustic_localization.py
  python scripts/benchmark_acoustic_localization.py --trials 200 --json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "IOT-Simulate"))
sys.path.insert(0, str(REPO_ROOT / "ai-python"))

import acoustic_sim  # noqa: E402
from sim_config import (  # noqa: E402
    ACOUSTIC_FS_HZ,
    ACOUSTIC_PIPE_BY_ZONE,
    ACOUSTIC_SENSOR_PAIR,
    ACOUSTIC_SPEED_MPS,
    acoustic_sensor_positions_m,
)
from waternet_ai.acoustic_localizer import (  # noqa: E402
    localize_pair,
    stable_location,
)

ZONE_ID = 1
# 有效相关区间：传感器各内缩 10 m，漏点必须夹在两台之间才有唯一解
POSITION_MIN_M = 25.0
POSITION_MAX_M = 191.0


def _one_trial(rng: random.Random, position_m: float, speed_error: float,
               frame_index: int, leak_rate: float) -> tuple[float, bool]:
    """跑一次定位，返回 (误差 m, 是否被接受)。"""
    pair = ACOUSTIC_SENSOR_PAIR[ZONE_ID]
    pos_a, pos_b = acoustic_sensor_positions_m(ZONE_ID)
    span = pos_b - pos_a

    acoustic_sim._leak_pos_by_zone[ZONE_ID] = position_m
    acoustic_sim._frame_cache.clear()
    now = 1_789_000_000.0 + frame_index * 5.0

    _, _, wave_a = acoustic_sim.build_noise_frame(pair[0], ZONE_ID, leak_rate, now)
    _, _, wave_b = acoustic_sim.build_noise_frame(pair[1], ZONE_ID, leak_rate, now)

    # 定位侧用**假定**波速：与真实波速不一致即模拟"未做现场标定"
    assumed_speed = ACOUSTIC_SPEED_MPS * (1.0 + speed_error)
    location = localize_pair(
        sensor_a=pair[0],
        sensor_b=pair[1],
        wave_a=wave_a,
        wave_b=wave_b,
        pipe_no=ACOUSTIC_PIPE_BY_ZONE[ZONE_ID],
        span_m=span,
        sensor_a_position_m=pos_a,
        fs=ACOUSTIC_FS_HZ,
        speed_mps=assumed_speed,
    )
    location.zone_id = ZONE_ID
    return location.position_m - position_m, location


def _stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "median": round(statistics.median(ordered), 3),
        "p90": round(ordered[int(0.9 * (len(ordered) - 1))], 3),
        "max": round(ordered[-1], 3),
    }


def run_single_frame(rng: random.Random, trials: int, leak_rate: float) -> dict:
    """单帧定位误差分布（不含多帧一致性判定）。"""
    errors = []
    for index in range(trials):
        position = rng.uniform(POSITION_MIN_M, POSITION_MAX_M)
        error, location = _one_trial(rng, position, 0.0, index, leak_rate)
        if location.trusted:
            errors.append(abs(error))
    return _stats(errors)


def run_multi_frame(rng: random.Random, trials: int, frames: int,
                    leak_rate: float) -> dict:
    """完整链路：每轮 frames 帧 → 多帧一致性判定 → 位置误差与接受率。"""
    accepted_errors: list[float] = []
    accepted = 0
    for round_index in range(trials):
        position = rng.uniform(POSITION_MIN_M, POSITION_MAX_M)
        locations = []
        for frame in range(frames):
            _, location = _one_trial(
                rng, position, 0.0, round_index * 100 + frame, leak_rate
            )
            locations.append(location)
        stable = stable_location(locations)
        if stable is not None:
            accepted += 1
            accepted_errors.append(abs(stable.position_m - position))
    return {
        "rounds": trials,
        "frames_per_round": frames,
        "accepted": accepted,
        "accept_rate": round(accepted / trials, 4),
        "error": _stats(accepted_errors),
    }


def run_false_positive(rng: random.Random, trials: int, frames: int) -> dict:
    """无漏损（纯背景噪声）时，多帧一致性判定是否会被骗过。"""
    published = 0
    for round_index in range(trials):
        locations = []
        for frame in range(frames):
            _, location = _one_trial(
                rng, rng.uniform(POSITION_MIN_M, POSITION_MAX_M), 0.0,
                round_index * 100 + frame, 0.0,      # leak_rate=0 → 纯背景噪声
            )
            locations.append(location)
        if stable_location(locations) is not None:
            published += 1
    return {
        "rounds": trials,
        "published": published,
        "false_positive_rate": round(published / trials, 4),
    }


def run_speed_sensitivity(rng: random.Random, trials: int) -> list[dict]:
    """波速标定误差对定位的影响 —— 真实相关仪必须现场标定波速的原因。"""
    rows = []
    for speed_error in (-0.10, -0.05, -0.02, 0.0, 0.02, 0.05, 0.10):
        errors = []
        for index in range(trials):
            position = rng.uniform(POSITION_MIN_M, POSITION_MAX_M)
            error, location = _one_trial(rng, position, speed_error, index, 0.22)
            if location.trusted:
                errors.append(abs(error))
        stats = _stats(errors)
        rows.append({"speed_error_pct": round(speed_error * 100, 1), **stats})
    return rows


def render(args, single, multi, fp, speed) -> str:
    lines = ["=" * 76, "声学相关定位离线基准", "=" * 76]
    lines.append(
        f"管段 {ACOUSTIC_PIPE_BY_ZONE[ZONE_ID]}（{ZONE_ID} 分区）｜"
        f"传感器间距 {acoustic_sensor_positions_m(ZONE_ID)[1] - acoustic_sensor_positions_m(ZONE_ID)[0]:.1f} m｜"
        f"采样 {ACOUSTIC_FS_HZ} Hz｜波速 {ACOUSTIC_SPEED_MPS:.0f} m/s"
    )
    lines.append(f"漏点位置随机取 {POSITION_MIN_M:.0f}~{POSITION_MAX_M:.0f} m｜每轮 {args.frames} 帧")
    lines.append("")

    lines.append(f"{'单帧定位误差':<16}{'样本':>6}{'中位':>10}{'P90':>10}{'最大':>10}")
    lines.append(
        f"{'':<16}{single['n']:>6}{single['median']:>9.2f}m{single['p90']:>9.2f}m{single['max']:>9.2f}m"
    )
    lines.append("")

    lines.append(f"{'多帧判定后（实际发布口径）':<16}{'轮次':>6}{'接受':>6}{'接受率':>9}"
                 f"{'中位':>10}{'P90':>10}")
    lines.append(
        f"{'':<16}{multi['rounds']:>6}{multi['accepted']:>6}{multi['accept_rate'] * 100:>8.1f}%"
        f"{multi['error'].get('median', 0):>9.2f}m{multi['error'].get('p90', 0):>9.2f}m"
    )
    lines.append("")
    lines.append(
        f"无漏损对照：{fp['published']}/{fp['rounds']} 轮被误发布"
        f"（误报率 {fp['false_positive_rate'] * 100:.1f}%）"
    )
    lines.append("")
    lines.append("波速标定敏感性（定位侧假定波速与真实波速的偏差）：")
    lines.append(f"{'波速偏差':>10}{'中位误差':>12}{'P90 误差':>12}{'最大误差':>12}")
    for row in speed:
        lines.append(
            f"{row['speed_error_pct']:>9.1f}%{row.get('median', 0):>11.2f}m"
            f"{row.get('p90', 0):>11.2f}m{row.get('max', 0):>11.2f}m"
        )
    lines.append("")
    lines.append("⚠ 口径：这是「算法 vs 我们自己的传播模型」，不含真实管道的色散、多路径、")
    lines.append("  管材差异与接头反射 —— 那些才是现场精度的主要来源。数字用于方法对比，")
    lines.append("  不是对外宣称的现场精度。波速必须在现场标定。")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="声学相关定位离线基准")
    parser.add_argument("--trials", type=int, default=120, help="每种场景的轮次")
    parser.add_argument("--frames", type=int, default=6, help="每轮取几帧做一致性判定")
    parser.add_argument("--leak-rate", type=float, default=0.22, help="注入泄漏率")
    parser.add_argument("--seed", type=int, default=20260919)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    single = run_single_frame(rng, args.trials, args.leak_rate)
    multi = run_multi_frame(rng, args.trials, args.frames, args.leak_rate)
    fp = run_false_positive(rng, max(20, args.trials // 4), args.frames)
    speed = run_speed_sensitivity(rng, max(40, args.trials // 2))

    if args.json:
        print(json.dumps(
            {"singleFrame": single, "multiFrame": multi,
             "falsePositive": fp, "speedSensitivity": speed},
            ensure_ascii=False, indent=2,
        ))
    else:
        print(render(args, single, multi, fp, speed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
