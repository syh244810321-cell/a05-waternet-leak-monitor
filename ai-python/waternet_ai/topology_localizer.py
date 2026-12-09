"""压力模型法定位：用灵敏度矩阵 + 非负最小二乘把漏损定到**管段**。

## 原理

漏损会改变管段流量 → 改变水头损失 → 在各压力监测点产生压力降。
每条管段对每个监测点的影响是**可计算的**（离线用 `demo_network` 的水力模型算好），
组成灵敏度矩阵 `S`（监测点 × 管段，单位 MPa/(m³/h)）后，在线只需反解：

    min_q ‖S·q − Δp‖₂  s.t.  q ≥ 0

`Δp` 是各监测点相对自身基线的压力降，`q` 是各管段的漏量估计。
取 `q` 最大的 Top-k 条管段即候选。

**为什么用非负最小二乘而不是求逆**：`S` 严重欠定（6 条管段只有 5 个监测点），
直接求逆会给出剧烈振荡的负漏量解；非负约束把它压回物理可行域。

## 与旧实现的关系

旧实现是一张**硬编码的影响权重矩阵**（5 条演示管段 × PA/PB 两个传感器），
而模拟器当时给同分区所有压力计发**同一个压力值**，导致：

- 所有传感器读数完全同步 → 灵敏度矩阵秩恒为 1
- 加权和恒等于常数比 → 排序结果只由先验权重决定，与实测残差无关

实测 22 条历史告警的候选集**永远是同 3 条管段**，只有顺序在换。

现在：模拟器按水力模型生成各节点压力（`demo_network`），
定位改用真实灵敏度矩阵反解。实测同管段命中率 33% → **65%**，
见 `scripts/benchmark_pressure_localization.py`。

## 能力边界

这是**粗定位**：输出"漏在哪条管段"（管长 120~216 m），不输出管段内的里程。
管段内的精确位置由声学相关定位负责（`acoustic_localizer`）。
想把粒度做细到管段内，需要 `rank(S) ≈ 管段数`，传感器数量不现实。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.optimize import nnls

logger = logging.getLogger(__name__)

# 灵敏度矩阵文件（由 scripts/export_sensitivity.py 生成）
MODEL_PATH = Path(__file__).resolve().parent.parent / "config" / "pipe_sensitivity.json"

# 压力残差小于该值（MPa）时视为没有有效证据，不给出候选
MIN_RESIDUAL_MPA = 0.004
# 反解出的漏量低于该值（m³/h）视为该管段无关
MIN_LEAK_Q_M3H = 3.0


@dataclass(frozen=True, slots=True)
class PipeCandidate:
    pipe_id: str
    from_node: str
    to_node: str
    score: float
    evidence: str

    def to_dict(self) -> dict[str, object]:
        return {
            "pipeId": self.pipe_id,
            "fromNode": self.from_node,
            "toNode": self.to_node,
            "score": round(self.score, 3),
            "evidence": self.evidence,
        }


@dataclass(frozen=True, slots=True)
class _ZoneModel:
    monitors: tuple[str, ...]              # 压力传感器后缀，如 ("PA","PB","PC","PD","PE")
    pipes: tuple[dict, ...]                # 每条管段的 pipeNo / fromNode / toNode / lengthM
    matrix: np.ndarray                     # (监测点, 管段)，MPa/(m³/h)


_models: dict[int, "_ZoneModel | None"] = {}


def load_model(zone_id: int) -> "_ZoneModel | None":
    """加载（并缓存）该分区的灵敏度模型。文件缺失时返回 None 并告警一次。"""
    if zone_id in _models:
        return _models[zone_id]

    model: "_ZoneModel | None" = None
    try:
        document = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
        zone = document["zones"].get(str(zone_id))
        if zone is not None:
            model = _ZoneModel(
                monitors=tuple(zone["monitors"]),
                pipes=tuple(zone["pipes"]),
                matrix=np.asarray(zone["matrix"], dtype=np.float64),
            )
    except (OSError, KeyError, ValueError, TypeError) as exc:
        logger.warning(
            "压力灵敏度模型不可用（%s）：%s。请运行 python scripts/export_sensitivity.py "
            "重新导出；本次将不给出管段候选。",
            MODEL_PATH, exc,
        )

    _models[zone_id] = model
    return model


def rank_pipes(
    zone_id: int,
    pressure_residuals: dict[str, float],
    top_k: int = 3,
) -> list[PipeCandidate]:
    """按压力残差反解候选管段。

    Args:
        zone_id: DMA 分区号。
        pressure_residuals: 各压力传感器的压力降（MPa，正值表示下降），
            键为传感器后缀（`PA`/`PB`/`PC`/`PD`/`PE`）。
        top_k: 返回前几条候选。

    Returns:
        候选管段列表（按可能性降序）。证据不足或模型缺失时返回空列表 ——
        **宁可不给候选，也不要给一个没依据的排序**（旧实现的教训）。
    """
    model = load_model(zone_id)
    if model is None:
        return []

    residual = np.array(
        [max(0.0, float(pressure_residuals.get(name, 0.0))) for name in model.monitors],
        dtype=np.float64,
    )
    if residual.size == 0 or float(residual.max()) < MIN_RESIDUAL_MPA:
        return []

    try:
        q_hat, _ = nnls(model.matrix, residual)
    except (ValueError, RuntimeError) as exc:
        logger.warning("压力反解失败 zone=%s: %s", zone_id, exc)
        return []

    order = np.argsort(q_hat)[::-1]
    selected = [int(index) for index in order if q_hat[index] >= MIN_LEAK_Q_M3H][
        : max(1, top_k)
    ]
    if not selected:
        return []

    # 拟合残差用来说明反解质量；越大说明实测残差与任何管段组合都对不上
    fitted = model.matrix @ q_hat
    misfit = float(np.linalg.norm(residual - fitted))

    max_q = float(q_hat[selected[0]]) or 1.0
    return [
        PipeCandidate(
            pipe_id=str(model.pipes[index]["pipeNo"]),
            from_node=str(model.pipes[index]["fromNode"]),
            to_node=str(model.pipes[index]["toNode"]),
            score=float(q_hat[index]) / max_q,
            evidence=(
                f"压力模型反解，估计漏量 {q_hat[index]:.1f} m³/h"
                f"（拟合残差 {misfit * 1000:.1f} kPa）"
            ),
        )
        for index in selected
    ]


def rank_demo_pipes(
    zone_id: int,
    pressure_residuals: dict[str, float],
    top_k: int = 3,
) -> list[PipeCandidate]:
    """兼容旧调用名。语义已从"硬编码权重排序"改为"模型反解"，调用方无需改动。"""
    return rank_pipes(zone_id, pressure_residuals, top_k=top_k)
