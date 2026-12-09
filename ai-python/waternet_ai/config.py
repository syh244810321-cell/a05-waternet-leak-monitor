"""
运行时配置加载。

读取顺序：
  1. config/ai.env（模块参数）
  2. apikey.env（Deepseek API Key，不入库）
  3. 环境变量覆盖（便于容器/CI 注入）
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# 项目根目录（ai-python/）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Deepseek 官方推荐模型（deepseek-chat 已逐步弃用，由 v4-flash 替代）
DEFAULT_DEEPSEEK_MODEL = "deepseek-v4-flash"


def _env_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    return int(raw) if raw is not None else default


def _env_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    return float(raw) if raw is not None else default


@dataclass(frozen=True, slots=True)
class AppConfig:
    """AI 模块全部可配置项。"""

    # ── Deepseek API ────────────────────────────────────────
    deepseek_api_key: str
    deepseek_base_url: str
    deepseek_model: str
    deepseek_timeout_sec: float
    deepseek_enabled: bool

    # ── ZeroMQ ──────────────────────────────────────────────
    zmq_sub_connect: str
    zmq_pub_bind: str
    zmq_recv_timeout_ms: int
    zmq_snd_hwm: int

    # ── 研判策略 ────────────────────────────────────────────
    analysis_buffer_size: int
    anomaly_contamination: float
    min_confidence_to_publish: float
    alarm_cooldown_sec: int
    rule_only_fallback: bool

    @classmethod
    def load(cls, project_root: Path | None = None) -> AppConfig:
        root = project_root or PROJECT_ROOT

        # 1. 通用参数（不含敏感信息）
        load_dotenv(root / "config" / "ai.env", override=False)
        # 2. API Key 必须覆盖 ai.env 中的空占位符（override=True）
        load_dotenv(root / "apikey.env", override=True)

        api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        # 显式配置 DEEPSEEK_ENABLED 时尊重配置；否则按 Key 是否存在自动启用
        deepseek_enabled = _env_bool("DEEPSEEK_ENABLED", bool(api_key))

        return cls(
            deepseek_api_key=api_key,
            deepseek_base_url=os.getenv(
                "DEEPSEEK_BASE_URL", "https://api.deepseek.com"
            ).rstrip("/"),
            deepseek_model=os.getenv("DEEPSEEK_MODEL", DEFAULT_DEEPSEEK_MODEL),
            deepseek_timeout_sec=_env_float("DEEPSEEK_TIMEOUT_SEC", 30.0),
            deepseek_enabled=deepseek_enabled,
            zmq_sub_connect=os.getenv("ZMQ_SUB_CONNECT", "tcp://127.0.0.1:5555"),
            zmq_pub_bind=os.getenv("ZMQ_PUB_BIND", "tcp://127.0.0.1:5556"),
            zmq_recv_timeout_ms=_env_int("ZMQ_RECV_TIMEOUT_MS", 1000),
            zmq_snd_hwm=_env_int("ZMQ_SND_HWM", 1000),
            analysis_buffer_size=_env_int("ANALYSIS_BUFFER_SIZE", 20),
            anomaly_contamination=_env_float("ANOMALY_CONTAMINATION", 0.15),
            min_confidence_to_publish=_env_float("MIN_CONFIDENCE_TO_PUBLISH", 0.55),
            alarm_cooldown_sec=_env_int("ALARM_COOLDOWN_SEC", 300),
            rule_only_fallback=_env_bool("RULE_ONLY_FALLBACK", True),
        )
