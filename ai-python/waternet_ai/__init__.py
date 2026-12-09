"""
WaterNet Python AI 研判模块（第四阶段 2）。

职责：
  - 订阅 C++ 引擎 FLOW_AGG 聚合数据（ZeroMQ SUB）
  - 结合规则引擎 + scikit-learn 异常检测 + Deepseek API 进行漏损研判
  - 推送 AI_ALARM 预警至 Java 后端（ZeroMQ PUB）
"""

from waternet_ai.config import AppConfig

__all__ = ["AppConfig"]
