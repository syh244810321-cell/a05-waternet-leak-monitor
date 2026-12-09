"""
AI 研判流水线：串联 ZMQ 订阅 → 漏损分析 → Deepseek → ZMQ 发布。

线程模型：
  - 主线程：信号处理与优雅退出
  - ZMQ SUB 线程：接收 FLOW_AGG，回调 _on_flow_agg（同步处理，避免竞态）
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from waternet_ai.acoustic_worker import AcousticWorker
from waternet_ai.config import AppConfig
from waternet_ai.deepseek_client import DeepseekClient
from waternet_ai.leak_analyzer import LeakAnalyzer
from waternet_ai.models import FlowAggMessage, LeakJudgment
from waternet_ai.zmq_publisher import AiAlarmPublisher
from waternet_ai.zmq_subscriber import FlowAggSubscriber

logger = logging.getLogger(__name__)


class AiPipeline:
    """漏损 AI 研判主管道。"""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._analyzer = LeakAnalyzer(config)
        start_file = os.getenv("SWN_COLLECTION_START_FILE")
        self._collection_start_file = Path(start_file) if start_file else None
        self._collection_start = None
        self._deepseek = DeepseekClient(config)
        self._publisher = AiAlarmPublisher(config)
        self._subscriber = FlowAggSubscriber(config, self._on_flow_agg)
        # 声学定位与产销差研判节奏差两个数量级（秒级 vs 分钟级），独立线程跑
        self._acoustic = AcousticWorker()
        self._lock = threading.Lock()
        self._stats = {"received": 0, "candidates": 0, "published": 0, "acoustic": 0}

    @property
    def stats(self) -> dict[str, int]:
        return dict(self._stats)

    def start(self) -> None:
        """启动订阅并开始接收 FLOW_AGG。"""
        mode = "Deepseek+规则" if self._deepseek.available else "仅规则兜底"
        logger.info("AI 研判管道启动 mode=%s", mode)
        self._subscriber.start()
        self._acoustic.start()

    def stop(self) -> None:
        """释放全部资源。"""
        self._acoustic.stop()
        self._subscriber.stop()
        self._publisher.close()
        self._deepseek.close()
        logger.info(
            "AI 研判管道已停止 stats received=%d candidates=%d published=%d acoustic=%d",
            self._stats["received"],
            self._stats["candidates"],
            self._stats["published"],
            self._stats["acoustic"],
        )

    def _enrich_with_acoustic(self, judgment: LeakJudgment) -> None:
        """用声学定位结果精化告警位置。

        产销差那条链路只能给出「某条候选管段」，声学互相关能给出**距起点多少米**。
        这里只做两件事，都不改变告警的成立与否（决定权仍在产销差判据）：

        1. 把声学确认的管段排到 `candidate_pipes` 首位
        2. 在 `leak_location` 后面追加精确里程

        声学结果不稳定（未通过多帧一致性）时什么都不做 —— 宁可保持粗定位，
        也不要贴一个没验证过的坐标上去。
        """
        location = self._acoustic.latest_stable(judgment.zone_id)
        if location is None:
            return

        pipes = list(judgment.candidate_pipes)
        matched = next((item for item in pipes if item.get("pipeId") == location.pipe_no), None)
        if matched is not None:
            pipes.remove(matched)
            pipes.insert(0, {
                **matched,
                "score": 1.0,
                "evidence": f"声学互相关定位（时延 {location.delay_ms:+.2f} ms）",
            })
        elif pipes:
            # 复用现有条目的字段结构，保证 Java 侧解析一致
            pipes.insert(0, {
                **pipes[0],
                "pipeId": location.pipe_no,
                "score": 1.0,
                "evidence": "声学互相关定位",
            })
        judgment.candidate_pipes = pipes
        judgment.leak_location = (
            f"{judgment.leak_location}；声学相关定位 {location.pipe_no} 管段 "
            f"里程 {location.position_m:.1f} m（置信度 {location.confidence:.2f}）"
        )
        self._stats["acoustic"] += 1

    def _accept_collection_window(self, message: FlowAggMessage) -> bool:
        start_file = self._collection_start_file
        if start_file is None:
            return True
        try:
            now = int(time.time())
            expires = int(start_file.with_name("collect-until").read_text().strip())
            started = int(start_file.read_text().strip())
        except (OSError, ValueError):
            return False
        if not (0 < started <= now < expires <= now + 45):
            return False
        # 聚合窗口必须完整落在本轮，避免刚重启时捎带上轮样本。
        if message.collect_time.timestamp() < started + message.agg_window_sec:
            return False
        if started != self._collection_start:
            self._analyzer = LeakAnalyzer(self._config)
            self._collection_start = started
            logger.info("漏损研判基线已按采集轮次重置 start=%s", started)
        return True

    def _on_flow_agg(self, message: FlowAggMessage) -> None:
        """FLOW_AGG 消息回调（在 SUB 线程中执行）。"""
        with self._lock:
            self._stats["received"] += 1
            if not self._accept_collection_window(message):
                return
            candidate = self._analyzer.ingest(message)
            if candidate is None:
                return
            self._stats["candidates"] += 1

            history = self._analyzer.get_history(message.device_id)
            ai_result = self._deepseek.analyze_leak(
                message,
                history,
                rule_hint=candidate.rule_judgment,
            )
            final = self._analyzer.finalize_judgment(candidate, ai_result)
            if final is None:
                return

            # 告警成立与否由产销差判据决定，声学只负责把位置说细
            self._enrich_with_acoustic(final)

            ok = self._publisher.publish(final, alarm_time=datetime.now())
            if ok:
                self._stats["published"] += 1
                self._analyzer.mark_published(message)
