#!/usr/bin/env python3
"""
WaterNet Python AI 研判模块主入口（第四阶段 2）。

功能：
  1. Deepseek API 鉴权调用（漏损智能研判）
  2. ZeroMQ 订阅 C++ FLOW_AGG 聚合数据
  3. 规则引擎 + scikit-learn 异常检测预筛选
  4. ZeroMQ 推送 AI_ALARM 至 Java 后端（自动生成抢修工单）

运行方式（在 ai-python 目录）：
  uv run python main.py
  或
  .venv\\Scripts\\python.exe main.py

联调顺序：
  1. PostgreSQL → 2. IoT 模拟器 → 3. Java 后端 → 4. C++ 引擎 → 5. 本模块
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading

from waternet_ai.config import AppConfig
from waternet_ai.pipeline import AiPipeline
from waternet_ai.photo_http import PhotoInspectionServer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("main")

_STOP = threading.Event()


def _on_signal(signum: int, _frame: object) -> None:
    logger.info("收到退出信号 (%s)，正在优雅关闭...", signum)
    _STOP.set()


def main() -> int:
    print("=" * 64)
    print(" WaterNet Python AI 研判模块 v1.0")
    print(" 功能：Deepseek 漏损研判 / ZMQ 订阅 / AI_ALARM 推送")
    print("=" * 64)

    config = AppConfig.load()
    key_hint = (
        f"{config.deepseek_api_key[:8]}...{config.deepseek_api_key[-4:]}"
        if len(config.deepseek_api_key) > 12
        else ("（未配置）" if not config.deepseek_api_key else "（已配置）")
    )
    logger.info(
        "配置: ZMQ_SUB=%s ZMQ_PUB=%s Deepseek=%s model=%s key=%s",
        config.zmq_sub_connect,
        config.zmq_pub_bind,
        "启用" if config.deepseek_enabled and config.deepseek_api_key else "禁用",
        config.deepseek_model,
        key_hint,
    )

    pipeline = AiPipeline(config)
    photo_server: PhotoInspectionServer | None = None
    if os.getenv("PHOTO_AI_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}:
        try:
            photo_server = PhotoInspectionServer(
                host=os.getenv("PHOTO_AI_HOST", "127.0.0.1"),
                port=int(os.getenv("PHOTO_AI_PORT", "8092")),
            )
            photo_server.start()
        except OSError as exc:
            logger.warning("照片质检 HTTP 启动失败，Java 将使用待复核兜底: %s", exc)

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    try:
        pipeline.start()
        logger.info("管道运行中，按 Ctrl+C 退出...")
        while not _STOP.wait(1.0):
            pass
    except KeyboardInterrupt:
        logger.info("键盘中断，退出中...")
    finally:
        if photo_server is not None:
            photo_server.stop()
        pipeline.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
