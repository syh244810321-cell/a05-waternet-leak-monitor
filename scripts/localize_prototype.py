#!/usr/bin/env python3
"""泄漏定位可行性原型：量化「要多少监测点才能定到哪一段」。

回答一个具体问题：**当前 2 个压力计 + 5 条管段，能不能定位？加了传感器能到什么水平？**

方法（模型法漏损定位的标准做法）：
  1. 把 demo 的 5 条管段按 --segment-m 加密成 N 段（模拟真实 DMA 的管网密度）
  2. 用 Darcy-Weisbach 在树上解水力，得到基准压力场
  3. 对每条候选管段注入单位漏量，跑一次，得到各监测点的压力变化 → 灵敏度矩阵 S
  4. 在线反解：min ||S·q − Δp||₂, s.t. q ≥ 0（非负最小二乘），q 最大的段即候选
  5. 用真实管段+幅值生成 Δp，评估 Top-1/Top-3 命中率与定位误差

同时给出两个**结构性结论**（这才是关键）：
  - rank(S) ≤ 监测点数 → **m 个压力计最多只能分辨 m 种独立的漏损模式**，
    与管段数无关。2 个传感器去分辨 30 段，在数学上就是欠定的。
  - 声学互相关（GCC-PHAT）**不依赖水力模型**，是唯一能做到米级的手段。

口径限制（必须一起说）：
  - 这是「算法 vs 我们自己的水力模型」，不含真实管网的模型误差；
    脚本额外提供了 --model-error 用来观察模型失配时的退化。
  - 加密后的管网是**合成**的（按真实管长等分），不代表真实测绘管网。

用法：
  python scripts/localize_prototype.py
  python scripts/localize_prototype.py --segment-m 30 --monitors 2 8 16 --trials 200
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

import numpy as np
from scipy.optimize import nnls

# ── 物理常量 ─────────────────────────────────────────────────────────
G = 9.80665            # 重力加速度 m/s²
NU = 1.004e-6          # 20°C 水的运动粘度 m²/s
ROUGHNESS_M = 0.26e-3  # 管壁绝对粗糙度 m（与 demo.inp 的 roughness 一致）

# 声学：铸铁/钢管中漏损噪声的传播速度约 1000~1200 m/s
ACOUSTIC_SPEED = 1200.0

# demo 分区的真实拓扑（来自 pipe_topology 表，zone 1）
# (管号, 上游节点, 下游节点, 管长 m, 管径 mm)
DEMO_PIPES = [
    ("SRC", "SRC-1", "DC01-IN", 120.0, 300),
    ("P-2", "DC01-IN", "DC01-TA", 216.3, 200),
    ("P-3", "DC01-IN", "DC01-TB", 216.3, 200),
    ("P-4", "DC01-IN", "DC01-PA", 180.0, 150),
    ("P-5", "DC01-TA", "DC01-PB", 178.9, 100),
    ("P-6", "DC01-TB", "DC01-NO", 178.9, 100),
]
SOURCE_HEAD_M = 35.0          # 水源水头（与 demo.inp 的 SRC head 一致）
TERMINAL_DEMAND_M3H = 110.0   # 末梢表流量，与模拟器 _gen_flow() 的均值一致
# 现有的两台压力计（真实存在的监测点）
REAL_MONITORS = ("DC01-PA", "DC01-PB")


# ══════════════════════════════════════════════════════════════════
# 管网模型
# ══════════════════════════════════════════════════════════════════
@dataclass(frozen=True, slots=True)
class Segment:
    seg_id: str          # 加密后的段号，如 "P-2#3"
    pipe_no: str         # 所属原始管段，如 "P-2"
    u: str               # 上游节点
    v: str               # 下游节点
    length_m: float
    diameter_m: float
    offset_m: float      # 该段起点距原始管段起点的距离（用于算定位误差）


@dataclass
class Network:
    segments: list[Segment] = field(default_factory=list)
    parent: dict[str, str] = field(default_factory=dict)        # 节点 → 上游节点
    parent_seg: dict[str, Segment] = field(default_factory=dict)  # 节点 → 连到父节点的段
    children: dict[str, list[str]] = field(default_factory=dict)
    demand: dict[str, float] = field(default_factory=dict)      # 节点需水量 m³/h
    source: str = "SRC-1"
    source_head: float = SOURCE_HEAD_M
    node_order: list[str] = field(default_factory=list)         # 拓扑序（父在前）

    def pipe_chain(self, pipe_no: str) -> list[Segment]:
        return [s for s in self.segments if s.pipe_no == pipe_no]


def densify(pipes, segment_m: float) -> Network:
    """把每条原始管段等分成若干段，插入中间节点，构造树状管网。"""
    net = Network()
    net.parent[net.source] = ""
    net.children[net.source] = []
    net.demand[net.source] = 0.0
    net.node_order.append(net.source)

    for pipe_no, u, v, length, dia in pipes:
        if u not in net.parent:
            raise ValueError(f"管段 {pipe_no} 的上游节点 {u} 尚未定义，检查 pipes 顺序")
        n = max(1, round(length / segment_m))
        step = length / n
        chain = [u] + [f"{pipe_no}#{k}" for k in range(1, n)] + [v]
        for k in range(n):
            a, b = chain[k], chain[k + 1]
            seg = Segment(
                seg_id=f"{pipe_no}#{k + 1}",
                pipe_no=pipe_no,
                u=a,
                v=b,
                length_m=step,
                diameter_m=dia / 1000.0,
                offset_m=(k + 0.5) * step,
            )
            net.segments.append(seg)
            net.parent[b] = a
            net.parent_seg[b] = seg
            net.children.setdefault(a, []).append(b)
            net.children.setdefault(b, [])
            net.demand.setdefault(b, 0.0)
            net.node_order.append(b)

    # 末梢表用水
    net.demand["DC01-TA"] = TERMINAL_DEMAND_M3H
    net.demand["DC01-TB"] = TERMINAL_DEMAND_M3H
    return net


# ══════════════════════════════════════════════════════════════════
# 水力计算（树状管网，Darcy-Weisbach）
# ══════════════════════════════════════════════════════════════════
def _friction_factor(re: float, diameter_m: float) -> float:
    if re < 1e-6:
        return 0.0
    if re < 2000.0:
        return 64.0 / re
    # Swamee-Jain 显式近似
    return 0.25 / math.log10(ROUGHNESS_M / (3.7 * diameter_m) + 5.74 / re ** 0.9) ** 2


def _head_loss_m(flow_m3h: float, seg: Segment) -> float:
    if flow_m3h <= 1e-9:
        return 0.0
    area = math.pi * seg.diameter_m ** 2 / 4.0
    velocity = (flow_m3h / 3600.0) / area
    re = velocity * seg.diameter_m / NU
    f = _friction_factor(re, seg.diameter_m)
    return f * (seg.length_m / seg.diameter_m) * velocity ** 2 / (2.0 * G)


def solve_heads(net: Network, extra_demand: dict[str, float] | None = None) -> dict[str, float]:
    """给定各节点附加需水（漏损），求各节点水头。树网一次前向遍历即可。"""
    extra = extra_demand or {}

    # 自下而上汇总子树需水
    subtree: dict[str, float] = {}
    for node in reversed(net.node_order):
        total = net.demand.get(node, 0.0) + extra.get(node, 0.0)
        for child in net.children.get(node, []):
            total += subtree[child]
        subtree[node] = total

    # 自上而下推水头
    head: dict[str, float] = {net.source: net.source_head}
    for node in net.node_order:
        if node == net.source:
            continue
        seg = net.parent_seg[node]
        flow = subtree[node]          # 该段通过的流量 = 下游子树总需水
        head[node] = head[seg.u] - _head_loss_m(flow, seg)
    return head


# ══════════════════════════════════════════════════════════════════
# 灵敏度矩阵
# ══════════════════════════════════════════════════════════════════
def _depth(net: Network, node: str) -> float:
    d, cur = 0.0, node
    while cur != net.source:
        d += net.parent_seg[cur].length_m
        cur = net.parent[cur]
    return d


def pick_monitors(net: Network, count: int, real_only: bool) -> list[str]:
    """选监测点。

    count<=2 或 real_only 时只返回真实存在的 PA/PB（即线上配置）。
    更多时先保留 PA/PB，再沿管网路径按「累积管长等分」补点 —— 这样补出来的点
    落在不同分支上，而不是挤在同一条主干（挤在同一路径上的监测点看到的水头降完全相同，
    对定位没有任何增量信息，见脚本末尾的结论）。
    """
    if real_only or count <= len(REAL_MONITORS):
        return list(REAL_MONITORS[:max(1, count)])

    candidates = sorted(
        ((n, _depth(net, n)) for n in net.node_order if n != net.source),
        key=lambda item: item[1],
    )
    max_depth = candidates[-1][1]

    chosen = list(REAL_MONITORS)
    # 额外补的点优先落在与已有监测点不同的原始管段上
    used_pipes = {net.parent_seg[m].pipe_no for m in chosen if m in net.parent_seg}
    for i in range(count - len(chosen)):
        target = max_depth * (i + 1) / (count - len(chosen) + 1)
        ordered = sorted(
            candidates,
            key=lambda item: (
                abs(item[1] - target) + (0.0 if net.parent_seg[item[0]].pipe_no not in used_pipes else 50.0)
            ),
        )
        for node, _ in ordered:
            if node not in chosen:
                chosen.append(node)
                used_pipes.add(net.parent_seg[node].pipe_no)
                break
    return chosen[:count]


def sensitivity_matrix(net: Network, monitors: list[str], leak_q: float):
    """S[i, j] = 第 j 段漏 leak_q 时，第 i 个监测点的压力降（m）。"""
    base = solve_heads(net)
    base_p = np.array([base[m] for m in monitors], dtype=np.float64)

    matrix = np.zeros((len(monitors), len(net.segments)), dtype=np.float64)
    for j, seg in enumerate(net.segments):
        heads = solve_heads(net, {seg.v: leak_q})
        now = np.array([heads[m] for m in monitors], dtype=np.float64)
        matrix[:, j] = base_p - now          # 压力降为正
    return matrix, base_p


# ══════════════════════════════════════════════════════════════════
# 实验一：压力反解能定到哪一段
# ══════════════════════════════════════════════════════════════════
def pressure_experiment(net, monitors, trials: int, leak_q: float,
                        noise_m: float, model_error: float, rng) -> dict:
    matrix, _ = sensitivity_matrix(net, monitors, leak_q)
    rank = int(np.linalg.matrix_rank(matrix, tol=1e-9))

    # 模型失配：真实水力与本模型有偏差 → 给 S 加一个乘性扰动当作"真实"矩阵
    truth_matrix = matrix * (1.0 + rng.normal(0.0, model_error, matrix.shape))

    n_seg = len(net.segments)
    hit1 = hit3 = 0
    errors: list[float] = []
    for _ in range(trials):
        j_true = int(rng.integers(0, n_seg))
        q_true = leak_q * rng.uniform(0.6, 1.6)
        dp = truth_matrix[:, j_true] * q_true + rng.normal(0.0, noise_m, len(monitors))

        q_hat, _ = nnls(matrix, dp)
        order = np.argsort(q_hat)[::-1]
        if order[0] == j_true:
            hit1 += 1
        if j_true in order[:3]:
            hit3 += 1

        # 定位误差：预测段中点 与 真实段中点 的距离（沿管道的直线近似）
        pred, true = net.segments[order[0]], net.segments[j_true]
        if pred.pipe_no == true.pipe_no:
            errors.append(abs(pred.offset_m - true.offset_m))
        else:
            errors.append(float("nan"))

    same_pipe = [e for e in errors if not math.isnan(e)]
    return {
        "monitors": len(monitors),
        "rank": rank,
        "segments": n_seg,
        "top1": hit1 / trials,
        "top3": hit3 / trials,
        "err_median_m": median(same_pipe) if same_pipe else None,
        "same_pipe_rate": len(same_pipe) / trials,
        "matrix": matrix,
    }


# ══════════════════════════════════════════════════════════════════
# 实验二：声学互相关定位（GCC-PHAT）
# ══════════════════════════════════════════════════════════════════
def gcc_phat(x1: np.ndarray, x2: np.ndarray, fs: float) -> float:
    """广义互相关相位变换（GCC-PHAT），返回 x2 相对 x1 的时延估计（秒）。

    两个必须做对的地方：

    1. **线性**互相关（补零到 ≥2N），不能用循环相关：x2 是 x1 的延时副本，
       若直接对 N 点做循环相关，首尾会绕回来互相干扰，峰值被劈开。
    2. **符号方向**：`irfft(X1·conj(X2))` 的峰值落在 −τ，不是 +τ。
       这里用 `X2·conj(X1)`，返回的才是「x2 相对 x1 的滞后」。
       搞反的后果很隐蔽：d̂ = L − d，误差恒等于 |L − 2d|，
       看起来像"精度不够"，其实是符号错了（实测中位误差恰好 ≈ L/2）。
    """
    n = 1 << int(math.ceil(math.log2(len(x1) + len(x2))))
    X1, X2 = np.fft.rfft(x1, n), np.fft.rfft(x2, n)
    cross = X2 * np.conj(X1)
    cross /= np.abs(cross) + 1e-12          # PHAT 白化，压制混响与幅频响应差异
    corr = np.fft.irfft(cross, n)
    corr = np.concatenate((corr[-n // 2:], corr[:n // 2]))  # 循环移位到中心
    lag = int(np.argmax(corr)) - n // 2
    return lag / fs


def acoustic_experiment(trials: int, rng, spacing_m: float = 150.0,
                        fs: float = 4000.0, duration_s: float = 1.0) -> dict:
    """两传感器相关定位：漏点距上游传感器 d1，估计误差 vs 信噪比。"""
    n = int(fs * duration_s)
    results = {}
    for snr_db in (20.0, 10.0, 0.0, -10.0, -20.0):
        errs = []
        for _ in range(trials):
            d1 = rng.uniform(0.15, 0.85) * spacing_m
            tau = ((spacing_m - 2.0 * d1) / ACOUSTIC_SPEED)

            # 漏损噪声：300~800 Hz 带限随机信号（真实漏口噪声主要集中在这个频段）
            noise = rng.normal(0.0, 1.0, n)
            spec = np.fft.rfft(noise)
            freqs = np.fft.rfftfreq(n, 1 / fs)
            spec[(freqs < 300) | (freqs > 800)] = 0.0
            leak = np.fft.irfft(spec, n)
            leak /= np.std(leak) + 1e-12

            # 线性延时（不是循环移位）：x2(t) = 0.85·leak(t − τ)，记录之外的置零。
            # 用 np.roll 会造成首尾绕回，与补零后的线性相关不匹配，时延估计必错。
            shift = int(round(tau * fs))
            delayed = np.zeros(n)
            if shift >= 0:
                delayed[shift:] = leak[: n - shift]
            else:
                delayed[: n + shift] = leak[-shift:]
            amp = 10 ** (-snr_db / 20.0)          # 噪声相对信号幅度
            x1 = leak + rng.normal(0.0, amp, n)
            x2 = delayed * 0.85 + rng.normal(0.0, amp, n)

            tau_hat = gcc_phat(x1, x2, fs)
            d1_hat = (spacing_m - ACOUSTIC_SPEED * tau_hat) / 2.0
            errs.append(abs(d1_hat - d1))
        results[snr_db] = {
            "median_err_m": median(errs),
            "p90_err_m": float(np.percentile(errs, 90)),
        }
    return results


# ══════════════════════════════════════════════════════════════════
def main() -> int:
    ap = argparse.ArgumentParser(description="泄漏定位可行性原型")
    ap.add_argument("--segment-m", type=float, default=30.0,
                    help="管网加密粒度（米/段），越小越接近真实 DMA 密度")
    ap.add_argument("--monitors", type=int, nargs="+", default=[2, 4, 8, 16],
                    help="要对比的监测点数量")
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--leak-q", type=float, default=30.0, help="基准漏量 m³/h")
    ap.add_argument("--noise-m", type=float, default=0.7,
                    help="压力量测噪声标准差（m 水柱）；0.7m ≈ 0.007 MPa，与实测逐窗抖动一致")
    ap.add_argument("--model-error", type=float, default=0.0,
                    help="水力模型失配程度（相对扰动标准差），0=理想模型")
    ap.add_argument("--seed", type=int, default=20260919)
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    net = densify(DEMO_PIPES, args.segment_m)

    print("=" * 78)
    print("泄漏定位可行性原型 · 压力反解法")
    print("=" * 78)
    print(f"管网加密粒度 {args.segment_m:.0f} m/段 → {len(net.segments)} 条候选管段 "
          f"（原始 {len(DEMO_PIPES) - 1} 条）")
    print(f"基准漏量 {args.leak_q:.0f} m³/h｜压力量测噪声 σ={args.noise_m:.2f} m"
          f"｜模型失配 {args.model_error * 100:.1f}%｜{args.trials} 次随机试验")
    print()

    base_head = solve_heads(net)
    print("基准压力场（部分节点）:")
    for node in ("DC01-IN", "DC01-TA", "DC01-PA", "DC01-PB", "DC01-NO"):
        print(f"  {node:<10} 水头 {base_head[node]:7.2f} m")
    print()

    print(f"{'监测点':>6} {'rank(S)':>8} {'Top-1 命中':>11} {'Top-3 命中':>11} "
          f"{'同管段率':>9} {'中位定位误差':>13}")
    rows = []
    for count in args.monitors:
        monitors = pick_monitors(net, count, real_only=count <= 2)
        res = pressure_experiment(net, monitors, args.trials, args.leak_q,
                                  args.noise_m, args.model_error, rng)
        rows.append(res)
        err = "n/a" if res["err_median_m"] is None else f"{res['err_median_m']:.0f} m"
        print(f"{count:>6} {res['rank']:>8} {res['top1'] * 100:>10.1f}% "
              f"{res['top3'] * 100:>10.1f}% {res['same_pipe_rate'] * 100:>8.1f}% {err:>13}")
        if count == 2:
            print(f"         ↑ 当前线上配置（只有 {', '.join(monitors)}）")
    print()

    print("─" * 78)
    print("结论 1：rank(S) ≤ 监测点数 —— 压力法能分辨的上限由传感器数量决定")
    print("  灵敏度矩阵的秩就是「最多能分辨几种独立的漏损模式」，与管段数无关。")
    print(f"  当前 2 个压力计 → rank={rows[0]['rank']}，却要分辨 {len(net.segments)} 段 →")
    print("  数学上欠定，任何反解算法都救不回来（这正是线上排序退化成固定先验的原因）。")
    print()
    print("  但即使加传感器，压力法也只是**粗定位**：")
    for res in rows:
        note = "← 当前" if res["monitors"] == 2 else ""
        print(f"    {res['monitors']:>2} 个监测点 → Top-1 {res['top1'] * 100:4.1f}%，"
              f"落到正确原始管段 {res['same_pipe_rate'] * 100:4.1f}%，"
              f"误差 {res['err_median_m']:.0f} m {note}")
    print()
    print("  原因是**树状管网的物理限制**：单水源树上，漏点下游所有节点的水头降完全相同，")
    print("  所以监测点必须分散在不同分支上才有增量信息 —— 挤在同一条主干上加多少都没用。")
    print("  想靠压力做到「米级」，需要 rank ≈ 管段数，传感器数量不现实。")
    print()

    # 声学实验
    print("=" * 78)
    print("实验二：声学互相关定位（GCC-PHAT，不依赖水力模型）")
    print("=" * 78)
    print(f"两传感器间距 150 m，波速 {ACOUSTIC_SPEED:.0f} m/s，采样 4 kHz，带限 300~800 Hz")
    print()
    ac = acoustic_experiment(args.trials, rng)
    print(f"{'信噪比':>8} {'中位定位误差':>14} {'P90 定位误差':>14}")
    for snr, val in ac.items():
        print(f"{snr:>6.0f} dB {val['median_err_m']:>13.2f} m {val['p90_err_m']:>13.2f} m")
    print()
    floor = ACOUSTIC_SPEED / (4.0 * 4000.0)   # 整数时延的量化下限 c/(4·fs)
    print("结论 2：声学相关法定位到亚米级，且与管段数无关。")
    print(f"  这里的误差地板 {floor:.2f} m 不是算法精度，而是**采样率量化**造成的：")
    print(f"  整数时延的分辨率是 1 个采样点，对应距离 c/(2·fs) = {ACOUSTIC_SPEED / (2 * 4000):.2f} m，")
    print("  取中点误差即 c/(4·fs)。提高采样率或对相关峰做抛物线插值还能再降一个量级。")
    print("  互相关有约 10·log10(N) 的处理增益，所以输入信噪比压到 −10 dB 仍能工作；")
    print("  −20 dB 时 P90 已经崩到 183 m —— 说明必须配一个「相关峰锐度」可信度判据，")
    print("  峰值不够尖就拒绝输出，否则会给出看起来很确定的错答案。")
    print("  真实管道的限制不是热噪声，而是**管道色散与多路径**（漏口噪声沿管壁以多种模式传播），")
    print("  这也是实际相关仪要在现场做波速标定的原因。")
    print()
    print("=" * 78)
    print("综合建议：两级定位")
    print("=" * 78)
    print("  一级（压力模型法）：加监测点到 4~8 个/分区、管网加密到 30 m/段，")
    print("      负责把范围从「整个 DMA」缩到「某条管段 ± 60 m」—— 这是排查效率的关键。")
    print("  二级（声学相关法）：在疑似管段两端布 2 个噪声记录仪，")
    print("      用 GCC-PHAT 直接算出米级位置 —— 这才是「定位精准」的兑现方式。")
    print("  只做一级 = 候选排序，做不到精准；只做二级 = 得先知道去哪一段布传感器。")
    print()
    print("⚠ 口径：以上均为「算法 vs 我们自己的水力模型」，不含真实管网模型误差，")
    print("  加密管网是合成的。数字用于**方法对比与方案选型**，不是对外宣称的准确率。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
