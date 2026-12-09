"""WaterNet AI本地回归测试：验证正常、渐进式和突发式工况。"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta

import numpy as np

from waternet_ai.config import AppConfig
from waternet_ai.leak_analyzer import LeakAnalyzer
from waternet_ai.models import AiAlarmPayload, FlowAggMessage, LeakJudgment
from waternet_ai.protocol import EVIDENCE_NIGHT_FLOW
from waternet_ai.topology_localizer import rank_demo_pipes


def make_config() -> AppConfig:
    return AppConfig(
        deepseek_api_key="",
        deepseek_base_url="",
        deepseek_model="",
        deepseek_timeout_sec=1.0,
        deepseek_enabled=False,
        zmq_sub_connect="",
        zmq_pub_bind="",
        zmq_recv_timeout_ms=1,
        zmq_snd_hwm=1,
        analysis_buffer_size=20,
        anomaly_contamination=0.15,
        min_confidence_to_publish=0.55,
        alarm_cooldown_sec=0,
        rule_only_fallback=True,
    )


def feed_windows(
    analyzer: LeakAnalyzer,
    windows: list[tuple[float, float, float]],
    include_unknown: bool = False,
    gap_at: int | None = None,
    omit_terminal_a: bool = False,
) -> list:
    """按 (产销差率, PA 压降, PB 压降) 逐窗口喂入同步的 DMA-1 数据。"""
    results = []
    base = datetime(2026, 1, 1)
    msg_id = 0
    for index, (rate, drop_a, drop_b) in enumerate(windows):
        offset = 10 if gap_at is not None and index >= gap_at else 0
        timestamp = base + timedelta(minutes=5 * (index + offset))
        # 顺序与 C++ 实际发布顺序一致（pg_reader 按 device_id 排序）：
        # IN, PA, PB, TA, TB。若把末梢表排在压力计之前，窗口会在压力到达前
        # 就判定拼齐，snapshot 的 mean_pressure 恒为 0，压力证据和候选管段
        # 定位会静默退化成 rank_demo_pipes 的默认值。
        messages = [
            ("DC01-IN", 4, 200.0 / (1.0 - rate), 0.42),
            ("DC01-PA", 1, 0.0, 0.42 - drop_a),
            ("DC01-PB", 1, 0.0, 0.41 - drop_b),
            ("DC01-TA", 4, 90.0, 0.41),
            ("DC01-TB", 4, 95.0, 0.41),
        ]
        for device_id, device_type, flow, pressure in messages:
            if omit_terminal_a and device_id.endswith("-TA"):
                continue
            message = FlowAggMessage(
                version="1.0",
                msg_id=str(msg_id),
                source="CPP",
                device_id=device_id,
                zone_id=1,
                device_type=device_type,
                agg_window_sec=300,
                avg_flow=flow,
                max_flow=flow * 1.02,
                avg_press=pressure,
                min_press=pressure - 0.01,
                max_press=pressure + 0.01,
                signal_type="FLOW_PRESS_AGG",
                abnormal_type="NONE",
                is_abnormal=False,
                collect_time=timestamp,
                data_source=3,
            )
            msg_id += 1
            candidate = analyzer.ingest(message)
            if candidate is not None and (
                include_unknown or candidate.event_type != "UNKNOWN"
            ):
                results.append(candidate)
    return results


def feed_zone(analyzer: LeakAnalyzer, rates: list[float]) -> list:
    """只改变产销差率、压力保持基线的便捷包装。"""
    return feed_windows(analyzer, [(rate, 0.0, 0.0) for rate in rates])


def inflow_message(index: int, flow: float) -> FlowAggMessage:
    """构造一条 DMA 进水表 FLOW_AGG；压力落差固定为演示常态值 0.06 MPa。"""
    return FlowAggMessage(
        version="1.0",
        msg_id=str(index),
        source="CPP",
        device_id="DC01-IN",
        zone_id=1,
        device_type=4,
        agg_window_sec=300,
        avg_flow=flow,
        max_flow=flow * 1.02,
        avg_press=0.42,
        min_press=0.36,
        max_press=0.43,
        signal_type="FLOW_PRESS_AGG",
        abnormal_type="NONE",
        is_abnormal=False,
        collect_time=datetime(2026, 1, 1) + timedelta(minutes=5 * index),
        data_source=3,
    )


GRADUAL_RAMP = [0.07, 0.065, 0.075, 0.07, 0.08] + [
    round(0.08 + 0.011 * step, 4) for step in range(1, 14)
]


class LeakAnalyzerTest(unittest.TestCase):
    def test_missing_terminal_a_never_builds_a_zone_baseline(self) -> None:
        analyzer = LeakAnalyzer(make_config())
        results = feed_windows(analyzer, [(0.07, 0.0, 0.0)] * 7, omit_terminal_a=True)
        self.assertEqual(results, [])
        self.assertNotIn(1, analyzer._last_zone_window)

    def test_unconfirmed_event_does_not_survive_collection_gap(self) -> None:
        analyzer = LeakAnalyzer(make_config())
        windows = [(rate, 0.0, 0.0) for rate in [0.07] * 8 + [0.29, 0.29]]
        self.assertTrue(feed_windows(LeakAnalyzer(make_config()), windows))
        self.assertEqual(feed_windows(analyzer, windows, gap_at=9), [])

    def test_normal_background_does_not_alarm(self) -> None:
        results = feed_zone(
            LeakAnalyzer(make_config()),
            [0.07, 0.065, 0.075, 0.07, 0.08, 0.072, 0.068, 0.075],
        )
        self.assertEqual(results, [])

    def test_gradual_leak_is_classified_as_gradual(self) -> None:
        results = feed_zone(LeakAnalyzer(make_config()), GRADUAL_RAMP)
        self.assertTrue(results)
        self.assertEqual(results[0].event_type, "GRADUAL")
        self.assertIn("DMA_BALANCE_RESIDUAL", results[0].reason_codes)
        # 本序列没有有效压力残差；不能凭产销差编造候选管段。
        self.assertEqual(results[0].rule_judgment.candidate_pipes, [])

    def test_gradual_leak_does_not_become_burst_after_one_low_window(self) -> None:
        # 来自混合演示的窗口轮廓：渐进区在 7.77% 后短暂回落至 4.94%，
        # 再爬到 12.23%。直接相减会误把这个回升当作 7.29 个百分点的阶跃。
        rates = [0.035] * 5 + [0.0417, 0.0337, 0.0361, 0.0568, 0.0777, 0.0494, 0.1223, 0.1456]
        results = feed_zone(LeakAnalyzer(make_config()), rates)
        self.assertTrue(results)
        self.assertTrue(all(candidate.event_type == "GRADUAL" for candidate in results))

    def test_burst_leak_is_classified_as_burst(self) -> None:
        results = feed_zone(
            LeakAnalyzer(make_config()),
            [0.07, 0.065, 0.075, 0.07, 0.08, 0.28, 0.28],
        )
        self.assertTrue(results)
        self.assertEqual(results[0].event_type, "BURST")
        self.assertIn("BALANCE_CHANGEPOINT", results[0].reason_codes)

    def test_burst_spanning_two_windows_is_not_locked_as_gradual(self) -> None:
        # 第一个窗口只包含少量爆管后样本，第二个窗口才看到完整阶跃。
        results = feed_zone(LeakAnalyzer(make_config()), [0.035] * 5 + [0.072, 0.22, 0.22])
        self.assertTrue(results)
        self.assertEqual(results[0].event_type, "BURST")
        self.assertIn("BALANCE_CHANGEPOINT", results[0].reason_codes)

    def test_pressure_step_alone_is_not_a_leak(self) -> None:
        """只有压力跳变、产销差没动时，不算漏损。

        旧实现里 pressure_score >= 0.65 单独就能定 BURST，调压动作或量测抖动
        都会被当成爆管；产销差才是判断“有没有漏”的主证据。
        """
        analyzer = LeakAnalyzer(make_config())
        windows = [(0.075, 0.0, 0.0)] * 10 + [(0.075, 0.09, 0.03)] * 4
        candidates = feed_windows(analyzer, windows, include_unknown=True)
        published = [analyzer.finalize_judgment(item, None) for item in candidates]
        self.assertEqual([item for item in published if item is not None], [])

    def test_deepseek_cannot_override_local_evidence(self) -> None:
        analyzer = LeakAnalyzer(make_config())
        candidates = feed_zone(
            analyzer,
            # 需要两个连续异常窗口才能通过发布去抖。
            [0.07, 0.065, 0.075, 0.07, 0.08, 0.28, 0.28],
        )
        self.assertTrue(candidates)
        candidate = candidates[0]
        ai_result = LeakJudgment(
            device_id="wrong-device",
            zone_id=99,
            leak_level=1,
            leak_location="模型随意位置",
            alarm_desc="模型随意描述",
            confidence=0.01,
            evidence_type="NIGHT_FLOW",
            suggest_action="建议现场复核",
            triggered_by="DEEPSEEK",
        )
        final = analyzer.finalize_judgment(candidate, ai_result)
        self.assertIsNotNone(final)
        self.assertEqual(final.zone_id, candidate.rule_judgment.zone_id)
        self.assertEqual(final.leak_location, candidate.rule_judgment.leak_location)
        self.assertEqual(final.confidence, candidate.rule_judgment.confidence)
        self.assertEqual(final.event_type, candidate.rule_judgment.event_type)
        self.assertEqual(final.candidate_pipes, candidate.rule_judgment.candidate_pipes)

    def test_alarm_payload_exposes_algorithm_provenance(self) -> None:
        payload = AiAlarmPayload(
            zone_id=1,
            device_id="DC01-IN",
            leak_level=2,
            leak_location="P-2",
            alarm_time=datetime(2026, 1, 1),
            alarm_desc="渐进式漏损",
            confidence=0.81,
            evidence_type="COMBINED",
            suggest_action="现场复核",
            event_type="GRADUAL",
            candidate_pipes=[{"pipeId": "P-2", "score": 1.0}],
            model_version="hybrid-v1",
        )
        data = payload.to_json_dict()
        self.assertEqual(data["eventType"], "GRADUAL")
        self.assertEqual(data["candidatePipes"][0]["pipeId"], "P-2")
        self.assertEqual(data["modelVersion"], "hybrid-v1")

    def test_pressure_residual_ranks_candidate_branch(self) -> None:
        candidates = rank_demo_pipes(1, {"PA": 0.08, "PB": 0.01})
        self.assertTrue(candidates)
        self.assertEqual(candidates[0].pipe_id, "P-4")
        self.assertTrue(all(0 <= item.score <= 1 for item in candidates))

    def test_legacy_flow_spike_flag_alone_is_ignored(self) -> None:
        analyzer = LeakAnalyzer(make_config())
        message = FlowAggMessage(
            version="1.0",
            msg_id="legacy-spike",
            source="CPP",
            device_id="DC01-IN",
            zone_id=1,
            device_type=4,
            agg_window_sec=300,
            avg_flow=220.0,
            max_flow=240.0,
            avg_press=0.42,
            min_press=0.41,
            max_press=0.43,
            signal_type="FLOW_PRESS_AGG",
            abnormal_type="FLOW_SPIKE",
            is_abnormal=True,
            collect_time=datetime(2026, 1, 1),
            data_source=3,
        )
        self.assertIsNone(analyzer.ingest(message))

    def test_normal_inflow_meter_is_not_a_leak(self) -> None:
        """回归：进水表常态就有约 300 m³/h，不能因为流量绝对值大就发布告警。

        旧实现用 avg_flow > 15 判定夜间流量偏高，叠加饱和的 IsolationForest
        得分后恒定得到 0.61 置信度，正常对照分区也会被生成抢修工单。
        """
        analyzer = LeakAnalyzer(make_config())
        published = []
        for index, flow in enumerate([300.0 + (4.0 if index % 2 else -4.0) for index in range(24)]):
            candidate = analyzer.ingest(inflow_message(index, flow))
            if candidate is not None and analyzer.finalize_judgment(candidate, None):
                published.append(candidate.rule_judgment.confidence)
        self.assertEqual(published, [])

    def test_steady_night_meter_has_no_night_flow_evidence(self) -> None:
        analyzer = LeakAnalyzer(make_config())
        history = [inflow_message(index, 300.0) for index in range(12)]
        judgment = analyzer._rule_judge(history[-1], history)
        self.assertNotEqual(judgment.evidence_type, EVIDENCE_NIGHT_FLOW)
        self.assertLess(judgment.confidence, 0.3)

    def test_night_flow_above_own_baseline_still_alarms(self) -> None:
        analyzer = LeakAnalyzer(make_config())
        history = [inflow_message(index, 300.0 + (index % 3) - 1) for index in range(12)]
        spike = inflow_message(12, 420.0)
        judgment = analyzer._rule_judge(spike, [*history, spike])
        self.assertEqual(judgment.evidence_type, EVIDENCE_NIGHT_FLOW)
        self.assertGreaterEqual(judgment.confidence, 0.3)

    def test_event_type_is_stable_within_one_leak(self) -> None:
        """同一处漏损跨多次发布时，事件类型不能自己翻转。

        真机实测过：同一分区 6 分钟内先报 BURST 后报 GRADUAL。原因是发布后去抖计数
        归零，下一轮重新评估时变化点已不在当前窗口。
        """
        analyzer = LeakAnalyzer(make_config())
        rates = [0.07, 0.065, 0.075, 0.07, 0.08] + [0.28] * 10
        candidates = feed_windows(analyzer, [(rate, 0.0, 0.0) for rate in rates])
        types = {
            item.event_type
            for item in candidates
            if analyzer.finalize_judgment(item, None) is not None
        }
        self.assertEqual(types, {"BURST"})

    def test_ml_score_does_not_saturate_on_quiet_readings(self) -> None:
        """回归：旧的 5%~95% 分位归一会在纯噪声窗口里把近三成普通读数打成 >=0.6。"""
        analyzer = LeakAnalyzer(make_config())
        rng = np.random.default_rng(7)
        quiet = np.column_stack(
            [
                200.0 + rng.normal(0.0, 5.0, 19),
                (200.0 + rng.normal(0.0, 5.0, 19)) * 1.02,
                0.42 + rng.normal(0.0, 0.01, 19),
                0.41 + rng.normal(0.0, 0.01, 19),
            ]
        )
        scores = [analyzer._forest_score(quiet, row) for row in quiet]
        self.assertLess(max(scores), 1.0)
        self.assertLess(sum(1 for score in scores if score >= 0.6), 2)

        shifted = analyzer._forest_score(quiet, np.array([268.0, 273.0, 0.365, 0.356]))
        self.assertGreater(shifted, float(np.median(scores)))

    def test_ml_score_abstains_without_informative_features(self) -> None:
        """压力计的流量列恒为 0，只剩两个近乎共线性的压力维度，辅助模型应弃权。"""
        analyzer = LeakAnalyzer(make_config())
        rng = np.random.default_rng(11)
        pressure = np.column_stack(
            [
                np.zeros(19),
                np.zeros(19),
                0.42 + rng.normal(0.0, 0.002, 19),
                0.41 + rng.normal(0.0, 0.002, 19),
            ]
        )
        self.assertEqual(analyzer._forest_score(pressure, pressure[-1]), 0.0)


if __name__ == "__main__":
    unittest.main()
