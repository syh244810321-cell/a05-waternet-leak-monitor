"""离线演示 Python AI 算法，不启动数据库、Java 或 ZeroMQ。"""

from __future__ import annotations

from datetime import datetime, timedelta

from waternet_ai.config import AppConfig
from waternet_ai.leak_analyzer import LeakAnalyzer
from waternet_ai.models import FlowAggMessage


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


def run_case(rates: list[float]) -> tuple[int, object] | None:
    analyzer = LeakAnalyzer(make_config())
    base = datetime(2026, 1, 1)
    msg_id = 0
    for index, rate in enumerate(rates):
        timestamp = base + timedelta(minutes=5 * index)
        # 顺序与 C++ 实际发布顺序一致（pg_reader 按 device_id 排序）：IN, PA, PB, TA, TB。
        # 末梢表若排在压力计之前，窗口会在压力到达前就判定拼齐，mean_pressure 恒为 0，
        # 候选管段会静默退化成 rank_demo_pipes 的默认值。
        # 压力随注入泄漏率下降，与 IOT-Simulate/iot_sim.py 的模型保持一致。
        drop = 0.32 * max(0.0, rate - 0.07)
        messages = [
            ("DC01-IN", 4, 200.0 / (1.0 - rate), 0.42 - drop),
            ("DC01-PA", 1, 0.0, 0.42 - drop),
            ("DC01-PB", 1, 0.0, 0.41 - drop),
            ("DC01-TA", 4, 90.0, 0.41),
            ("DC01-TB", 4, 95.0, 0.41),
        ]
        for device_id, device_type, flow, pressure in messages:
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
            if candidate is None or candidate.event_type == "UNKNOWN":
                continue
            # 必须过 finalize_judgment：只看候选会让演示输出比真机更乐观，
            # min_confidence_to_publish 拦掉的那部分在真实系统里不会发出来。
            judgment = analyzer.finalize_judgment(candidate, None)
            if judgment is not None:
                return index, judgment
    return None


def main() -> int:
    # 渐进式跨 13 个窗口爬坡（每窗约 +1.1 个百分点），与 start-algorithm-demo.ps1
    # 的 600 秒爬坡一致。若只给 4 个窗口，13 个百分点的涨幅在噪声判据下本身就是
    # 一次跳变，演示名称与输出结论会自相矛盾。
    gradual = [0.07, 0.065, 0.075, 0.07, 0.08] + [
        round(0.08 + 0.011 * step, 4) for step in range(1, 14)
    ]
    cases = {
        "normal": [0.07, 0.065, 0.075, 0.07, 0.08, 0.072, 0.068, 0.075],
        "gradual": gradual,
        "burst": [0.07, 0.065, 0.075, 0.07, 0.08, 0.28, 0.28],
    }

    print("WaterNet Python AI 算法离线演示")
    print("输入：DMA进水/末梢流量 + 压力；输出：事件类型、置信度、候选管段")
    print("=" * 64)
    for name, rates in cases.items():
        result = run_case(rates)
        if result is None:
            print(f"[{name:7}] 结果：正常，无告警")
            continue
        window_index, judgment = result
        pipes = ", ".join(
            str(item.get("pipeId")) for item in judgment.candidate_pipes
        )
        print(
            f"[{name:7}] 结果：{judgment.event_type}，"
            f"第 {window_index + 1} 个窗口触发，"
            f"confidence={judgment.confidence:.2f}，候选管段={pipes}"
        )
        print(f"          详情：{judgment.alarm_desc}")
    print("=" * 64)
    print("说明：这是可复现离线演示；接入完整系统后，AI_ALARM 会推送到 Java 看板。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
