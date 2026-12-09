"""漏损声学波形仿真：为「声学相关仪」生成带传播时延的双传感器波形。

## 为什么需要这个模块

原实现的噪声设备只上报 `noiseFreq / noiseDb`，`rawBinary` 是 16 字节随机数 ——
**没有波形就做不了互相关**，所以 Java 侧的"声波漏点定位"只能退化成
「返回噪声仪自身坐标 + 一个固定误差半径」。

互相关定位要求：**同一条管段的两端各一台传感器**，漏点夹在中间。
两台设备收到的是**同一个信号**，只是到达时刻差 `τ = (d₂ − d₁) / c`。
由 τ 反解出漏点位置：

    d₁ = (L − c·τ) / 2      L = 两台传感器间距，c = 波速

## 两个实现要点

1. **纯 Python，不依赖 numpy** —— IOT-Simulate 的 venv 里没有 numpy。
   用正弦叠加直接合成带限信号，不需要 FFT，且更贴合漏损噪声的窄带特性。
2. **同一帧的基准信号必须一致** —— 两台传感器跑在各自线程里，
   如果各自随机生成，波形根本对不上，相关峰就是噪声。
   所以用 `(zone_id, frame_idx)` 做键做进程内缓存：先到的生成，后到的复用。
"""

from __future__ import annotations

import base64
import math
import random
import threading
import time
from array import array

from sim_config import (
    ACOUSTIC_BAND_HIGH_HZ,
    ACOUSTIC_BAND_LOW_HZ,
    ACOUSTIC_BG_DB,
    ACOUSTIC_FRAME_SEC,
    ACOUSTIC_FS_HZ,
    ACOUSTIC_LEAK_DB_BASE,
    ACOUSTIC_LEAK_DB_GAIN,
    ACOUSTIC_PIPE_BY_ZONE,
    ACOUSTIC_PIPE_LENGTH_M,
    ACOUSTIC_SENSOR_INSET_M,
    ACOUSTIC_SENSOR_PAIR,
    ACOUSTIC_SPEED_MPS,
    NOISE_DB_MAX,
    NOISE_DB_MIN,
    NOISE_FREQ_MAX,
    NOISE_FREQ_MIN,
    PUBLISH_INTERVAL_SEC,
    SIM_LEAK_POS_M,
    SIM_LEAK_POS_MAX_M,
    SIM_LEAK_POS_MIN_M,
    acoustic_sensor_positions_m,
)

# ── 漏点位置（本轮演示固定，写进真值供回测对比） ────────────────
_leak_pos_lock = threading.Lock()
_leak_pos_by_zone: dict[int, float] = {}


def resolve_leak_position_m(zone_id: int) -> float:
    """返回该分区本轮的漏点里程（距管段起点 IN 端的米数）。

    可用 `SWN_SIM_LEAK_POS_M` 固定成某个值（便于复现与答辩演示），
    不设则在 [MIN, MAX] 内随机取一次并固定整轮。
    """
    with _leak_pos_lock:
        cached = _leak_pos_by_zone.get(zone_id)
        if cached is not None:
            return cached
        if SIM_LEAK_POS_M:
            pos = float(SIM_LEAK_POS_M)
        else:
            pos = random.uniform(SIM_LEAK_POS_MIN_M, SIM_LEAK_POS_MAX_M)
        _leak_pos_by_zone[zone_id] = pos
        return pos


def reset_leak_positions() -> None:
    """仅供测试：清空已固定的漏点位置。"""
    with _leak_pos_lock:
        _leak_pos_by_zone.clear()


def _leak_on_covered_pipe(zone_id: int) -> bool:
    """本轮的漏损是否落在该分区声学相关仪覆盖的那条管段上。

    漏在别的管段时，相关仪收不到同一个传播信号，互相关就没有意义 ——
    这种情况下必须出背景噪声，否则会解出一个**看起来合理但完全错误**的位置。
    """
    import demo_network

    covered = ACOUSTIC_PIPE_BY_ZONE.get(zone_id)
    return bool(covered) and demo_network.leak_pipe_for_zone(zone_id) == covered


# ── 带限信号合成 ────────────────────────────────────────────────
_COMPONENTS = 24


def _band_limited(rng: random.Random, n: int, fs: int, low: float, high: float) -> list[float]:
    """正弦叠加合成 300~800 Hz 带限噪声。

    用固定数量的随机频率分量而不是白噪声滤波：不需要 FFT（venv 无 numpy），
    且漏损噪声本身就有明显的窄带谱结构，这样更贴近真实。
    """
    freqs = [rng.uniform(low, high) for _ in range(_COMPONENTS)]
    phases = [rng.uniform(0.0, 2.0 * math.pi) for _ in range(_COMPONENTS)]
    # 幅度按 1/√f 衰减：漏损噪声低频段能量更高
    amps = [1.0 / math.sqrt(f) for f in freqs]
    norm = sum(amps) or 1.0
    amps = [a / norm for a in amps]

    two_pi = 2.0 * math.pi
    dt = 1.0 / fs
    samples = [0.0] * n
    for i in range(n):
        t = i * dt
        total = 0.0
        for f, p, a in zip(freqs, phases, amps):
            total += a * math.sin(two_pi * f * t + p)
        samples[i] = total
    return samples


# ── 帧缓存：保证同帧内两台传感器拿到同一个基准信号 ──────────────
_frame_cache: dict[tuple[int, int], list[float]] = {}
_frame_cache_lock = threading.Lock()
_FRAME_CACHE_KEEP = 8


def _base_frame(zone_id: int, frame_idx: int) -> list[float]:
    """取得 (分区, 帧号) 对应的基准漏损信号；同帧复用，保证可相关。"""
    key = (zone_id, frame_idx)
    with _frame_cache_lock:
        cached = _frame_cache.get(key)
        if cached is not None:
            return cached

        # 种子由 (分区, 帧号) 决定 → 同一帧两台设备必然生成同一信号
        rng = random.Random(f"acoustic-{zone_id}-{frame_idx}")
        n = int(ACOUSTIC_FS_HZ * ACOUSTIC_FRAME_SEC)
        samples = _band_limited(rng, n, ACOUSTIC_FS_HZ,
                                ACOUSTIC_BAND_LOW_HZ, ACOUSTIC_BAND_HIGH_HZ)

        if len(_frame_cache) > _FRAME_CACHE_KEEP:
            for stale in sorted(_frame_cache)[:-_FRAME_CACHE_KEEP]:
                _frame_cache.pop(stale, None)
        _frame_cache[key] = samples
        return samples


def _to_int16(samples: list[float]) -> bytes:
    """归一化到 int16 满量程并转小端字节流（Java 侧按 byte[] 存 bytea）。"""
    peak = max((abs(v) for v in samples), default=0.0) or 1.0
    scale = 32767.0 * 0.9 / peak
    buf = array("h", (max(-32768, min(32767, int(v * scale))) for v in samples))
    return buf.tobytes()


def _shift(samples: list[float], shift_samples: int) -> list[float]:
    """线性延时（不是循环移位）。

    循环移位会让首尾绕回来，与接收端的补零线性相关不匹配，峰值被劈开 ——
    与 `acoustic_localizer` 里那条"必须线性相关"的约束是同一件事。
    """
    n = len(samples)
    out = [0.0] * n
    if shift_samples >= 0:
        out[shift_samples:] = samples[: n - shift_samples]
    else:
        out[: n + shift_samples] = samples[-shift_samples:]
    return out


def _add_noise(samples: list[float], rng: random.Random, amplitude: float) -> list[float]:
    if amplitude <= 0.0:
        return samples
    return [v + rng.gauss(0.0, amplitude) for v in samples]


def build_noise_frame(
    device_id: str,
    zone_id: int,
    injected_rate: float,
    now: float | None = None,
) -> tuple[float, float, bytes]:
    """生成一台噪声设备本帧的 (频率, 分贝, 原始波形字节)。

    - 设备属于某分区的声学相关仪对（N1/N2）且该分区有注入漏损时：
      生成**带传播时延与距离衰减**的真实波形，两台设备的波形可互相关。
    - 其余情况（含未成对的 `-NO`）：只出背景噪声，不携带漏损信息。
    """
    rng = random.Random()
    n = int(ACOUSTIC_FS_HZ * ACOUSTIC_FRAME_SEC)

    freq = _clamp(rng.uniform(80.0, 350.0), NOISE_FREQ_MIN, NOISE_FREQ_MAX)

    pair = ACOUSTIC_SENSOR_PAIR.get(zone_id)
    is_correlator = bool(pair) and device_id in pair
    # 相关仪只对**它覆盖的那条管段**上的漏损有响应；
    # 漏在别的管段时两台设备收不到同一个信号，只能出背景噪声。
    on_covered_pipe = _leak_on_covered_pipe(zone_id)

    if injected_rate <= 0.01 or not is_correlator or not on_covered_pipe:
        # 无漏损（或该设备不参与相关定位）→ 纯背景噪声，低于 42 dB 阈值
        db = _clamp(rng.uniform(*ACOUSTIC_BG_DB), NOISE_DB_MIN, NOISE_DB_MAX)
        background = [rng.gauss(0.0, 1.0) for _ in range(n)]
        return round(freq, 1), round(db, 1), _to_int16(background)

    # ── 有漏损：按漏点位置算传播时延 ──
    positions = acoustic_sensor_positions_m(zone_id)
    assert positions is not None
    pos_a, pos_b = positions
    leak_pos = resolve_leak_position_m(zone_id)

    d_a = abs(leak_pos - pos_a)
    d_b = abs(leak_pos - pos_b)
    delay_s = (d_b - d_a) / ACOUSTIC_SPEED_MPS      # >0 表示 B 滞后于 A

    frame_idx = int((now if now is not None else time.time()) // PUBLISH_INTERVAL_SEC)
    base = _base_frame(zone_id, frame_idx)

    # 距离衰减：用 1/(d+d0) 而不是 1/d，避免漏点贴着传感器时幅度爆掉
    d0 = 5.0
    gain = 1.0 / (d_a + d0) if device_id == pair[0] else 1.0 / (d_b + d0)
    gain = gain * (ACOUSTIC_PIPE_LENGTH_M + d0)   # 归一化到 1 附近

    # ⚠ 时延只能加在**其中一台**上：上游传感器 A 作为时间基准（位移 0），
    # 下游传感器 B 相对 A 滞后 τ。若两台都按同一个 delay_s 位移，
    # 相对时延恒为 0，互相关永远落在 lag=0（定位结果固定在管段中点）。
    shift_samples = 0 if device_id == pair[0] else int(round(delay_s * ACOUSTIC_FS_HZ))
    shifted = _shift(base, shift_samples)
    # 传感器自噪声：信噪比取 10 dB 量级，贴近现场实际
    signal_rms = math.sqrt(sum(v * v for v in shifted) / max(1, len(shifted))) or 1.0
    sensor_noise = signal_rms * gain * 0.3
    waveform = _add_noise([v * gain for v in shifted], rng, sensor_noise)

    # 声压级：随注入泄漏率升高，近端比远端略高
    distance_penalty = min(12.0, abs(d_a - d_b) / max(1.0, ACOUSTIC_PIPE_LENGTH_M) * 12.0)
    db = ACOUSTIC_LEAK_DB_BASE + injected_rate * ACOUSTIC_LEAK_DB_GAIN
    db += rng.uniform(-2.0, 2.0) + (distance_penalty if device_id == pair[0] else -distance_penalty)
    db = round(_clamp(db, NOISE_DB_MIN, NOISE_DB_MAX), 1)

    return round(freq, 1), db, _to_int16(waveform)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def encode_waveform(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def describe_layout() -> str:
    """打印布点，供启动日志与排查使用。"""
    lines = ["声学相关定位布点："]
    for zone_id, pipe in sorted(ACOUSTIC_PIPE_BY_ZONE.items()):
        pair = ACOUSTIC_SENSOR_PAIR.get(zone_id)
        positions = acoustic_sensor_positions_m(zone_id)
        if not pair or not positions:
            continue
        lines.append(
            f"  分区{zone_id} 管段 {pipe}：{pair[0]} @ {positions[0]:.1f} m  "
            f"←→  {pair[1]} @ {positions[1]:.1f} m   （有效跨度 "
            f"{positions[1] - positions[0]:.1f} m，波速 {ACOUSTIC_SPEED_MPS:.0f} m/s，"
            f"传感器距两端各内缩 {ACOUSTIC_SENSOR_INSET_M:.0f} m）"
        )
    return "\n".join(lines)
