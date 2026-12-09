"""
漏损研判引擎：规则预判 + scikit-learn 异常检测。

研判流水线：
  1. 接收 FLOW_AGG 消息，按设备维护滑动窗口缓冲区
  2. DMA层：按 zoneId + collectTime 拼接进水、末梢和压力传感器
  3. 规则层：用 MAD 动态基线识别产销差残差、压力变化和突发跳变
  4. 统计层：IsolationForest 多变量辅助评分（只用历史样本）
  5. 定位层：按压力残差输出可解释候选管段 Top-3
  6. 融合层：ML 只能给规则结论有限加权，输出 LeakJudgment 供 Deepseek 参考或独立发布
"""

from __future__ import annotations

import logging
from collections import OrderedDict, defaultdict, deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from statistics import median
from typing import Deque

import numpy as np
from sklearn.ensemble import IsolationForest

from waternet_ai.config import AppConfig
from waternet_ai.models import FlowAggMessage, LeakJudgment
from waternet_ai.topology_localizer import rank_demo_pipes
from waternet_ai.protocol import (
    ABNORMAL_FLOW_PRESS,
    ABNORMAL_FLOW_SPIKE,
    ABNORMAL_NONE,
    ABNORMAL_PRESS_HIGH,
    ABNORMAL_PRESS_LOW,
    EVIDENCE_COMBINED,
    EVIDENCE_NIGHT_FLOW,
    EVIDENCE_NOISE,
    LEAK_LEVEL_MAX,
    LEAK_LEVEL_MIN,
)

logger = logging.getLogger(__name__)

# IsolationForest 训练只使用历史样本，当前样本只用于评分。
ML_MIN_SAMPLES = 8
ZONE_MIN_SAMPLES = 5

# 夜间最小流量（NMF）取证时段，单位：小时。DMA 进水表常态就有 200~300 m³/h，
# 绝对流量阈值无法判别漏损，必须同时满足“处于夜间时段”和“相对该表自身夜间
# 基线显著抬升”两个条件，才能作为 NIGHT_FLOW 证据（Java 侧标签为“夜间最小流量异常”）。
NIGHT_FLOW_HOURS = frozenset(range(6))

# decision_function 的量纲随特征集合变化，给 MAD 尺度设下限，避免零方差列
# 把浮点抖动放大成“满额异常”。
DECISION_MIN_SCALE = 1e-3

# IsolationForest 属于辅助信号：只能给规则结论加权，不能单独把候选推过发布阈值。
ML_MAX_CONFIDENCE_BONUS = 0.15

# 可用维度少于 3 时辅助模型弃权。压力计的流量列恒为 0，只剩两个近乎共线性的
# 压力维度，此时 IsolationForest 的“离群”没有物理含义，只会输出噪声。
ML_MIN_FEATURES = 3

# 压力差的噪声地板（MPa）。
#
# 2026-09-19 随压力计从 2 台增加到 5 台下调到 0.005，原因有两个：
#   1. 分区均值压力现在是 **5 台** 平均，抖动比原来两台时更小
#      （单台 σ≈0.007 MPa，5 台均值 σ≈0.003 MPa）；
#   2. 模拟器的压力改由 `demo_network` 水力模型按漏点位置算出后，
#      物理压降比旧的经验公式（`0.32 × 泄漏率`）**小约 8 倍** ——
#      28% 漏损下分区均值只降约 0.011 MPa。沿用 0.02 会让压力信号彻底失效
#      （z 恒 <1，pressure_score≈0，BURST 分类会退化）。
# 旧的 0.005 之所以被判定"比噪声还低"，是因为当时只有两台压力计、且压降是
# 经验公式给的 0.09 MPa 量级；现在两个前提都变了。
PRESSURE_DELTA_MIN_SCALE = 0.005

# 异常需要连续多少个 DMA 窗口才允许发布。漏损是持续状态而计量误差与噪声是孤立
# 事件，这一层去抖同时压低误报率和告警刷屏，代价是多等一个聚合周期。
LEAK_PERSISTENCE_WINDOWS = 2

# 产销差趋势门限，单位是“每窗口多少倍稳健尺度”。旧值 0.35 配 0.25 的斜率，
# 意味着 slope/scale ≥ 0.4 就算趋势显著——正常随机游走即可满足。
TREND_MIN_SCALED_SLOPE = 0.8

# 产销差水平判据的尺度对：短窗抓爆管的变化点，长窗抓会被单窗噪声淹没的持续小抬升。
# 只用长窗会把跳变稀释掉——等它确认时变化点已经过去，BURST 全被判成 GRADUAL；
# 只用短窗则 6 个百分点以下的漏检率超过六成。取两者较大值。
LEVEL_SCALE_WINDOWS = (2, 6)

# 产销差水平偏移的显著性门限，单位是“多少个标准误”。这是误报率与中小漏检出率
# 之间直接、无法回避的交换：扫描实测 2.5 时对照区误报 3.3%、10pp 以上全检出；
# 提到 3.5 可把误报压到 0%，代价是 10pp 降到 90%。取 2.5 偏召回。
LEVEL_MIN_Z = 2.5
# 产销差需比该分区基线至少抬升 2.5 个百分点，防止计量波动触发发布。
LEVEL_MIN_UPLIFT = 0.025

# 判定“突发”的三个条件：最小单窗跳变量、跳变量相对窗口间典型变化量的倍数、
# 以及跳变量占本轮总偏移的比例。只靠倍数会把快速爬坡的渐进漏误判成爆管。
BURST_MIN_SHIFT = 0.06
BURST_JUMP_MULTIPLIER = 2.0
BURST_SHIFT_SHARE = 0.5

# DMA 分区 ID → 展示名称（与 Java IotDemoSeedCatalog 对齐）
_ZONE_LABELS: dict[int, str] = {
    1: "鄞州DMA（DMA-YZ-01）",
    2: "海曙DMA（DMA-HS-02）",
    3: "奉化DMA（DMA-FH-03）",
}


@dataclass(slots=True)
class AnalysisCandidate:
    """通过预筛选、待进入 Deepseek / 发布的候选。"""

    message: FlowAggMessage
    rule_judgment: LeakJudgment
    ml_score: float  # 0~1，越高越异常
    event_type: str = "UNKNOWN"  # GRADUAL | BURST | UNKNOWN
    reason_codes: tuple[str, ...] = ()


@dataclass(slots=True)
class ZoneSnapshot:
    """同一DMA、同一聚合时刻的跨设备同步特征。"""

    zone_id: int
    collect_time: datetime
    inflow: float
    terminal_flow: float
    balance_rate: float
    mean_pressure: float
    pressure_count: int
    source_count: int
    pressure_by_device: dict[str, float] = field(default_factory=dict)

    def feature_vector(self, history: list["ZoneSnapshot"] | None = None) -> list[float]:
        """输出相对该分区自身基线归一后的特征。

        绝对进/末梢流量由用户需求决定，日波动可达数倍；直接喂给 IsolationForest
        会让模型度量“今天用水随机不随机”而不是“有没有漏”。基准实测显示这会让
        正常分区的 ml_score 稳定落在 0.6~0.99。漏损的信息在产销差和压力里。
        """
        if not history:
            return [self.balance_rate, self.balance_rate, self.mean_pressure]
        base_balance = median([item.balance_rate for item in history])
        pressures = [item.mean_pressure for item in history if item.mean_pressure > 0.0]
        base_pressure = median(pressures) if pressures else self.mean_pressure
        return [
            self.balance_rate,
            self.balance_rate - base_balance,
            self.mean_pressure / base_pressure if base_pressure > 0.0 else 1.0,
        ]


@dataclass(slots=True)
class ZoneDetection:
    snapshot: ZoneSnapshot
    rule_score: float
    ml_score: float
    event_type: str
    reason_codes: tuple[str, ...]
    candidate_pipes: list[dict[str, object]] = field(default_factory=list)


class LeakAnalyzer:
    """漏损研判分析器。"""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._buffers: dict[str, Deque[FlowAggMessage]] = defaultdict(
            lambda: deque(maxlen=config.analysis_buffer_size)
        )
        # 以 (zone_id, collect_time) 拼接进水表、末梢表和压力计，构造DMA级样本。
        self._zone_windows: dict[
            int, OrderedDict[datetime, dict[str, FlowAggMessage]]
        ] = defaultdict(OrderedDict)
        self._zone_history: dict[int, Deque[ZoneSnapshot]] = defaultdict(
            lambda: deque(maxlen=config.analysis_buffer_size)
        )
        self._last_zone_window: dict[int, datetime] = {}
        self._zone_streak: dict[int, int] = {}
        self._zone_pending: dict[int, ZoneDetection] = {}
        self._zone_event_type: dict[int, str] = {}
        self._last_alarm: dict[str, datetime] = {}

    def ingest(self, message: FlowAggMessage) -> AnalysisCandidate | None:
        """
        摄入一条 FLOW_AGG 消息，返回待研判候选；无需研判时返回 None。

        预筛选条件（满足任一）：
          - 非 FLOW_SPIKE 的 C++ 异常信号
          - DMA 规则引擎得分 >= 0.5
          - IsolationForest 异常得分 >= 0.6（历史样本充足时）
        """
        if message.source != "CPP":
            logger.debug("忽略非 CPP 来源消息: source=%s", message.source)
            return None

        buf = self._buffers[message.device_id]
        buf.append(message)

        zone_detection = self._ingest_zone_message(message)
        if zone_detection is not None:
            rule = self._zone_rule_judge(message, zone_detection)
            ml_score = zone_detection.ml_score
            event_type = zone_detection.event_type
            reason_codes = zone_detection.reason_codes
        else:
            rule = self._rule_judge(message, list(buf))
            ml_score = self._ml_anomaly_score(buf)
            event_type = "UNKNOWN"
            reason_codes = ()

        # 区域级窗口必须先完成拼接和入历史，再应用冷却期；否则上一轮告警若
        # 恰好由 -TB 消息触发，下一轮的 -TB 会被提前丢弃，DMA 基线会断档。
        if self._in_cooldown(message.device_id) or self._in_cooldown(
            f"zone:{message.zone_id}"
        ):
            logger.debug(
                "设备 %s / 分区 %s 处于预警冷却期，跳过发布",
                message.device_id,
                message.zone_id,
            )
            return None

        # 兼容旧版C++：其FLOW_SPIKE可能由不同设备类型混算导致，不能单独作为
        # 告警依据。DMA动态基线完成后由本地跨设备证据重新判定。
        cpp_signal = message.is_abnormal and message.abnormal_type != ABNORMAL_FLOW_SPIKE
        should_analyze = cpp_signal or rule.confidence >= 0.5 or ml_score >= 0.6
        if not should_analyze:
            return None

        # 样本不足时不把 ml=0 当作正常证据；只有真正出分才融合。
        # 融合是“给规则结论加分”而不是“按 ML 权重重算”，否则辅助模型的抖动
        # 会单独把候选推过发布阈值，误报无法归因。
        if ml_score > 0.0:
            rule.confidence = min(
                1.0,
                rule.confidence + ML_MAX_CONFIDENCE_BONUS * ml_score,
            )
            rule.triggered_by = "COMBINED" if ml_score >= 0.6 else "RULE"

        logger.info(
            "漏损候选 zone=%s device=%s type=%s abnormal=%s rule_conf=%.2f ml_score=%.2f reasons=%s",
            message.zone_id,
            message.device_id,
            event_type,
            message.abnormal_type,
            rule.confidence,
            ml_score,
            ",".join(reason_codes) or "device_rule",
        )
        return AnalysisCandidate(
            message=message,
            rule_judgment=rule,
            ml_score=ml_score,
            event_type=event_type,
            reason_codes=reason_codes,
        )

    def mark_published(self, message: FlowAggMessage) -> None:
        """记录预警发布时间，同时启动设备级与分区级冷却计时。

        分区级去重是必需的：同一处漏损会先后从 -TB、-IN 等多台设备命中，
        只按设备去重会给同一个事件开出多张工单。
        """
        now = datetime.now()
        self._last_alarm[message.device_id] = now
        self._last_alarm[f"zone:{message.zone_id}"] = now

    def get_history(self, device_id: str) -> list[FlowAggMessage]:
        """获取设备历史缓冲区快照。"""
        return list(self._buffers.get(device_id, []))

    def finalize_judgment(
        self,
        candidate: AnalysisCandidate,
        ai_judgment: LeakJudgment | None,
    ) -> LeakJudgment | None:
        """
        决定是否发布。

        Deepseek 只补充自然语言建议，不能提升本地算法置信度、篡改位置或改变告警等级。
        这样即使API不可用、返回不稳定或网络断开，检测结果仍可复现。
        """
        rule = candidate.rule_judgment

        if ai_judgment is not None:
            merged = LeakJudgment(
                device_id=rule.device_id,
                zone_id=rule.zone_id,
                leak_level=rule.leak_level,
                leak_location=rule.leak_location,
                alarm_desc=rule.alarm_desc,
                confidence=rule.confidence,
                evidence_type=rule.evidence_type,
                suggest_action=ai_judgment.suggest_action or rule.suggest_action,
                triggered_by=rule.triggered_by,
                event_type=rule.event_type,
                candidate_pipes=rule.candidate_pipes,
                model_version=rule.model_version,
            )
        elif self._config.rule_only_fallback:
            merged = rule
        else:
            logger.info("Deepseek 不可用且未启用规则兜底，跳过发布 device=%s", rule.device_id)
            return None

        if merged.confidence < self._config.min_confidence_to_publish:
            logger.info(
                "置信度不足，跳过发布 device=%s confidence=%.2f threshold=%.2f",
                merged.device_id,
                merged.confidence,
                self._config.min_confidence_to_publish,
            )
            return None

        return merged

    def _ingest_zone_message(self, message: FlowAggMessage) -> ZoneDetection | None:
        """按DMA和采集时刻拼接跨设备窗口，并在窗口完整时只分析一次。"""
        windows = self._zone_windows[message.zone_id]
        bucket = windows.setdefault(message.collect_time, {})
        bucket[message.device_id] = message

        while len(windows) > self._config.analysis_buffer_size:
            windows.popitem(last=False)

        if not self._looks_complete(bucket):
            return None
        previous = self._last_zone_window.get(message.zone_id)
        if previous is not None and message.collect_time <= previous:
            return None

        snapshot = self._make_zone_snapshot(message.zone_id, message.collect_time, bucket)
        if snapshot is None:
            return None

        if previous is not None and (message.collect_time - previous).total_seconds() > (
            message.agg_window_sec * 1.75
        ):
            # 恢复采集后重建基线，断开前后的窗口不算连续异常。
            self._zone_history[message.zone_id].clear()
            self._zone_streak.pop(message.zone_id, None)
            self._zone_pending.pop(message.zone_id, None)
            self._zone_event_type.pop(message.zone_id, None)
        self._last_zone_window[message.zone_id] = message.collect_time
        history = list(self._zone_history[message.zone_id])
        detection = self._detect_zone_event(snapshot, history)
        # 当前窗口在评分之后才加入历史，避免当前异常污染自己的基线。
        self._zone_history[message.zone_id].append(snapshot)
        if detection is None:
            self._zone_streak.pop(message.zone_id, None)
            self._zone_pending.pop(message.zone_id, None)
            self._zone_event_type.pop(message.zone_id, None)
            return None
        streak = self._zone_streak.get(message.zone_id, 0) + 1
        self._zone_streak[message.zone_id] = streak
        locked = self._zone_event_type.get(message.zone_id)
        escalated = locked == "GRADUAL" and detection.event_type == "BURST"
        if message.zone_id not in self._zone_pending or escalated:
            # 爆管跨两个窗口时，首个窗口可能只有少量漏损读数。允许后续完整阶跃
            # 更新待确认的事件，同时保留已发现的阶跃直到连续异常确认或恢复正常。
            if locked == "BURST" and detection.event_type != "BURST":
                detection = replace(detection, event_type="BURST")
            self._zone_pending[message.zone_id] = detection
            self._zone_event_type[message.zone_id] = detection.event_type
        if streak < LEAK_PERSISTENCE_WINDOWS:
            logger.debug(
                "DMA 分区 %s 异常第 %d 个窗口，等待连续确认",
                message.zone_id,
                streak,
            )
            return None
        latched = self._zone_pending.pop(message.zone_id)
        self._zone_streak[message.zone_id] = 0
        return latched

    @staticmethod
    def _looks_complete(bucket: dict[str, FlowAggMessage]) -> bool:
        has_inflow = any(
            m.device_type == 4 and m.device_id.endswith("-IN")
            for m in bucket.values()
        )
        terminal_ids = {
            m.device_id
            for m in bucket.values()
            if m.device_type == 4 and m.device_id.endswith(("-TA", "-TB"))
        }
        # 三个演示 DMA 均配置 A/B 两个末梢表；缺一即跳过该窗口。
        return has_inflow and any(
            device_id.endswith("-TA") and device_id[:-1] + "B" in terminal_ids
            for device_id in terminal_ids
        )

    @staticmethod
    def _make_zone_snapshot(
        zone_id: int,
        collect_time: datetime,
        bucket: dict[str, FlowAggMessage],
    ) -> ZoneSnapshot | None:
        flow_meters = [m for m in bucket.values() if m.device_type == 4]
        inflow = sum(m.avg_flow for m in flow_meters if m.device_id.endswith("-IN"))
        terminal_flow = sum(
            m.avg_flow
            for m in flow_meters
            if m.device_id.endswith(("-TA", "-TB"))
        )
        if inflow <= 1e-6 or terminal_flow < 0.0:
            return None

        pressure_values = [
            m.avg_press
            for m in bucket.values()
            if m.device_type == 1 and 0.0 < m.avg_press <= 1.6
        ]
        pressure_by_device = {
            m.device_id: m.avg_press
            for m in bucket.values()
            if m.device_type == 1 and 0.0 < m.avg_press <= 1.6
        }
        return ZoneSnapshot(
            zone_id=zone_id,
            collect_time=collect_time,
            inflow=inflow,
            terminal_flow=terminal_flow,
            balance_rate=max(0.0, (inflow - terminal_flow) / inflow),
            mean_pressure=(sum(pressure_values) / len(pressure_values))
            if pressure_values
            else 0.0,
            pressure_count=len(pressure_values),
            source_count=len(bucket),
            pressure_by_device=pressure_by_device,
        )

    def _detect_zone_event(
        self,
        snapshot: ZoneSnapshot,
        history: list[ZoneSnapshot],
    ) -> ZoneDetection | None:
        """用动态基线、变化量和IsolationForest检测DMA级事件。"""
        if len(history) < ZONE_MIN_SAMPLES:
            return None

        balance_values = [h.balance_rate for h in history]
        if snapshot.balance_rate - median(balance_values) < LEVEL_MIN_UPLIFT:
            return None
        pressure_values = [h.mean_pressure for h in history if h.mean_pressure > 0.0]
        # 产销差水平判据：短窗与长窗取较大值，兼顾变化点时效与中小漏灵敏度。
        balance_z = max(
            self._balance_level_z(balance_values, snapshot.balance_rate, window)
            for window in LEVEL_SCALE_WINDOWS
        )

        pressure_delta = 0.0
        pressure_delta_z = 0.0
        if snapshot.mean_pressure > 0.0 and pressure_values:
            pressure_delta = pressure_values[-1] - snapshot.mean_pressure
            delta_history = [
                pressure_values[i - 1] - pressure_values[i]
                for i in range(1, len(pressure_values))
            ]
            if delta_history:
                pressure_delta_z = self._robust_z(
                    pressure_delta,
                    delta_history,
                    min_scale=PRESSURE_DELTA_MIN_SCALE,
                )

        balance_score = self._sigmoid((balance_z - LEVEL_MIN_Z) / 1.25)
        pressure_score = self._sigmoid((pressure_delta_z - 2.0) / 1.25)

        trend_score = 0.0
        burst_jump = False
        if len(balance_values) >= 3:
            recent = balance_values[-3:] + [snapshot.balance_rate]
            slope = (recent[-1] - recent[0]) / 3.0
            scale = max(self._robust_scale(balance_values), 0.01)
            trend_score = self._sigmoid((slope / scale - TREND_MIN_SCALED_SLOPE) / 0.5)
            recent_deltas = [
                abs(balance_values[i] - balance_values[i - 1])
                for i in range(1, len(balance_values))
            ]
            # 相对近期上沿判断阶跃，避免一个偏低窗口把持续爬坡后的回升放大为爆管。
            # 同时要求阶跃占本轮总偏移的多数，排除累积抬升后的微小突变。
            step = snapshot.balance_rate - max(balance_values[-3:])
            total_shift = abs(snapshot.balance_rate - median(balance_values))
            burst_jump = step >= max(
                BURST_MIN_SHIFT,
                BURST_JUMP_MULTIPLIER * (median(recent_deltas) if recent_deltas else 0.0),
            ) and step >= BURST_SHIFT_SHARE * total_shift

        ml_score = self._zone_ml_score(history, snapshot)

        # 唯一主证据：产销差水平相对基线显著偏移。趋势、压力和 IsolationForest 全部
        # 降级为印证，不参与“要不要报”的决定——只要给它们留一条独立成立的路，
        # 基准实测对照区误报率就会回到 27%~65%。
        level_significant = balance_score >= 0.55
        if not level_significant:
            return None

        rule_score = max(balance_score, pressure_score * 0.9, trend_score * 0.85)

        reasons: list[str] = ["DMA_BALANCE_RESIDUAL"]
        if trend_score >= 0.55:
            reasons.append("BALANCE_TREND")
        if pressure_score >= 0.55:
            reasons.append("PRESSURE_CHANGE")
        if burst_jump:
            reasons.append("BALANCE_CHANGEPOINT")
        if ml_score >= 0.6:
            reasons.append("ISOLATION_FOREST")

        # 压力可以印证漏损，但突发分型需要产销差本身出现阶跃。
        event_type = "BURST" if burst_jump else "GRADUAL"

        # 用“基线压力 - 当前压力”构造可解释残差，再映射到演示拓扑的候选管段。
        # 该定位结果是排序候选，不冒充现场标定后的精确坐标。
        pressure_residuals: dict[str, float] = {}
        for device_id, current_pressure in snapshot.pressure_by_device.items():
            historical = [
                item.pressure_by_device[device_id]
                for item in history
                if device_id in item.pressure_by_device
            ]
            if historical:
                sensor_name = device_id.rsplit("-", 1)[-1]
                pressure_residuals[sensor_name] = max(
                    0.0,
                    median(historical) - current_pressure,
                )
        candidate_pipes = [
            candidate.to_dict()
            for candidate in rank_demo_pipes(
                snapshot.zone_id,
                pressure_residuals,
            )
        ]
        return ZoneDetection(
            snapshot=snapshot,
            rule_score=float(np.clip(rule_score, 0.0, 1.0)),
            ml_score=ml_score,
            event_type=event_type,
            reason_codes=tuple(reasons),
            candidate_pipes=candidate_pipes,
        )

    def _zone_rule_judge(
        self,
        message: FlowAggMessage,
        detection: ZoneDetection,
    ) -> LeakJudgment:
        # 历史样本不足时 ml_score 可能为 0，此时不能让辅助模型缺席导致
        # 首次渐进式命中卡在发布阈值边缘；规则分仍是主判定，ML 只做加权修正。
        score = min(
            1.0,
            detection.rule_score * 0.8 + detection.ml_score * 0.2,
        )
        if detection.event_type == "BURST":
            level = 3 if score >= 0.75 else 2
            type_label = "突发式"
        elif detection.event_type == "GRADUAL":
            level = 2 if score >= 0.55 else 1
            type_label = "渐进式"
        else:
            # 幅度够但未定性时不能写成“渐进式”：告警描述会和 eventType=UNKNOWN 自相矛盾。
            level = 2 if score >= 0.55 else 1
            type_label = "疑似漏损（类型待判定）"

        zone_label = _ZONE_LABELS.get(message.zone_id, f"DMA分区{message.zone_id}")
        reason_text = "、".join(detection.reason_codes)
        candidate_text = ", ".join(
            str(candidate.get("pipeId", ""))
            for candidate in detection.candidate_pipes
            if candidate.get("pipeId")
        )
        location = (
            f"{zone_label} 候选管段 {candidate_text}"
            if candidate_text
            else f"{zone_label} 候选管网范围（待拓扑定位）"
        )
        description = (
            f"{zone_label}{type_label}疑似漏损；"
            f"产销差率 {detection.snapshot.balance_rate * 100:.1f}%；"
            f"压力均值 {detection.snapshot.mean_pressure:.3f} MPa；"
            f"证据：{reason_text}；"
            f"候选管段：{candidate_text or '待补充压力/声学证据'}"
        )
        return LeakJudgment(
            device_id=message.device_id,
            zone_id=message.zone_id,
            leak_level=max(LEAK_LEVEL_MIN, min(LEAK_LEVEL_MAX, level)),
            leak_location=location,
            alarm_desc=description,
            confidence=score,
            evidence_type=EVIDENCE_COMBINED,
            suggest_action="建议核查该DMA夜间最小流量，并按候选管段顺序开展现场测漏",
            triggered_by="RULE",
            event_type=detection.event_type,
            candidate_pipes=detection.candidate_pipes,
            model_version="hybrid-v1",
        )

    def _zone_ml_score(
        self,
        history: list[ZoneSnapshot],
        current: ZoneSnapshot,
    ) -> float:
        if len(history) < ML_MIN_SAMPLES - 1:
            return 0.0
        train = np.asarray(
            [item.feature_vector(history) for item in history], dtype=np.float64
        )
        return self._forest_score(
            train,
            np.asarray(current.feature_vector(history), dtype=np.float64),
        )

    def _in_cooldown(self, device_id: str) -> bool:
        last = self._last_alarm.get(device_id)
        if last is None:
            return False
        return datetime.now() - last < timedelta(seconds=self._config.alarm_cooldown_sec)

    def _rule_judge(
        self,
        msg: FlowAggMessage,
        history: list[FlowAggMessage],
    ) -> LeakJudgment:
        """基于 C++ 异常类型、夜间最小流量与压力波动的设备级规则研判。"""
        score = 0.0
        leak_level = LEAK_LEVEL_MIN
        evidence = EVIDENCE_COMBINED
        desc_parts: list[str] = []

        abnormal = msg.abnormal_type or ABNORMAL_NONE

        if abnormal == ABNORMAL_PRESS_LOW:
            score += 0.35
            leak_level = max(leak_level, 2)
            evidence = EVIDENCE_COMBINED
            desc_parts.append(f"压力偏低（均值 {msg.avg_press:.3f} MPa）")
        elif abnormal == ABNORMAL_PRESS_HIGH:
            score += 0.25
            leak_level = max(leak_level, 1)
            desc_parts.append(f"压力偏高（均值 {msg.avg_press:.3f} MPa）")
        elif abnormal == ABNORMAL_FLOW_SPIKE:
            # FLOW_SPIKE 仅作为日志信息，避免继承旧版跨设备均值造成的误报。
            pass
        elif abnormal == ABNORMAL_FLOW_PRESS:
            score += 0.55
            leak_level = max(leak_level, 3)
            evidence = EVIDENCE_COMBINED
            desc_parts.append("流量与压力同时异常")

        if msg.is_abnormal and abnormal == ABNORMAL_NONE:
            score += 0.3
            desc_parts.append("C++ 引擎标记异常")

        # 夜间最小流量特征：与进水表自身的夜间历史基线比较，而不是与固定阈值比较。
        if msg.device_id.endswith("-IN") and msg.collect_time.hour in NIGHT_FLOW_HOURS:
            night_scores = [
                item.avg_flow
                for item in history[:-1]
                if item.collect_time.hour in NIGHT_FLOW_HOURS
            ]
            if len(night_scores) >= ML_MIN_SAMPLES - 1:
                night_z = self._robust_z(msg.avg_flow, night_scores, min_scale=2.0)
                if night_z >= 2.0:
                    score += 0.2 * self._sigmoid((night_z - 2.0) / 1.0)
                    evidence = EVIDENCE_NIGHT_FLOW
                    desc_parts.append(
                        f"进水表夜间流量高于基线"
                        f"（{msg.avg_flow:.2f} m³/h，{night_z:.1f} 倍稳健尺度）"
                    )

        # 压力骤降
        press_drop = msg.avg_press - msg.min_press
        if press_drop > 0.05:
            score += 0.15
            leak_level = max(leak_level, 2)
            desc_parts.append(f"压力波动大（落差 {press_drop:.3f} MPa）")

        score = min(1.0, score)
        if score >= 0.7:
            leak_level = max(leak_level, 3)
        elif score >= 0.45:
            leak_level = max(leak_level, 2)

        zone_label = _ZONE_LABELS.get(msg.zone_id, f"DMA分区{msg.zone_id}")
        alarm_desc = "；".join(desc_parts) if desc_parts else f"{zone_label} 流量压力模式异常"
        leak_location = f"{zone_label} 设备节点 {msg.device_id}"

        return LeakJudgment(
            device_id=msg.device_id,
            zone_id=msg.zone_id,
            leak_level=leak_level,
            leak_location=leak_location,
            alarm_desc=alarm_desc,
            confidence=score,
            evidence_type=evidence,
            suggest_action="建议核查分区夜间最小流量并安排测漏",
            triggered_by="RULE",
        )

    def _ml_anomaly_score(self, buffer: Deque[FlowAggMessage]) -> float:
        """
        按设备做辅助异常评分：训练只使用当前样本之前的历史记录。

        Returns:
            0~1 异常得分；样本不足时返回 0
        """
        if len(buffer) < ML_MIN_SAMPLES:
            return 0.0

        messages = list(buffer)
        matrix = np.array(
            [
                [m.avg_flow, m.max_flow, m.avg_press, m.min_press]
                for m in messages[:-1]
            ],
            dtype=np.float64,
        )
        current = np.array(
            [
                messages[-1].avg_flow,
                messages[-1].max_flow,
                messages[-1].avg_press,
                messages[-1].min_press,
            ],
            dtype=np.float64,
        )
        return self._forest_score(matrix, current)

    def _forest_score(self, train: np.ndarray, current: np.ndarray) -> float:
        """把 IsolationForest 的 decision_function 相对化到历史分布的稳健 z 分。

        旧实现按历史的 5%~95% 分位数做线性归一：当特征集合近乎零方差（例如压力计的
        流量列恒为 0）时 span 退化为 1e-6，任何普通读数都会被打成满分，辅助模型就从
        判别器退化成误报放大器。这里同时剔除零方差列，并给尺度设下限。
        """
        if train.ndim != 2 or len(train) < ML_MIN_SAMPLES - 1:
            return 0.0
        if not np.isfinite(train).all() or not np.isfinite(current).all():
            return 0.0

        keep = [
            column
            for column in range(train.shape[1])
            if float(train[:, column].max() - train[:, column].min()) > 1e-9
        ]
        if len(keep) < ML_MIN_FEATURES:
            return 0.0
        train = train[:, keep]
        current = current[keep]

        try:
            forest = IsolationForest(
                n_estimators=200,
                contamination=self._config.anomaly_contamination,
                random_state=42,
            )
            forest.fit(train)
            current_decision = float(forest.decision_function(current.reshape(1, -1))[0])
            history_decisions = [
                float(value) for value in forest.decision_function(train)
            ]
            # decision_function 越小越异常；contamination 只整体平移该值，
            # 所以做 MAD 相对化后它不再影响得分。
            z = (
                median(history_decisions) - current_decision
            ) / max(self._robust_scale(history_decisions), DECISION_MIN_SCALE)
            return self._sigmoid((z - 2.0) / 1.0)
        except Exception as exc:
            logger.warning("IsolationForest 计算失败: %s", exc)
            return 0.0

    @staticmethod
    def _robust_scale(values: list[float]) -> float:
        """MAD稳健尺度，能降低少量尖峰对基线的影响。"""
        if not values:
            return 1.0
        center = median(values)
        mad = median([abs(v - center) for v in values])
        return max(1.4826 * mad, 1e-6)

    @classmethod
    def _balance_level_z(
        cls,
        balance_values: list[float],
        current: float,
        window: int,
    ) -> float:
        """最近 window 个窗口的产销差均值，相对更早基线的稳健 z 分。

        基线段会把参与均值的最近窗口剔除出去，否则漏损正在抬升时基线跟着一起抬高，
        等于用自己的信号去淹没自己的信号。

        标准误同时计入两端的不确定性：均值项 σ²/n，中位数项 1.57σ²/N。只按
        σ/sqrt(n) 归一会把标准误低估约 18%，使 z 的实际分布偏宽，对照区误报率
        从 3% 反弹到 30%。
        """
        extra = min(
            window - 1,
            max(0, len(balance_values) - ZONE_MIN_SAMPLES),
        )
        recent = balance_values[len(balance_values) - extra :] + [current]
        baseline = balance_values[: len(balance_values) - extra]
        if len(baseline) < ZONE_MIN_SAMPLES:
            return cls._robust_z(current, balance_values, min_scale=0.01)
        recent_mean = sum(recent) / len(recent)
        scale = max(cls._robust_scale(baseline), 0.01)
        standard_error = scale * ((1.0 / len(recent)) + (1.57 / len(baseline))) ** 0.5
        return (recent_mean - median(baseline)) / standard_error

    @classmethod
    def _robust_z(
        cls,
        value: float,
        values: list[float],
        min_scale: float = 0.001,
    ) -> float:
        if not values:
            return 0.0
        center = median(values)
        return (value - center) / max(cls._robust_scale(values), min_scale)

    @staticmethod
    def _sigmoid(value: float) -> float:
        return float(1.0 / (1.0 + np.exp(-np.clip(value, -30.0, 30.0))))
