#!/usr/bin/env python3
"""
智慧水务 IoT 设备纯 Python 模拟器。

单进程多线程同时提供：
  1. 内置 MQTT Broker（替代 EMQ X，端口 1883）
  2. MQTT 无线设备发布（压力计 + 噪声记录仪）
  3. Modbus TCP 从站（电磁流量计，端口 5020）

运行方式（在 IOT-Simulate 目录）：
  uv run python iot_sim.py
  或
  .venv\\Scripts\\python.exe iot_sim.py

联调顺序：
  1. 本脚本 → 2. Java 后端 → 3. Vue 前端看板
"""

from __future__ import annotations

import base64
import json
import logging
import os
import random
import signal
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt
from pymodbus.server import StartTcpServer
from pymodbus.simulator import DataType, SimData, SimDevice

import acoustic_sim
import demo_network
from mqtt_broker import MinimalMqttBroker
from sim_config import (
    ACOUSTIC_FS_HZ,
    ACOUSTIC_PIPE_BY_ZONE,
    ACOUSTIC_SENSOR_PAIR,
    ACOUSTIC_SPEED_MPS,
    DATETIME_PATTERN,
    FLOW_MAX,
    FLOW_MIN,
    MODBUS_DEVICES,
    MODBUS_FLOW_SCALE,
    MODBUS_HOST,
    MODBUS_PORT,
    MODBUS_PRESS_SCALE,
    MQTT_DEVICES,
    MQTT_HOST,
    MQTT_PORT,
    MQTT_TOPIC_PREFIX,
    MQTT_TOPIC_SUFFIX,
    NOISE_DB_MAX,
    NOISE_DB_MIN,
    NOISE_FREQ_MAX,
    NOISE_FREQ_MIN,
    PRESS_MAX,
    PRESS_MIN,
    PROTOCOL_VERSION,
    PUBLISH_INTERVAL_SEC,
    SIM_LEAK_MAX_RATE,
    SIM_LEAK_RAMP_SEC,
    SIM_LEAK_START_AFTER_SEC,
    SIM_LEAK_ZONE_ID,
    SIM_SCENARIO,
    SIM_SCENARIO_ZONES,
    ZONE_DEFAULT_MAX_RATE,
    acoustic_sensor_positions_m,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("iot_sim")

# 全局停止标志
_STOP = threading.Event()

# unit_id -> (flow_raw, press_raw)；由刷新线程写入，SimDevice.action 在每次读请求时同步到运行时寄存器
_register_cache: dict[int, tuple[int, int]] = {}
_SIM_STARTED_AT = time.monotonic()


# ── 数据生成 ────────────────────────────────────────────────


def _now_str() -> str:
    return datetime.now().strftime(DATETIME_PATTERN)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _injected_leak_rate(zone_id: int) -> float:
    """返回某个DMA当前注入的泄漏率；未注入（normal/预热期）返回 0。

    mixed 场景下每个分区有独立的场景类型（1=gradual, 2=burst, 未列出=normal）。
    """
    scenario = SIM_SCENARIO
    if SIM_SCENARIO == "mixed":
        scenario = SIM_SCENARIO_ZONES.get(zone_id, "normal")
    if scenario not in {"gradual", "burst"}:
        return 0.0

    elapsed = time.monotonic() - _SIM_STARTED_AT
    if elapsed < SIM_LEAK_START_AFTER_SEC:
        return 0.0
    if scenario == "burst":
        return SIM_LEAK_MAX_RATE

    progress = _clamp(
        (elapsed - SIM_LEAK_START_AFTER_SEC) / max(SIM_LEAK_RAMP_SEC, 1.0),
        0.0,
        1.0,
    )
    return SIM_LEAK_MAX_RATE * progress


def _loss_rate(zone_id: int) -> float:
    """返回某个DMA当前的背景损耗或注入泄漏率。"""
    # 背景损耗保持在窄范围内，避免把正常随机波动伪装成泄漏标签。
    # 2%~5%：贴近真实产销差正常水平下限，与检测基线保持距离，
    # 避免正常随机波动被误判为较重/严重漏损（只有注入泄漏时才告警）。
    rate = random.uniform(0.02, 0.05)
    injected = _injected_leak_rate(zone_id)
    return max(rate, injected)


# ── 注入真值留痕 ───────────────────────────────────────────────
# 回测需要知道“哪一刻、哪个分区、注入了多大泄漏率”才能算误报率、检出率和提前量。
# 这些信息模拟器本来就知道，落盘一份即可，不必引入外部数据集或人工标注。
GROUND_TRUTH_PATH = Path(
    os.getenv("SWN_GROUND_TRUTH")
    or Path(__file__).resolve().parent.parent / "local-runtime" / "ground-truth.jsonl"
)
# 与 ai-python 的告警留痕共用同一个演示轮次标识。优先取演示脚本下发的环境变量；
# 手动分别启动时，由模拟器（联调顺序里总是最先起）把标识写进共享文件，AI 再去读，
# 这样不经过 start-algorithm-demo.ps1 也能把真值和告警对上。
_RUN_ID = (
    os.getenv("SWN_DEMO_RUN_ID")
    or f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
)
RUN_ID_MARKER = GROUND_TRUTH_PATH.parent / ".current-run-id"


def _publish_run_id() -> None:
    try:
        GROUND_TRUTH_PATH.parent.mkdir(parents=True, exist_ok=True)
        RUN_ID_MARKER.write_text(_RUN_ID, encoding="utf-8")
    except OSError as exc:
        logger.warning("轮次标识写入失败，回测将无法按轮过滤: %s", exc)


_publish_run_id()
_ground_truth_last: dict[int, float] = {}
_ground_truth_lock = threading.Lock()


def _record_ground_truth(zone_id: int) -> None:
    """泄漏率发生变化时补一条记录，避免按发布周期高频重复写盘。"""
    rate = round(_injected_leak_rate(zone_id), 4)
    if _ground_truth_last.get(zone_id) == rate:
        return
    _ground_truth_last[zone_id] = rate
    scenario = (
        SIM_SCENARIO_ZONES.get(zone_id, "normal")
        if SIM_SCENARIO == "mixed"
        else SIM_SCENARIO
    )
    record = {
        "runId": _RUN_ID,
        "zoneId": zone_id,
        "scenario": scenario.strip().lower(),
        "leakRate": rate,
        "at": datetime.now().strftime(DATETIME_PATTERN),
        # 管段级真值：没有它就无法评估定位精度（回测脚本原先因此拒绝输出 Top-k）。
        # 只在有泄漏时写，避免把"无漏损"也标成漏在 P-2 上。
        "pipeNo": demo_network.leak_pipe_for_zone(zone_id) if rate > 0.0 else "",
        # 里程只对声学覆盖的那条管段有意义；漏在别的管段时声学解不出位置
        "leakPosM": (
            round(acoustic_sim.resolve_leak_position_m(zone_id), 2)
            if rate > 0.0
            and demo_network.leak_pipe_for_zone(zone_id)
            == ACOUSTIC_PIPE_BY_ZONE.get(zone_id)
            else None
        ),
    }
    try:
        GROUND_TRUTH_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _ground_truth_lock, GROUND_TRUTH_PATH.open("a", encoding="utf-8") as sink:
            sink.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.warning("注入真值写入失败: %s", exc)


# DMA 压力常态基线：分区之间略有差异，分区内部保持稳定。
_ZONE_PRESS_BASELINE: dict[int, float] = {1: 0.42, 2: 0.45, 3: 0.40}
DEFAULT_PRESS_BASELINE = 0.42
# 真实压力计在一个配水周期内的量测抖动约 ±0.01 MPa。旧实现直接抽
# uniform(0.30, 0.55)，等于给每个读数注入 0.25 MPa 的假抖动，比任何漏损造成的
# 压降都大，研判层的压力证据就只剩噪声：渐进/突发分类会随窗口翻面。
PRESS_MEASUREMENT_NOISE = 0.01
# 漏损压降经验系数：泄漏率 25% 对应约 0.08 MPa 降幅，仍高于 Java 的 press-low 0.20。
PRESS_LEAK_DROP_PER_RATE = 0.32


# 各节点压力按水力模型算一次即可供本帧所有压力计复用
_pressure_frame_cache: dict[tuple[int, str, float], dict[str, float]] = {}
_pressure_cache_lock = threading.Lock()


def _node_pressures(zone_id: int) -> dict[str, float]:
    """本帧该分区各节点的压力（MPa）。漏点位置与漏量由注入场景决定。"""
    rate = _injected_leak_rate(zone_id)
    pipe = demo_network.leak_pipe_for_zone(zone_id) if rate > 0.01 else ""
    leak_q = round(demo_network.leak_flow_m3h(rate), 2)
    key = (zone_id, pipe, leak_q)
    with _pressure_cache_lock:
        cached = _pressure_frame_cache.get(key)
        if cached is None:
            cached = demo_network.node_pressures_mpa(zone_id, pipe, leak_q)
            if len(_pressure_frame_cache) > 32:
                _pressure_frame_cache.clear()
            _pressure_frame_cache[key] = cached
        return cached


def _gen_pressure(device_id: str, zone_id: int = 0) -> float:
    """生成该设备所在管网节点的压力值（MPa，0~1.6）。

    ⚠ 这里与旧实现有本质区别。旧实现给**同一分区所有压力计发同一个值**：

        base - 0.32 × 注入泄漏率 + 噪声      # 与漏点在哪条管段无关

    数据里完全没有空间差异，所以压力法定位不可能成立（所有传感器读数同步，
    灵敏度矩阵秩恒为 1）。现在改为按 `demo_network` 的水力模型算各节点各自的压力：
    漏点下游的节点降得多，不在下游路径上的只降共用管段那一份。

    副作用：物理模型算出来的压降比旧的经验公式小约 8 倍
    （28% 漏损下分区均值降约 0.011 MPa，旧公式给 0.09 MPa），
    所以 `leak_analyzer.PRESSURE_DELTA_MIN_SCALE` 同步调小了。
    """
    if zone_id <= 0:
        base = DEFAULT_PRESS_BASELINE
        noise = random.uniform(-PRESS_MEASUREMENT_NOISE, PRESS_MEASUREMENT_NOISE)
        return round(_clamp(base + noise, PRESS_MIN, PRESS_MAX), 3)

    suffix = device_id.rsplit("-", 1)[-1].upper()
    node_suffix = demo_network.PRESSURE_SENSOR_NODE.get(suffix, suffix)
    node = demo_network.node_id(zone_id, node_suffix)

    value = _node_pressures(zone_id).get(node)
    if value is None:
        value = demo_network.ZONE_BASELINE_MPA.get(zone_id, DEFAULT_PRESS_BASELINE)

    noise = random.uniform(-PRESS_MEASUREMENT_NOISE, PRESS_MEASUREMENT_NOISE)
    return round(_clamp(value + noise, PRESS_MIN, PRESS_MAX), 3)


def _gen_flow() -> float:
    """生成合规流量值（m³/h，0~500）。"""
    base = random.uniform(40.0, 180.0)
    return round(_clamp(base + random.uniform(-15.0, 15.0), FLOW_MIN, FLOW_MAX), 2)


# 声学定位阈值（Java LeakLocalizationService.NOISE_THRESHOLD_DB = 42dB）。
# 平时背景噪声必须低于该阈值，声波漏点才不会出现在 GIS 上；
# 注入漏损时噪声随泄漏率升高，漏点才会被"听"出来。
NOISE_LEAK_THRESHOLD_DB = 42.0


def _gen_noise(device_id: str, zone_id: int = 0) -> tuple[float, float, bytes]:
    """生成合规噪声频率/分贝及原始波形采样。

    平时：30~40 dB（低于 42dB 阈值，无漏点），波形是各设备独立的背景噪声；
    注入漏损：随注入泄漏率升高（22%→约57dB，28%→约62dB），且**该分区的
    声学相关仪对（N1/N2）会输出带传播时延的同一信号** —— 两台设备的波形
    可以互相关，从而把漏点定到米级（见 `acoustic_sim`）。

    未成对的 `-NO` 设备即使有漏损也只出背景噪声：它单独一台做不了时延估计。
    """
    freq = round(random.uniform(80.0, 350.0), 1)
    freq = _clamp(freq, NOISE_FREQ_MIN, NOISE_FREQ_MAX)
    injected = _injected_leak_rate(zone_id) if zone_id else 0.0
    _, db, raw = acoustic_sim.build_noise_frame(device_id, zone_id, injected)
    return freq, db, raw


def _build_pressure_payload(device_id: str, zone_id: int = 0) -> str:
    payload = {
        "version": PROTOCOL_VERSION,
        "collectTime": _now_str(),
        "pressValue": _gen_pressure(device_id, zone_id),
    }
    return json.dumps(payload, ensure_ascii=False)


def _build_noise_payload(device_id: str, zone_id: int = 0) -> tuple[str, bytes]:
    """返回 (MQTT 报文, 原始波形字节)。波形还要另外留痕给 AI 侧做互相关。"""
    freq, db, raw = _gen_noise(device_id, zone_id)
    payload = {
        "version": PROTOCOL_VERSION,
        "collectTime": _now_str(),
        "noiseFreq": freq,
        "noiseDb": db,
        "rawBinary": base64.b64encode(raw).decode("ascii"),
    }
    return json.dumps(payload, ensure_ascii=False), raw


# ── 声学帧留痕 ──────────────────────────────────────────────
# 波形同时走两条路：
#   1. MQTT → Java → TimescaleDB `device_noise_data.raw_binary`（满足"存储"）
#   2. 本文件（成对写入，AI 侧直接读取做互相关）
# 之所以要第 2 条：互相关必须拿到**同一帧的两台设备波形**，
# 而 AI 模块没有数据库驱动（venv 是 uv 管理的，装不了 psycopg）。
# 这与项目已有的 ground-truth.jsonl / ai-alarms.jsonl 是同一套留痕模式。
ACOUSTIC_FRAMES_PATH = Path(
    os.getenv("SWN_ACOUSTIC_FRAMES")
    or Path(__file__).resolve().parent.parent / "local-runtime" / "acoustic-frames.jsonl"
)
_acoustic_lock = threading.Lock()
# device_id -> (base64 波形, 帧号)；帧号 = int(时间 // 发布周期)
_acoustic_latest: dict[str, tuple[str, int]] = {}
_acoustic_dirty: set[str] = set()


def _record_acoustic_frame(device_id: str, zone_id: int, raw: bytes) -> None:
    """成对收集同一分区两台相关仪的波形，凑齐后写一条帧记录。

    ⚠ 必须**同一帧**的两台波形才能互相关。用 `int(time // PUBLISH_INTERVAL)`
    做帧号，两台设备的帧号一致才成帧；不一致说明正好跨了周期边界，
    这一帧直接丢弃 —— 宁可少一帧，也不要用错帧的波形算出假时延。
    """
    pair = ACOUSTIC_SENSOR_PAIR.get(zone_id)
    positions = acoustic_sensor_positions_m(zone_id)
    if not pair or not positions or device_id not in pair:
        return
    if _injected_leak_rate(zone_id) <= 0.01:
        return
    if not acoustic_sim._leak_on_covered_pipe(zone_id):
        return                                  # 漏在别的管段，相关仪没有可用信号

    frame_idx = int(time.time() // PUBLISH_INTERVAL_SEC)
    with _acoustic_lock:
        _acoustic_latest[device_id] = (base64.b64encode(raw).decode("ascii"), frame_idx)
        _acoustic_dirty.add(device_id)
        if not _acoustic_dirty.issuperset(pair):
            return                                  # 等另一台设备这一帧的波形
        wave_a, idx_a = _acoustic_latest[pair[0]]
        wave_b, idx_b = _acoustic_latest[pair[1]]
        _acoustic_dirty.clear()
        if idx_a != idx_b:
            return                                  # 跨周期边界，丢弃该帧

    record = {
        "runId": _RUN_ID,
        "zoneId": zone_id,
        "pipeNo": ACOUSTIC_PIPE_BY_ZONE.get(zone_id, ""),
        "sensorA": pair[0],
        "sensorB": pair[1],
        "waveA": wave_a,
        "waveB": wave_b,
        "fs": ACOUSTIC_FS_HZ,
        "spanM": positions[1] - positions[0],
        "posAM": positions[0],
        "speedMps": ACOUSTIC_SPEED_MPS,
        "leakPosM": round(acoustic_sim.resolve_leak_position_m(zone_id), 2),
        "injectedRate": round(_injected_leak_rate(zone_id), 4),
        "at": _now_str(),
    }
    try:
        ACOUSTIC_FRAMES_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _acoustic_lock, ACOUSTIC_FRAMES_PATH.open("a", encoding="utf-8") as sink:
            sink.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.warning("声学帧写入失败: %s", exc)


# ── MQTT 发布线程 ─────────────────────────────────────────────


def _create_mqtt_publisher(client_id: str) -> mqtt.Client:
    """创建并连接至本地 Broker 的 MQTT 发布客户端。"""
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
        protocol=mqtt.MQTTv311,
    )

    def on_connect(client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            logger.info("MQTT 发布端已连接 Broker: clientId=%s", client_id)
        else:
            logger.error("MQTT 发布端连接失败: clientId=%s, rc=%s", client_id, reason_code)

    client.on_connect = on_connect
    client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
    client.loop_start()
    return client


def _mqtt_publisher_loop(
    spec_mqtt_client_id: str,
    device_type: str,
    label: str,
    zone_id: int = 0,
    device_id: str = "",
) -> None:
    """单个 MQTT 设备的周期性遥测发布循环。"""
    publisher_id = f"{spec_mqtt_client_id}-pub"
    client = _create_mqtt_publisher(publisher_id)
    topic = f"{MQTT_TOPIC_PREFIX}{spec_mqtt_client_id}{MQTT_TOPIC_SUFFIX}"
    device_id = device_id or spec_mqtt_client_id.upper()

    logger.info("MQTT 发布线程已启动: %s (%s)", label, topic)

    while not _STOP.is_set():
        try:
            if device_type == "pressure":
                payload = _build_pressure_payload(device_id, zone_id)
            else:
                payload, raw = _build_noise_payload(device_id, zone_id)
                _record_acoustic_frame(device_id, zone_id, raw)
            client.publish(topic, payload, qos=0)
            # 波形 base64 有 5 KB 以上，整条打日志会淹掉控制台；只记摘要
            logger.info("[%s] 已发布 → %s", label,
                        payload if len(payload) < 400 else payload[:380] + "...(波形已省略)")
        except Exception as exc:
            logger.warning("MQTT 发布异常 (%s): %s", label, exc)
        _STOP.wait(PUBLISH_INTERVAL_SEC)

    client.loop_stop()
    client.disconnect()
    logger.info("MQTT 发布线程已停止: %s", label)


# ── Modbus TCP 从站 ───────────────────────────────────────────


def _make_register_action(unit_id: int):
    """pymodbus SimRuntime 在启动时会复制 SimData.values，原地修改 values 不会反映到读请求。

    须在 action 回调里把 _register_cache 写入 current_registers（运行时寄存器列表）。
    """

    async def _action(
        _function_code: int,
        _start_address: int,
        _address: int,
        _count: int,
        current_registers: list[int],
        set_values: list[int] | list[bool] | None,
    ):
        if set_values is not None:
            return None
        flow_raw, press_raw = _register_cache.get(unit_id, (0, 0))
        if len(current_registers) >= 1:
            current_registers[0] = flow_raw
        if len(current_registers) >= 2:
            current_registers[1] = press_raw
        return None

    return _action


def _init_modbus_devices() -> list[SimDevice]:
    """为每个 Modbus 从站单元创建 SimDevice（HR[0]=流量, HR[1]=压力）。"""
    devices: list[SimDevice] = []
    for spec in MODBUS_DEVICES:
        # UINT16：流量 raw 最大 500×100=50000，须用无符号 16 位（REGISTERS 为有符号 int16 会溢出崩溃）
        simdata = SimData(address=0, count=2, values=[0, 0], datatype=DataType.UINT16)
        _register_cache[spec.unit_id] = (0, 0)
        devices.append(
            SimDevice(
                id=spec.unit_id,
                simdata=[simdata],
                action=_make_register_action(spec.unit_id),
            )
        )
        logger.info("Modbus 从站已注册: unitId=%d, %s", spec.unit_id, spec.label)
    return devices


def _modbus_register_updater() -> None:
    """周期性刷新 Modbus 保持寄存器，按分区生成物理合理的流量值。

    每个分区 3 台设备顺序为 [进水表, 末梢表A, 末梢表B]。
    进水量 = 末梢A + 末梢B + 漏损（5~20%），保证产销差率在正常范围 5~20%。
    """
    logger.info("Modbus 寄存器刷新线程已启动，周期=%ds", PUBLISH_INTERVAL_SEC)

    while not _STOP.is_set():
        # MODBUS_DEVICES 每 3 台为一个分区：[IN, TA, TB]
        for i in range(0, len(MODBUS_DEVICES), 3):
            zone_specs = MODBUS_DEVICES[i : i + 3]
            if len(zone_specs) < 3:
                break

            in_spec, ta_spec, tb_spec = zone_specs
            zone_id = (i // 3) + 1

            ta_flow = _gen_flow()
            tb_flow = _gen_flow()
            # 通过场景函数生成可复现的背景损耗/注入泄漏。
            leakage_rate = _loss_rate(zone_id)
            in_flow = _clamp(
                round((ta_flow + tb_flow) / (1.0 - leakage_rate), 2),
                FLOW_MIN,
                FLOW_MAX,
            )

            _record_ground_truth(zone_id)

            for spec, flow in ((in_spec, in_flow), (ta_spec, ta_flow), (tb_spec, tb_flow)):
                # 流量计也带一路压力读数，同样按该设备所在节点取值
                press = _gen_pressure(spec.device_id, zone_id)
                flow_raw = int(round(flow * MODBUS_FLOW_SCALE))
                press_raw = int(round(press * MODBUS_PRESS_SCALE))
                _register_cache[spec.unit_id] = (flow_raw, press_raw)
                logger.info(
                    "[%s] 寄存器更新 unitId=%d flow=%.2f press=%.3f (raw=%d,%d)",
                    spec.label, spec.unit_id, flow, press, flow_raw, press_raw,
                )

        _STOP.wait(PUBLISH_INTERVAL_SEC)

    logger.info("Modbus 寄存器刷新线程已停止")


def _run_modbus_server(devices: list[SimDevice]) -> None:
    """在独立线程中启动 Modbus TCP 从站（阻塞调用）。"""
    logger.info("Modbus TCP 从站启动: %s:%d", MODBUS_HOST, MODBUS_PORT)
    try:
        StartTcpServer(context=devices, address=(MODBUS_HOST, MODBUS_PORT))
    except Exception as exc:
        if not _STOP.is_set():
            logger.error("Modbus TCP 从站异常退出: %s", exc)


# ── 主入口 ────────────────────────────────────────────────────


def _install_signal_handlers() -> None:
    def _handler(signum, frame):
        logger.info("收到退出信号 (%s)，正在关闭...", signum)
        _STOP.set()

    signal.signal(signal.SIGINT, _handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handler)


def main() -> None:
    _install_signal_handlers()

    print("=" * 60)
    print("  智慧水务 IoT 纯 Python 模拟器")
    print(f"  MQTT Broker : {MQTT_HOST}:{MQTT_PORT}")
    print(f"  Modbus TCP  : {MODBUS_HOST}:{MODBUS_PORT}")
    print(f"  发布周期    : {PUBLISH_INTERVAL_SEC}s")
    print(
        f"  仿真场景    : {SIM_SCENARIO}"
        f" (DMA={SIM_LEAK_ZONE_ID}, start={SIM_LEAK_START_AFTER_SEC:.0f}s)"
    )
    if SIM_SCENARIO == "mixed":
        print(f"  分区配置    : {SIM_SCENARIO_ZONES or '未设置（全部 normal）'}")
    print("  按 Ctrl+C 停止")
    print("=" * 60)

    # 1. 启动内置 MQTT Broker
    broker = MinimalMqttBroker(MQTT_HOST, MQTT_PORT)
    broker.start()
    time.sleep(0.5)

    # 2. 启动 Modbus TCP 从站 + 寄存器刷新
    modbus_devices = _init_modbus_devices()
    threading.Thread(
        target=_run_modbus_server,
        args=(modbus_devices,),
        name="modbus-tcp-server",
        daemon=True,
    ).start()
    threading.Thread(target=_modbus_register_updater, name="modbus-updater", daemon=True).start()

    # 3. 启动 MQTT 无线设备发布线程（每 3 台一个分区：压力A/压力B/噪声仪，用索引推导分区号）
    mqtt_threads: list[threading.Thread] = []
    for spec in MQTT_DEVICES:
        # 分区号与设备号直接取自 spec，不再用 (idx // 3) 推算 ——
        # 那个写法在每分区设备数从 3 变成 5 之后会全部错位。
        t = threading.Thread(
            target=_mqtt_publisher_loop,
            args=(spec.mqtt_client_id, spec.device_type, spec.label,
                  spec.zone_id, spec.device_id),
            name=f"mqtt-{spec.mqtt_client_id}",
            daemon=True,
        )
        t.start()
        mqtt_threads.append(t)

    logger.info("所有模拟线程已启动，等待数据上报...")
    logger.info("\n%s", acoustic_sim.describe_layout())
    logger.info("声学帧留痕: %s", ACOUSTIC_FRAMES_PATH)

    try:
        while not _STOP.is_set():
            time.sleep(0.5)
    finally:
        _STOP.set()
        broker.stop()
        logger.info("IoT 模拟器已退出")


if __name__ == "__main__":
    # 确保从脚本所在目录加载本地模块
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    main()
