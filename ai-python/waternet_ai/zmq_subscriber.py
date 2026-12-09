"""
ZeroMQ SUB 客户端：订阅 C++ FLOW_AGG 聚合数据。

连接 C++ PUB 端（默认 tcp://127.0.0.1:5555），解析两帧消息（Topic + JSON Body），
回调上层 pipeline 处理。
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Callable

import zmq

from waternet_ai.config import AppConfig
from waternet_ai.models import FlowAggMessage
from waternet_ai.protocol import SOURCE_CPP, TOPIC_FLOW_AGG, VERSION

logger = logging.getLogger(__name__)

MessageCallback = Callable[[FlowAggMessage], None]


class FlowAggSubscriber:
    """FLOW_AGG 主题订阅器（后台守护线程）。"""

    def __init__(
        self,
        config: AppConfig,
        on_message: MessageCallback,
    ) -> None:
        self._config = config
        self._on_message = on_message
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._context: zmq.Context | None = None
        self._socket: zmq.Socket | None = None

    def start(self) -> None:
        """启动订阅线程。"""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._listen_loop, name="zmq-flow-sub", daemon=True)
        self._thread.start()
        logger.info("FLOW_AGG 订阅线程已启动 connect=%s", self._config.zmq_sub_connect)

    def stop(self) -> None:
        """优雅停止订阅。"""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3.0)
        self._close_socket()
        logger.info("FLOW_AGG 订阅线程已停止")

    def _listen_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._connect()
                self._receive_loop()
            except zmq.ZMQError as exc:
                if self._stop.is_set():
                    break
                logger.error("ZMQ 订阅异常，5s 后重连: %s", exc)
                self._close_socket()
                self._stop.wait(5.0)
            except Exception as exc:
                if self._stop.is_set():
                    break
                logger.exception("订阅循环未预期异常: %s", exc)
                self._close_socket()
                self._stop.wait(3.0)

    def _connect(self) -> None:
        self._close_socket()
        self._context = zmq.Context()
        self._socket = self._context.socket(zmq.SUB)
        self._socket.setsockopt(zmq.RCVTIMEO, self._config.zmq_recv_timeout_ms)
        self._socket.setsockopt(zmq.LINGER, 0)
        self._socket.connect(self._config.zmq_sub_connect)
        self._socket.setsockopt_string(zmq.SUBSCRIBE, TOPIC_FLOW_AGG)
        logger.info("ZMQ SUB 已连接: %s topic=%s", self._config.zmq_sub_connect, TOPIC_FLOW_AGG)

    def _receive_loop(self) -> None:
        assert self._socket is not None
        while not self._stop.is_set():
            try:
                topic_frame = self._socket.recv()
                body_frame = self._socket.recv()
            except zmq.Again:
                continue

            topic = topic_frame.decode("utf-8")
            if topic != TOPIC_FLOW_AGG:
                logger.debug("忽略非 FLOW_AGG 主题: %s", topic)
                continue

            body = body_frame.decode("utf-8")
            message = self._parse_body(body)
            if message is not None:
                self._on_message(message)

    def _parse_body(self, body: str) -> FlowAggMessage | None:
        try:
            data = json.loads(body)
            if data.get("version") != VERSION:
                logger.warning("FLOW_AGG 协议版本不支持: %s", data.get("version"))
                return None
            if data.get("source") != SOURCE_CPP:
                logger.warning("FLOW_AGG 来源非法: %s", data.get("source"))
                return None
            return FlowAggMessage.from_json_dict(data)
        except (json.JSONDecodeError, KeyError, ValueError) as exc:
            logger.warning("FLOW_AGG JSON 解析失败: %s body=%s", exc, body[:120])
            return None

    def _close_socket(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        if self._context is not None:
            self._context.term()
            self._context = None
