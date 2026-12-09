"""声学相关定位：用两台噪声记录仪的波形互相关，把漏点定到米级。

## 原理

漏口产生的噪声沿管壁以固定波速 `c` 传播。同一条管段两端各布一台传感器，
漏点夹在中间，两台设备收到的是**同一个信号**，只是到达时刻差

    τ = (d₂ − d₁) / c

而已知 `d₁ + d₂ = L`（L 为两台传感器间距），两式联立：

    d₁ = (L − c·τ) / 2

`d₁` 就是漏点距上游传感器的距离，加上传感器的里程即得到**管段上的具体位置**。

## 为什么用 GCC-PHAT 而不是普通互相关

普通互相关的峰值受信号自相关与传感器频响差异影响，峰值容易糊。
GCC-PHAT 把互功率谱的**幅值归一化**、只保留相位：

    R(τ) = ∫ (X₂(f)·X₁*(f) / |X₂·X₁*|) · e^{j2πfτ} df

这样峰值更尖、对混响和频响差异更鲁棒，是声学定位的标准做法。

## 两个必须做对的地方（做错了症状很隐蔽）

1. **符号方向**：`irfft(X₁·conj(X₂))` 的峰值落在 **−τ** 而不是 +τ。
   搞反后 `d̂ = L − d`，误差恒等于 `|L − 2d|` —— 看起来像"精度不够"，
   实测中位误差恰好 ≈ L/2。所以这里用 `X₂·conj(X₁)`。
2. **必须线性相关**（补零到 ≥2N），不能用循环相关：
   延时副本的首尾会绕回来互相干扰，峰值被劈开。

## 可信度：单帧锐度不够，要靠多帧一致性

**实测教训**：先用了「主峰/次峰」比值作可信度门限，结果它区分不开。
拿两组对照各 40 次实测：

| 场景 | 主峰/次峰 | 峰值 z 分 |
|---|---|---|
| 有漏损（真相关） | 1.04 ~ 8.20 | 15.9 ~ 45.2 |
| 无漏损（两段独立噪声） | 1.06 ~ 3.96 | 7.2 ~ 29.6 |

两组**严重重叠** —— PHAT 白化本身就会把任意两段噪声的相关峰抬起来，
所以"峰够不够尖"根本不能回答"这是不是真漏损"。

**真正可靠的判据是跨帧一致性**：真漏损的漏点位置是固定的，
连续若干帧解出来的里程会稳定在同一个值附近；而噪声对应的相关峰每帧乱跳，
解出来的位置会散开几十米。所以这里：

- 单帧只输出原始估计与锐度（`localize_pair`）
- **对外发布的位置必须通过 `stable_location()`** ——
  要求连续 ≥3 帧的估计落在同一 ±5 m 窗口内，取中位数，离散度作为误差半径

宁可说"暂不可定位"，也不要给一个看起来很确定的错答案。
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# 相关峰的默认参数
DEFAULT_FS_HZ = 2000
DEFAULT_SPEED_MPS = 1200.0
# 主峰邻域（采样点）：排除这个范围内的次峰，避免把同一个峰的裙边当成"次峰"
PEAK_GUARD_SAMPLES = 20
# 单帧锐度的**参考**门限（不作为唯一判据，见模块头「可信度」一节）
MIN_PEAK_RATIO = 1.6

# 多帧一致性判据参数
STABLE_TOLERANCE_M = 5.0   # 认为"落在同一处"的位置容差
STABLE_MIN_FRAMES = 3      # 至少连续几帧一致才发布


@dataclass(slots=True)
class AcousticLocation:
    """一次声学相关定位的结果。"""

    pipe_no: str
    sensor_a: str
    sensor_b: str
    position_m: float          # 漏点距管段起点（IN 端）的里程
    distance_from_a_m: float   # 漏点距传感器 A 的距离
    delay_ms: float            # 估计出的到达时延（正 = B 滞后于 A）
    peak_ratio: float          # 相关峰锐度（主峰/次峰）
    confidence: float          # 0~1
    trusted: bool              # 锐度是否达标（False 时不要对外发布位置）
    evidence: str
    zone_id: int = 0
    collect_time: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "zoneId": self.zone_id,
            "collectTime": self.collect_time,
            "pipeNo": self.pipe_no,
            "sensorA": self.sensor_a,
            "sensorB": self.sensor_b,
            "positionM": round(self.position_m, 2),
            "distanceFromAM": round(self.distance_from_a_m, 2),
            "delayMs": round(self.delay_ms, 3),
            "peakRatio": round(self.peak_ratio, 2),
            "confidence": round(self.confidence, 3),
            "trusted": self.trusted,
            "evidence": self.evidence,
        }


def decode_waveform(raw: str | bytes) -> np.ndarray:
    """把 base64（或原始 bytes）解码成 int16 采样数组。"""
    if isinstance(raw, str):
        raw = base64.b64decode(raw)
    return np.frombuffer(raw, dtype="<i2").astype(np.float64)


def gcc_phat(x1: np.ndarray, x2: np.ndarray, fs: float) -> tuple[float, float]:
    """GCC-PHAT 时延估计。

    Returns:
        (lag_samples, peak_ratio)：x2 相对 x1 的滞后（采样点，带抛物线插值）
        以及相关峰锐度（主峰/次峰）。
    """
    if x1.size == 0 or x2.size == 0:
        return 0.0, 0.0

    n = 1 << int(math.ceil(math.log2(x1.size + x2.size)))  # 线性相关，补零到 ≥2N
    x1 = x1 - x1.mean()
    x2 = x2 - x2.mean()
    spec = np.fft.rfft(x2, n) * np.conj(np.fft.rfft(x1, n))
    spec /= np.abs(spec) + 1e-12                            # PHAT 白化
    corr = np.fft.irfft(spec, n)
    corr = np.concatenate((corr[-n // 2:], corr[:n // 2]))  # 移位到中心，负滞后在左

    idx = int(np.argmax(corr))
    peak = float(corr[idx])

    # 抛物线插值：把整数采样点的分辨率再细化，突破 c/(2·fs) 的量化地板
    if 0 < idx < corr.size - 1:
        y0, y1, y2 = float(corr[idx - 1]), peak, float(corr[idx + 1])
        denom = y0 - 2.0 * y1 + y2
        delta = 0.5 * (y0 - y2) / denom if abs(denom) > 1e-12 else 0.0
    else:
        delta = 0.0
    lag = (idx - n // 2) + delta

    # 锐度：主峰邻域之外的最大值作次峰
    lo = max(0, idx - PEAK_GUARD_SAMPLES)
    hi = min(corr.size, idx + PEAK_GUARD_SAMPLES + 1)
    masked = np.concatenate((corr[:lo], corr[hi:]))
    second = float(masked.max()) if masked.size else 0.0
    ratio = peak / second if second > 1e-12 else float("inf")
    return lag, ratio


def localize_pair(
    sensor_a: str,
    sensor_b: str,
    wave_a: str | bytes,
    wave_b: str | bytes,
    pipe_no: str,
    span_m: float,
    sensor_a_position_m: float,
    fs: float = DEFAULT_FS_HZ,
    speed_mps: float = DEFAULT_SPEED_MPS,
) -> AcousticLocation:
    """由一对传感器波形算出漏点在管段上的位置。

    Args:
        sensor_a/b: 设备号（仅用于输出）。
        wave_a/b:  两台设备的原始波形（base64 或 bytes，int16 小端）。
        pipe_no:   所属管段号。
        span_m:    两台传感器之间的距离 L。
        sensor_a_position_m: 传感器 A 距管段起点的里程。
        fs:        采样率。
        speed_mps: 漏损噪声沿管壁的传播速度（现场需标定）。
    """
    xa, xb = decode_waveform(wave_a), decode_waveform(wave_b)
    lag_samples, ratio = gcc_phat(xa, xb, fs)

    delay_s = lag_samples / fs
    distance_a = (span_m - speed_mps * delay_s) / 2.0
    position = sensor_a_position_m + distance_a

    # 单帧置信度只反映相关峰质量，**不能**单独用来判断"是不是真漏损"
    # （实测与纯噪声组严重重叠）。发布决定交给 stable_location()。
    confidence = 1.0 / (1.0 + math.exp(-(ratio - MIN_PEAK_RATIO) / 0.8))
    # 帧级可信 = 几何自洽：解出的位置必须落在两台传感器之间
    trusted = 0.0 <= distance_a <= span_m

    if not trusted:
        evidence = (
            f"解出的位置落在传感器区间之外（距上游 {distance_a:.1f} m，"
            f"区间 [0, {span_m:.1f}]），该帧不可用"
        )
    else:
        evidence = (
            f"双传感器互相关，时延 {delay_s * 1000:.2f} ms，主峰/次峰 {ratio:.2f}"
        )

    return AcousticLocation(
        pipe_no=pipe_no,
        sensor_a=sensor_a,
        sensor_b=sensor_b,
        position_m=position,
        distance_from_a_m=distance_a,
        delay_ms=delay_s * 1000.0,
        peak_ratio=ratio,
        confidence=confidence,
        trusted=trusted,
        evidence=evidence,
    )


def stable_location(
    locations: list[AcousticLocation],
    tolerance_m: float = STABLE_TOLERANCE_M,
    min_frames: int = STABLE_MIN_FRAMES,
) -> AcousticLocation | None:
    """把连续多帧的估计压成一个**可发布**的位置，不一致就不发布。

    判据：真漏损的漏点位置是固定的，连续帧解出来的里程会聚在同一个值附近；
    噪声对应的相关峰每帧乱跳，解出来的位置会散开几十米。

    做法：按管段分组，在位置轴上滑一个 ±tolerance 的窗口，取落入帧数最多的
    那个窗口；帧数达到 min_frames 才发布，位置取窗口内中位数，
    误差半径取窗口内 MAD 与传感器分辨率的较大者。
    """
    usable = [loc for loc in locations if loc.trusted]
    if not usable:
        return None

    by_pipe: dict[str, list[AcousticLocation]] = {}
    for loc in usable:
        by_pipe.setdefault(loc.pipe_no, []).append(loc)

    best: tuple[int, list[AcousticLocation]] | None = None
    for group in by_pipe.values():
        if len(group) < min_frames:
            continue
        ordered = sorted(group, key=lambda item: item.position_m)
        for index in range(len(ordered)):
            window = [
                item for item in ordered
                if abs(item.position_m - ordered[index].position_m) <= tolerance_m
            ]
            if best is None or len(window) > best[0]:
                best = (len(window), window)

    if best is None or best[0] < min_frames:
        return None

    window = best[1]
    positions = sorted(item.position_m for item in window)
    median_pos = positions[len(positions) // 2]
    spread = max(abs(value - median_pos) for value in positions)

    anchor = max(window, key=lambda item: item.peak_ratio)
    confidence = min(0.98, 0.5 + 0.1 * len(window)) * (
        1.0 - min(0.4, spread / max(tolerance_m, 1e-6) * 0.4)
    )

    return AcousticLocation(
        pipe_no=anchor.pipe_no,
        sensor_a=anchor.sensor_a,
        sensor_b=anchor.sensor_b,
        position_m=median_pos,
        distance_from_a_m=median_pos - (anchor.position_m - anchor.distance_from_a_m),
        delay_ms=anchor.delay_ms,
        peak_ratio=anchor.peak_ratio,
        confidence=confidence,
        trusted=True,
        evidence=(
            f"双传感器互相关，连续 {len(window)} 帧一致（±{spread:.2f} m），"
            f"管段 {anchor.pipe_no} 里程 {median_pos:.1f} m，"
            f"时延 {anchor.delay_ms:+.2f} ms"
        ),
        zone_id=anchor.zone_id,
        collect_time=anchor.collect_time,
    )


# ══════════════════════════════════════════════════════════════════
# 数据源：读取模拟器写出的声学帧留痕
# ══════════════════════════════════════════════════════════════════
DEFAULT_FRAMES_PATH = (
    Path(__file__).resolve().parent.parent.parent / "local-runtime" / "acoustic-frames.jsonl"
)


def read_frames(path: Path) -> list[dict]:
    if not path.exists():
        return []
    frames = []
    with path.open(encoding="utf-8") as source:
        for line in source:
            line = line.strip()
            if not line:
                continue
            try:
                frames.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return frames


def localize_frames(frames: list[dict], latest_only: bool = True) -> list[AcousticLocation]:
    """把声学帧留痕转成定位结果。默认只取每分区最新一帧。"""
    if latest_only:
        newest: dict[int, dict] = {}
        for frame in frames:
            zone = int(frame.get("zoneId", 0))
            if zone not in newest or frame.get("at", "") >= newest[zone].get("at", ""):
                newest[zone] = frame
        frames = list(newest.values())

    results: list[AcousticLocation] = []
    for frame in frames:
        try:
            location = localize_pair(
                sensor_a=str(frame["sensorA"]),
                sensor_b=str(frame["sensorB"]),
                wave_a=frame["waveA"],
                wave_b=frame["waveB"],
                pipe_no=str(frame.get("pipeNo", "")),
                span_m=float(frame["spanM"]),
                sensor_a_position_m=float(frame["posAM"]),
                fs=float(frame.get("fs", DEFAULT_FS_HZ)),
                speed_mps=float(frame.get("speedMps", DEFAULT_SPEED_MPS)),
            )
        except (KeyError, ValueError, TypeError):
            continue
        location.zone_id = int(frame.get("zoneId", 0))
        location.collect_time = str(frame.get("at", ""))
        results.append(location)
    return results


# ══════════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════════
def _load_ground_truth(path: Path) -> dict[int, list[dict]]:
    """按分区收集注入真值记录（可能一条都不止）。

    ⚠ 不能按 zoneId 建单值字典：真值是在**泄漏率变化时**才写一条，
    一个分区整轮会有多条。按单值字典存只剩最后一条，误差就全对错了。
    正确做法是按时间取「该帧时刻之前最近的一条」。
    """
    truth: dict[int, list[dict]] = {}
    if not path.exists():
        return truth
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if float(record.get("leakRate", 0.0)) > 0.0:
            truth.setdefault(int(record["zoneId"]), []).append(record)
    for records in truth.values():
        records.sort(key=lambda item: str(item.get("at", "")))
    return truth


def _truth_at(truth: dict[int, list[dict]], zone_id: int, moment: str) -> dict | None:
    """取该分区在 moment 之前最近的一条真值（moment 为空则取最后一条）。"""
    records = truth.get(zone_id)
    if not records:
        return None
    if not moment:
        return records[-1]
    chosen = None
    for record in records:
        if str(record.get("at", "")) <= moment:
            chosen = record
        else:
            break
    return chosen or records[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="声学相关定位（离线留痕模式）")
    parser.add_argument("--frames", type=Path, default=DEFAULT_FRAMES_PATH)
    parser.add_argument("--ground-truth", type=Path, default=None)
    parser.add_argument("--all-frames", action="store_true", help="不只看最新一帧")
    args = parser.parse_args()

    frames = read_frames(args.frames)
    if not frames:
        print(f"未找到声学帧留痕：{args.frames}", file=sys.stderr)
        print("先跑 start-algorithm-demo.ps1 或直接运行 IOT-Simulate/iot_sim.py 并注入泄漏。",
              file=sys.stderr)
        return 1

    truth_path = args.ground_truth or (args.frames.parent / "ground-truth.jsonl")
    truth = _load_ground_truth(truth_path)

    results = localize_frames(frames, latest_only=not args.all_frames)
    print("=" * 74)
    print("声学相关定位结果")
    print("=" * 74)

    errors: list[float] = []
    for loc in results:
        real = _truth_at(truth, loc.zone_id, loc.collect_time)

        line = (f"  管段 {loc.pipe_no}  {loc.sensor_a} ←→ {loc.sensor_b}   [{loc.collect_time}]\n"
                f"    时延 {loc.delay_ms:+.2f} ms   距上游 {loc.distance_from_a_m:.2f} m   "
                f"里程 {loc.position_m:.2f} m   锐度 {loc.peak_ratio:.2f}   "
                f"置信度 {loc.confidence:.2f}   {'可信' if loc.trusted else '★不可信'}")
        if real and real.get("leakPosM") is not None:
            err = loc.position_m - float(real["leakPosM"])
            line += f"\n    真值 {float(real['leakPosM']):.2f} m   →   **误差 {err:+.2f} m**"
            if loc.trusted:
                errors.append(abs(err))
        print(line)

    if errors:
        errors.sort()
        print()
        print(f"  可信样本 {len(errors)} 条：中位误差 {errors[len(errors) // 2]:.2f} m，"
              f"最大 {errors[-1]:.2f} m")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
