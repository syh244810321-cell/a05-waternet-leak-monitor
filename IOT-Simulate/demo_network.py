"""演示管网水力模型（纯 Python，无 numpy）。

## 为什么需要这个模块

原模拟器给**同一分区的所有压力计发同一个压力值**：

    base - 0.32 × 注入泄漏率 + 噪声      # 与漏点在哪条管段无关

也就是说数据里**根本没有空间差异**。在这种数据上加多少压力计都没用 ——
所有传感器的读数完全同步，灵敏度矩阵的列全线性相关，秩恒为 1。

压力法定位的前提是「不同位置的漏损会在不同监测点上产生**不同的**压力降」，
所以必须让模拟器按水力模型算出各节点各自的压力。

## 它同时服务两边

| 使用方 | 用途 |
|---|---|
| `iot_sim.py` | 按漏点位置算各节点压力 → 各压力计上报各自的值 |
| `scripts/export_sensitivity.py` | 算灵敏度矩阵 → 存成 JSON 供 AI 侧反解 |

两边共用同一份模型，保证「生成数据的模型」与「反解用的模型」一致 ——
否则基准测出来的是模型失配误差，不是算法精度。

## 模型

树状管网（单水源 → IN → {TA→PB, TB→NO, PA}），Darcy-Weisbach 水头损失，
Swamee-Jain 显式摩阻系数。管长/管径与 `pipe_topology` 表一致。
"""

from __future__ import annotations

import math

G = 9.80665              # 重力加速度 m/s²
NU = 1.004e-6            # 20°C 水的运动粘度 m²/s
ROUGHNESS_M = 0.26e-3    # 管壁绝对粗糙度（与 demo.inp 的 roughness 一致）
MPA_PER_M_HEAD = 0.00980665

SOURCE_HEAD_M = 35.0
TERMINAL_DEMAND_M3H = 110.0     # 每台末梢表的用水量，与模拟器一致

# 分区中心常态压力基线（MPa），沿用原模拟器的取值，保证量级不变
ZONE_BASELINE_MPA = {1: 0.42, 2: 0.45, 3: 0.40}

# 分区 → 设备前缀
ZONE_PREFIX = {1: "DC01", 2: "XC02", 3: "NC03"}

# 管段模板：(相对管号偏移, 上游后缀, 下游后缀, 管长 m, 管径 mm)
# 绝对管号 = 1 + (zone-1)*6 + 偏移，与 DemoTopologyBuilder 的 P-{seq} 一致
PIPE_TEMPLATE = (
    (0, "SRC", "IN", 120.0, 300),
    (1, "IN", "TA", 216.3, 200),
    (2, "IN", "TB", 216.3, 200),
    (3, "IN", "PA", 180.0, 150),
    (4, "TA", "PB", 178.9, 100),
    (5, "TB", "NO", 178.9, 100),
)

# 声学相关仪覆盖的主管段（IN→TA），管号偏移 1
ACOUSTIC_PIPE_OFFSET = 1

# 压力传感器 → 它测量的管网节点后缀
# PC/PD/PE 是本次新增的压力计，物理上装在末梢表/噪声仪同一座阀门井里，
# 所以测的是那个节点的压力（地图坐标做小幅偏移以免标记重叠）。
PRESSURE_SENSOR_NODE = {
    "PA": "PA",
    "PB": "PB",
    "PC": "TA",
    "PD": "TB",
    "PE": "NO",
}


def pipe_no(zone_id: int, offset: int) -> str:
    return f"P-{1 + (zone_id - 1) * 6 + offset}"


def node_id(zone_id: int, suffix: str) -> str:
    return f"{ZONE_PREFIX[zone_id]}-{suffix}"


# ══════════════════════════════════════════════════════════════════
# 管网结构
# ══════════════════════════════════════════════════════════════════
class Network:
    """树状管网。节点 = 设备编号；管段 = 两设备之间的一段管。"""

    def __init__(self) -> None:
        self.segments: list[dict] = []
        self.parent: dict[str, str] = {}
        self.parent_seg: dict[str, dict] = {}
        self.children: dict[str, list[str]] = {}
        self.demand: dict[str, float] = {}
        self.order: list[str] = []          # 拓扑序（父在子前）
        self.source = ""

    def downstream_total(self, extra_demand: dict[str, float]) -> dict[str, float]:
        """每个节点子树的合计需水（含附加漏量）。"""
        subtree: dict[str, float] = {}
        for node in reversed(self.order):
            total = self.demand.get(node, 0.0) + extra_demand.get(node, 0.0)
            for child in self.children.get(node, []):
                total += subtree[child]
            subtree[node] = total
        return subtree


def build_network(zone_id: int) -> Network:
    net = Network()
    net.source = node_id(zone_id, "SRC")
    net.parent[net.source] = ""
    net.children[net.source] = []
    net.demand[net.source] = 0.0
    net.order.append(net.source)

    for offset, up, down, length, diameter in PIPE_TEMPLATE:
        u = node_id(zone_id, up)
        v = node_id(zone_id, down)
        seg = {
            "pipe_no": pipe_no(zone_id, offset),
            "u": u,
            "v": v,
            "length_m": length,
            "diameter_m": diameter / 1000.0,
        }
        net.segments.append(seg)
        net.parent[v] = u
        net.parent_seg[v] = seg
        net.children.setdefault(u, []).append(v)
        net.children.setdefault(v, [])
        net.demand.setdefault(v, 0.0)
        net.order.append(v)

    net.demand[node_id(zone_id, "TA")] = TERMINAL_DEMAND_M3H
    net.demand[node_id(zone_id, "TB")] = TERMINAL_DEMAND_M3H
    return net


# ══════════════════════════════════════════════════════════════════
# 水力计算
# ══════════════════════════════════════════════════════════════════
def _friction_factor(reynolds: float, diameter_m: float) -> float:
    if reynolds < 1e-6:
        return 0.0
    if reynolds < 2000.0:
        return 64.0 / reynolds
    return 0.25 / math.log10(ROUGHNESS_M / (3.7 * diameter_m) + 5.74 / reynolds ** 0.9) ** 2


def head_loss_m(flow_m3h: float, seg: dict) -> float:
    if flow_m3h <= 1e-9:
        return 0.0
    area = math.pi * seg["diameter_m"] ** 2 / 4.0
    velocity = (flow_m3h / 3600.0) / area
    reynolds = velocity * seg["diameter_m"] / NU
    f = _friction_factor(reynolds, seg["diameter_m"])
    return f * (seg["length_m"] / seg["diameter_m"]) * velocity ** 2 / (2.0 * G)


def solve_heads(net: Network, extra_demand: dict[str, float] | None = None) -> dict[str, float]:
    """树网一次前向遍历即可求出各节点水头。"""
    extra = extra_demand or {}
    subtree = net.downstream_total(extra)
    heads: dict[str, float] = {net.source: SOURCE_HEAD_M}
    for node in net.order:
        if node == net.source:
            continue
        seg = net.parent_seg[node]
        heads[node] = heads[seg["u"]] - head_loss_m(subtree[node], seg)
    return heads


def node_pressures_mpa(
    zone_id: int,
    leak_pipe: str = "",
    leak_q_m3h: float = 0.0,
) -> dict[str, float]:
    """算该分区各节点的压力（MPa）。

    漏量注入在泄漏管段的**下游节点** —— 树网里"某条管段漏水"与
    "该管段下游节点多一份需水"对上游管段的影响完全一致，
    差别只在漏点更靠上游还是下游，这属于声学那级的精度范围。
    """
    net = build_network(zone_id)
    extra: dict[str, float] = {}
    if leak_pipe and leak_q_m3h > 0.0:
        target = next((seg for seg in net.segments if seg["pipe_no"] == leak_pipe), None)
        if target is not None:
            extra[target["v"]] = leak_q_m3h

    heads = solve_heads(net, extra)
    # 以进水表节点为参考，把水头换算成压力，并让常态值落在分区基线上
    base_heads = solve_heads(net, {})
    ref_node = node_id(zone_id, "IN")
    ref_head = base_heads[ref_node]
    baseline = ZONE_BASELINE_MPA[zone_id]

    return {
        node: baseline + (head - ref_head) * MPA_PER_M_HEAD
        for node, head in heads.items()
    }


# ══════════════════════════════════════════════════════════════════
# 灵敏度矩阵
# ══════════════════════════════════════════════════════════════════
def sensitivity_matrix(
    zone_id: int,
    monitor_nodes: list[str],
    leak_q_m3h: float = 30.0,
) -> tuple[list[list[float]], list[str]]:
    """S[i][j] = 第 j 条管段漏 leak_q 时，第 i 个监测点的**压力降**。

    单位 **MPa / (m³/h)**，与实测压力残差（MPa）同量纲 ——
    这样在线反解可以直接拿实测残差做非负最小二乘，不用再换算。
    （早期版本这里把水头（m）和压力（MPa）混用，差了约 102 倍，
      表现为反解结果完全不可用。）

    返回 (矩阵, 管段号列表)。压力降取正值，与"基线 − 当前"的符号约定一致。
    """
    base = node_pressures_mpa(zone_id)
    net = build_network(zone_id)
    pipes = [seg["pipe_no"] for seg in net.segments]

    matrix: list[list[float]] = []
    for monitor in monitor_nodes:
        row: list[float] = []
        for pipe in pipes:
            now = node_pressures_mpa(zone_id, pipe, leak_q_m3h)
            row.append((base[monitor] - now[monitor]) / leak_q_m3h)
        matrix.append(row)
    return matrix, pipes


def monitor_nodes_for_zone(zone_id: int, sensors: list[str] | None = None) -> list[str]:
    """把压力传感器后缀映射成它测量的管网节点。"""
    sensors = sensors or list(PRESSURE_SENSOR_NODE)
    return [node_id(zone_id, PRESSURE_SENSOR_NODE[s]) for s in sensors]


def leak_pipe_for_zone(zone_id: int) -> str:
    """本分区注入泄漏的管段号。

    默认用被声学相关仪覆盖的主管段（IN→TA），这样压力粗定位与声学精定位
    看的是同一处漏损，两级能对上。可用 `SWN_SIM_LEAK_PIPE` 覆盖。
    """
    from sim_config import SIM_LEAK_PIPE

    return SIM_LEAK_PIPE or pipe_no(zone_id, ACOUSTIC_PIPE_OFFSET)


def leak_flow_m3h(injected_rate: float) -> float:
    """把"注入泄漏率"折算成漏量（m³/h）。

    注入率的定义是「漏量 / 进水总量」，而进水总量 = 末梢用水 / (1 − 漏损率)，
    所以 漏量 = 末梢用水 × r / (1 − r)。
    """
    if injected_rate <= 0.0:
        return 0.0
    terminal_total = 2.0 * TERMINAL_DEMAND_M3H
    return terminal_total * injected_rate / max(1e-6, 1.0 - injected_rate)


def describe(zone_id: int) -> str:
    net = build_network(zone_id)
    lines = [f"分区 {zone_id} 管网（水源 {SOURCE_HEAD_M:.0f} m）："]
    for seg in net.segments:
        lines.append(
            f"  {seg['pipe_no']:>5}  {seg['u']} → {seg['v']:<8} "
            f"L={seg['length_m']:6.1f} m  DN{int(seg['diameter_m'] * 1000)}"
        )
    return "\n".join(lines)
