"""
IoT 模拟器共享配置（与 Java IotDemoSeedCatalog / application-dev.yml 严格对齐）。

3 个 DMA 分区 × 11 台设备 = 33 台
（9 Modbus 流量计 + 15 MQTT 压力计 + 9 MQTT 噪声记录仪）

每分区含两组定位用传感器：

- **声学相关仪对**（N1/N2）：布在主管段 IN→TA 两端，互相关定位到米级
  （见文末「声学相关定位布点」）
- **压力计组**（PA~PE）：5 个测点分散在不同分支，用于压力模型法**粗定位**到管段
  （见 `demo_network.PRESSURE_SENSOR_NODE`）
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# ── 网络端口 ────────────────────────────────────────────────
MQTT_HOST = os.getenv("SWN_MQTT_HOST", "127.0.0.1")
MQTT_PORT = 1883
MODBUS_HOST = os.getenv("SWN_MODBUS_HOST", "127.0.0.1")
MODBUS_PORT = 5020

# ── 协议常量（对齐 Java IotMessageProtocol） ────────────────
PROTOCOL_VERSION = "1.0"
DATETIME_PATTERN = "%Y-%m-%d %H:%M:%S"
MQTT_TOPIC_PREFIX = "waternet/device/"
MQTT_TOPIC_SUFFIX = "/telemetry"

MODBUS_FLOW_SCALE = 100
MODBUS_PRESS_SCALE = 1000

# ── 值域（对齐 PostgreSQL CHECK 约束） ─────────────────────
FLOW_MIN, FLOW_MAX = 0.0, 500.0
PRESS_MIN, PRESS_MAX = 0.0, 1.6
NOISE_FREQ_MIN, NOISE_FREQ_MAX = 20.0, 2000.0
NOISE_DB_MIN, NOISE_DB_MAX = 20.0, 95.0

PUBLISH_INTERVAL_SEC = 5

# ── 可复现故障场景 ──────────────────────────────────────────
# normal：仅生成稳定的背景损耗；gradual/burst：在指定 DMA 注入泄漏。
# 这些参数只用于演示和回归测试，不应被当作真实现场标定结果。
SIM_SCENARIO = os.getenv("SWN_SIM_SCENARIO", "normal").strip().lower()
SIM_LEAK_ZONE_ID = int(os.getenv("SWN_SIM_LEAK_ZONE_ID", "1"))
SIM_LEAK_START_AFTER_SEC = float(os.getenv("SWN_SIM_LEAK_START_AFTER_SEC", "60"))
SIM_LEAK_RAMP_SEC = float(os.getenv("SWN_SIM_LEAK_RAMP_SEC", "180"))
SIM_LEAK_MAX_RATE = float(os.getenv("SWN_SIM_LEAK_MAX_RATE", "0.28"))

# ── 管段级泄漏位置（声学定位真值） ──────────────────────────
# 原来的注入是**分区级**的，没有「漏在哪条管段、距起点多少米」的真值，
# 所以回测脚本无法评估定位精度（它自己也拒绝输出 Top-k 命中率）。
# 这里把注入细化到管段 + 里程，真值同步写进 ground-truth.jsonl。
#
# 默认落在该分区被声学相关仪覆盖的主管段上，里程取有效相关区间内随机，
# 这样演示时「定位结果」与「注入真值」可以直接对比。
SIM_LEAK_POS_M = os.getenv("SWN_SIM_LEAK_POS_M", "").strip()  # 空 = 每次随机
SIM_LEAK_POS_MIN_M = float(os.getenv("SWN_SIM_LEAK_POS_MIN_M", "30"))
SIM_LEAK_POS_MAX_M = float(os.getenv("SWN_SIM_LEAK_POS_MAX_M", "190"))

# 泄漏发生在哪条管段；空 = 用该分区被声学相关仪覆盖的主管段（IN→TA）。
# 压力模型法要评"能不能认出是哪条管段"，所以这个值可配；
# 真值里也会带上实际管号，供 `scripts/benchmark_pressure_localization.py` 对比。
SIM_LEAK_PIPE = os.getenv("SWN_SIM_LEAK_PIPE", "").strip()


def _parse_zone_scenarios(raw: str) -> dict[int, str]:
    """解析 mixed 场景的按分区配置，格式如 "1=gradual,2=burst"（未列出的分区保持 normal）。"""
    result: dict[int, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            continue
        key, _, value = part.partition("=")
        try:
            result[int(key.strip())] = value.strip().lower()
        except ValueError:
            pass
    return result


# mixed 场景专用：每个分区独立场景，例如 SWN_SIM_SCENARIO_ZONES="1=gradual,2=burst"
SIM_SCENARIO_ZONES = _parse_zone_scenarios(os.getenv("SWN_SIM_SCENARIO_ZONES", ""))

# mixed 模式下各场景类型的默认注入强度（与 start-algorithm-demo.ps1 保持一致）
ZONE_DEFAULT_MAX_RATE = {"gradual": 0.22, "burst": 0.28}


@dataclass(frozen=True)
class MqttDeviceSpec:
    mqtt_client_id: str
    device_type: str  # pressure | noise
    label: str
    device_id: str = ""   # 与 pipe_device.device_id 对齐，如 DC01-N1
    zone_id: int = 0      # 所属 DMA 分区

    def __post_init__(self) -> None:
        # device_id 省略时按 client_id 推导（dc01-n1 → DC01-N1），保证与 Java 侧一致
        if not self.device_id:
            object.__setattr__(self, "device_id", self.mqtt_client_id.upper())


@dataclass(frozen=True)
class ModbusDeviceSpec:
    unit_id: int
    device_id: str
    label: str


def _build_demo_devices() -> tuple[tuple[MqttDeviceSpec, ...], tuple[ModbusDeviceSpec, ...]]:
    """与 Java IotDemoSeedCatalog 保持一致的 33 台演示设备。"""
    mqtt: list[MqttDeviceSpec] = []
    modbus: list[ModbusDeviceSpec] = []

    # (分区名, 设备ID前缀, MQTT前缀, Modbus起始单元号, 分区号)
    zones = (
        ("鄞州", "DC01", "dc01", 1, 1),
        ("海曙", "XC02", "xc02", 4, 2),
        ("奉化", "NC03", "nc03", 7, 3),
    )

    for zone_name, id_prefix, mqtt_prefix, modbus_base, zone_id in zones:
        modbus.extend([
            ModbusDeviceSpec(modbus_base,     f"{id_prefix}-IN", f"{zone_name}-进水表"),
            ModbusDeviceSpec(modbus_base + 1, f"{id_prefix}-TA", f"{zone_name}-末梢表A"),
            ModbusDeviceSpec(modbus_base + 2, f"{id_prefix}-TB", f"{zone_name}-末梢表B"),
        ])
        mqtt.extend([
            MqttDeviceSpec(f"{mqtt_prefix}-pr-a",  "pressure", f"{zone_name}-压力A",
                           f"{id_prefix}-PA", zone_id),
            MqttDeviceSpec(f"{mqtt_prefix}-pr-b",  "pressure", f"{zone_name}-压力B",
                           f"{id_prefix}-PB", zone_id),
            # 压力模型法定位用的 3 台追加压力计：装在末梢表/噪声仪同一座阀门井里，
            # 测的是那个管网节点的压力。布点由 `scripts/benchmark_pressure_localization.py`
            # 扫出来最优（同管段命中 33% → 65%），见 `demo_network.PRESSURE_SENSOR_NODE`。
            MqttDeviceSpec(f"{mqtt_prefix}-pr-c",  "pressure", f"{zone_name}-压力C",
                           f"{id_prefix}-PC", zone_id),
            MqttDeviceSpec(f"{mqtt_prefix}-pr-d",  "pressure", f"{zone_name}-压力D",
                           f"{id_prefix}-PD", zone_id),
            MqttDeviceSpec(f"{mqtt_prefix}-pr-e",  "pressure", f"{zone_name}-压力E",
                           f"{id_prefix}-PE", zone_id),
            MqttDeviceSpec(f"{mqtt_prefix}-noise", "noise",    f"{zone_name}-噪声仪",
                           f"{id_prefix}-NO", zone_id),
            # 声学相关仪一对：N1 靠 IN 端、N2 靠 TA 端（见「声学相关定位布点」）
            MqttDeviceSpec(f"{mqtt_prefix}-n1",    "noise",    f"{zone_name}-相关仪上游",
                           f"{id_prefix}-N1", zone_id),
            MqttDeviceSpec(f"{mqtt_prefix}-n2",    "noise",    f"{zone_name}-相关仪下游",
                           f"{id_prefix}-N2", zone_id),
        ])

    return tuple(mqtt), tuple(modbus)


# ══════════════════════════════════════════════════════════════════
# 声学相关定位布点
# ══════════════════════════════════════════════════════════════════
# 互相关定位要求「漏点夹在两台传感器之间」，所以传感器必须成对布在
# **同一条管段**的两端 —— 单台传感器做不了时延估计（这是原实现退化成
# 「返回设备自身坐标」的根因）。
#
# 每个分区选主管段 IN→TA（pipe_topology 里 P-2 / P-8 / P-14，均为 216.3 m）。
# 两台传感器沿管道各内缩 ACOUSTIC_SENSOR_INSET_M，避免与进水表/末梢表标记重叠，
# 因此**有效相关长度 L = 管长 − 2×内缩 = 196.3 m**，定位公式里的 L 用这个值。

ACOUSTIC_PIPE_BY_ZONE: dict[int, str] = {1: "P-2", 2: "P-8", 3: "P-14"}
ACOUSTIC_PIPE_LENGTH_M = 216.3
ACOUSTIC_SENSOR_INSET_M = 10.0
ACOUSTIC_SENSOR_PAIR: dict[int, tuple[str, str]] = {
    1: ("DC01-N1", "DC01-N2"),
    2: ("XC02-N1", "XC02-N2"),
    3: ("NC03-N1", "NC03-N2"),
}

# 漏损噪声沿管壁的传播速度（铸铁/钢管实测约 1000~1200 m/s）。
# 真实相关仪必须在现场标定这个值 —— 它直接线性影响定位结果。
ACOUSTIC_SPEED_MPS = 1200.0

# 波形参数：采样率决定定位精度下限 c/(2·fs) = 0.3 m；
# 记录长度必须大于最大传播时延（196.3/1200 = 164 ms），否则相关窗不够。
ACOUSTIC_FS_HZ = 2000
ACOUSTIC_FRAME_SEC = 1.0
ACOUSTIC_BAND_LOW_HZ = 300.0
ACOUSTIC_BAND_HIGH_HZ = 800.0

# 背景噪声下的声压级（低于 Java 侧 42 dB 阈值 → 不出漏点）
ACOUSTIC_BG_DB = (30.0, 40.0)
# 漏损噪声声压级：与注入泄漏率线性相关，上限受 CHECK 约束 95 dB
ACOUSTIC_LEAK_DB_BASE = 42.0
ACOUSTIC_LEAK_DB_GAIN = 70.0


def acoustic_sensor_positions_m(zone_id: int) -> tuple[float, float] | None:
    """返回该分区两台相关仪沿管道的里程（距管段起点 IN 端的米数）。"""
    if zone_id not in ACOUSTIC_SENSOR_PAIR:
        return None
    inset = ACOUSTIC_SENSOR_INSET_M
    return inset, ACOUSTIC_PIPE_LENGTH_M - inset


def acoustic_effective_span_m() -> float:
    """有效相关长度 L（两台传感器之间的距离）。"""
    return ACOUSTIC_PIPE_LENGTH_M - 2.0 * ACOUSTIC_SENSOR_INSET_M


MQTT_DEVICES, MODBUS_DEVICES = _build_demo_devices()
