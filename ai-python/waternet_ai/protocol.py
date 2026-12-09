"""
跨语言 ZeroMQ JSON 协议常量（v1.0）。

与 Java {@code ZmqMessageProtocol}、C++ {@code zmq_publisher.h} 严格对齐。
"""

from __future__ import annotations

# ── 协议版本 ────────────────────────────────────────────────
VERSION = "1.0"
DATETIME_PATTERN = "%Y-%m-%d %H:%M:%S"

# ── ZMQ 主题 ───────────────────────────────────────────────
TOPIC_FLOW_AGG = "FLOW_AGG"
TOPIC_AI_ALARM = "AI_ALARM"

# ── 来源标识 ───────────────────────────────────────────────
SOURCE_CPP = "CPP"
SOURCE_PYTHON = "PYTHON"

# ── C++ 信号类型 ─────────────────────────────────────────────
SIGNAL_FLOW_PRESS_AGG = "FLOW_PRESS_AGG"

# ── 异常类型（C++ FLOW_AGG） ─────────────────────────────────
ABNORMAL_NONE = "NONE"
ABNORMAL_PRESS_LOW = "PRESS_LOW"
ABNORMAL_PRESS_HIGH = "PRESS_HIGH"
ABNORMAL_FLOW_SPIKE = "FLOW_SPIKE"
ABNORMAL_FLOW_PRESS = "FLOW_PRESS"

# ── AI 证据类型（AI_ALARM） ──────────────────────────────────
EVIDENCE_NIGHT_FLOW = "NIGHT_FLOW"
EVIDENCE_NOISE = "NOISE"
EVIDENCE_COMBINED = "COMBINED"

VALID_EVIDENCE_TYPES = frozenset({EVIDENCE_NIGHT_FLOW, EVIDENCE_NOISE, EVIDENCE_COMBINED})

# ── 值域（与 PostgreSQL CHECK / Java 校验对齐） ───────────────
FLOW_MAX = 500.0
PRESS_MIN = 0.0
PRESS_MAX = 1.6
LEAK_LEVEL_MIN = 1
LEAK_LEVEL_MAX = 3
CONFIDENCE_MAX = 1.0
