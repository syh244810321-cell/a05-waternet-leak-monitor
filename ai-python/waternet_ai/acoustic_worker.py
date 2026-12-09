"""声学定位后台线程：持续消费声学帧留痕，产出稳定的漏点位置。

## 为什么是独立线程

压力/产销差那条链路的节奏是**分钟级**（要 5 个 DMA 窗口建基线，首告警 6~9 分钟），
而声学互相关是**秒级**的（每 5 秒一帧波形）。两者节奏差两个数量级，
硬塞进 `LeakAnalyzer` 的 ingest 回调只会互相拖累，所以拆成独立线程。

## 它做什么

1. 增量读取 `local-runtime/acoustic-frames.jsonl`（模拟器成对写出的双传感器波形）
2. 按分区保留最近若干帧
3. 每轮调用 `stable_location()` 做**多帧一致性判定** ——
   只有连续多帧解出同一位置才认，单帧的相关峰不作数（见 `acoustic_localizer` 模块头）
4. 结果写 `local-runtime/acoustic-locations.jsonl`，并通过 `latest_stable()` 供
   `AiPipeline` 在发布告警时取用

## 与告警的关系

声学定位**不单独发布告警** —— 那会和产销差那条链路重复建单。
它只负责把已发布告警的 `leakLocation` 从"某条候选管段"精化到"距起点多少米"。
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from waternet_ai.acoustic_localizer import (
    AcousticLocation,
    localize_frames,
    stable_location,
)

logger = logging.getLogger(__name__)

DEFAULT_FRAMES_PATH = (
    Path(__file__).resolve().parent.parent.parent / "local-runtime" / "acoustic-frames.jsonl"
)
DEFAULT_RESULTS_PATH = (
    Path(__file__).resolve().parent.parent.parent / "local-runtime" / "acoustic-locations.jsonl"
)

# 每个分区保留的帧数：至少够 min_frames（3）+ 余量
FRAMES_PER_ZONE = 8
DEFAULT_POLL_SEC = 5.0


class AcousticWorker:
    """后台消费声学帧，维护各分区最新的稳定定位结果。"""

    def __init__(
        self,
        frames_path: Path = DEFAULT_FRAMES_PATH,
        results_path: Path = DEFAULT_RESULTS_PATH,
        poll_sec: float = DEFAULT_POLL_SEC,
    ) -> None:
        self._frames_path = Path(frames_path)
        self._results_path = Path(results_path)
        self._poll_sec = poll_sec
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._offset = 0                       # 已读到的字节位置
        self._frames: dict[int, list[dict]] = {}
        self._stable: dict[int, AcousticLocation] = {}
        self._last_written: dict[int, float] = {}   # zone -> 上次落盘的位置
        self._accepted = 0

    # ── 生命周期 ────────────────────────────────────────────
    def start(self) -> None:
        # 只处理**本进程启动之后**新增的帧。
        #
        # 留痕文件是追加写的，跨轮次会累积（演示脚本只归档 ground-truth / ai-alarms，
        # 不碰这个文件）。不跳过历史内容的话，上一轮演示的帧会被当成本轮数据
        # 参与多帧一致性判定 —— 因为"同一位置连续多帧"这个判据对旧帧同样成立，
        # 结果会直接给出一个**看起来合理但已经过期**的漏点位置。
        # 把读指针顶到文件末尾，比按 runId 过滤更简单、也不会漏掉边界情况。
        try:
            if self._frames_path.exists():
                self._offset = self._frames_path.stat().st_size
                logger.info(
                    "声学帧留痕已有 %d 字节，跳过历史内容，只处理启动后新增的帧",
                    self._offset,
                )
        except OSError:
            self._offset = 0

        self._thread = threading.Thread(target=self._loop, name="acoustic-worker", daemon=True)
        self._thread.start()
        logger.info("声学定位线程已启动 frames=%s", self._frames_path)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        logger.info("声学定位线程已停止，累计发布稳定定位 %d 条", self._accepted)

    # ── 对外查询 ────────────────────────────────────────────
    def latest_stable(self, zone_id: int) -> AcousticLocation | None:
        """取该分区最新的**已通过多帧一致性判定**的定位；没有则返回 None。"""
        with self._lock:
            return self._stable.get(zone_id)

    @property
    def accepted(self) -> int:
        return self._accepted

    # ── 主循环 ──────────────────────────────────────────────
    def _loop(self) -> None:
        while not self._stop.wait(self._poll_sec):
            try:
                self._tick()
            except Exception as exc:                     # noqa: BLE001
                logger.warning("声学定位轮询异常: %s", exc)

    def _read_new_lines(self) -> list[dict]:
        """从上次读到的位置继续读，避免每轮重复解析整个文件。"""
        if not self._frames_path.exists():
            return []
        size = self._frames_path.stat().st_size
        if size < self._offset:            # 文件被轮转/清空，从头再来
            self._offset = 0
            self._frames.clear()
        if size == self._offset:
            return []

        with self._frames_path.open("r", encoding="utf-8") as source:
            source.seek(self._offset)
            lines = source.readlines()
            self._offset = source.tell()

        records = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return records

    def _tick(self) -> None:
        new_records = self._read_new_lines()
        if new_records:
            for record in new_records:
                zone = int(record.get("zoneId", 0))
                bucket = self._frames.setdefault(zone, [])
                bucket.append(record)
                if len(bucket) > FRAMES_PER_ZONE:
                    del bucket[: len(bucket) - FRAMES_PER_ZONE]

        for zone, frames in list(self._frames.items()):
            locations = localize_frames(frames, latest_only=False)
            result = stable_location(locations)
            if result is None:
                continue

            with self._lock:
                previous = self._stable.get(zone)
                self._stable[zone] = result
            # 位置没有明显变化就不重复落盘
            last = self._last_written.get(zone)
            if last is not None and abs(last - result.position_m) < 1.0:
                continue
            self._last_written[zone] = result.position_m
            self._accepted += 1
            self._write(result)
            logger.info(
                "声学定位 zone=%d 管段 %s 里程 %.2f m 置信度 %.2f（%s）",
                zone, result.pipe_no, result.position_m, result.confidence, result.evidence,
            )

    def _write(self, result: AcousticLocation) -> None:
        try:
            self._results_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {**result.to_dict(), "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            with self._results_path.open("a", encoding="utf-8") as sink:
                sink.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except OSError as exc:
            logger.warning("声学定位结果写入失败: %s", exc)
