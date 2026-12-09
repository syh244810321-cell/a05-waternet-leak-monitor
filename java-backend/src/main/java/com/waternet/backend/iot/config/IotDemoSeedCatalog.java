package com.waternet.backend.iot.config;

import com.waternet.backend.device.enums.DeviceType;
import com.waternet.backend.dma.enums.DeviceUse;

import java.util.List;

/**
 * IoT 联调演示数据目录：3 个 DMA 分区 × 8 台设备 = 24 台。
 *
 * <p>与 Python {@code sim_config.py}、{@code application-dev.yml} Modbus 映射严格对齐。</p>
 */
public final class IotDemoSeedCatalog {

    private IotDemoSeedCatalog() {
    }

    public record ZoneSpec(String code, String name, String remark) {
    }

    /**
     * @param modbusUnitId Modbus 从站单元号；MQTT 专用设备为 {@code null}
     */
    public record DeviceSpec(
            String deviceId,
            String deviceName,
            DeviceType type,
            String mqttClientId,
            DeviceUse deviceUse,
            Integer modbusUnitId
    ) {
        public boolean isModbus() {
            return modbusUnitId != null;
        }

        public boolean isMqttTelemetry() {
            return type == DeviceType.PRESSURE_METER || type == DeviceType.NOISE_RECORDER;
        }
    }

    public static final List<ZoneSpec> ZONES = List.of(
            new ZoneSpec("DMA-YZ-01", "鄞州DMA", "演示分区：鄞州片区夜间最小流量与产销差"),
            new ZoneSpec("DMA-HS-02", "海曙DMA", "演示分区：海曙片区夜间最小流量与产销差"),
            new ZoneSpec("DMA-FH-03", "奉化DMA", "演示分区：奉化片区夜间最小流量与产销差")
    );

    /**
     * 33 台演示设备。
     *
     * <p>每分区：进水表 + 2 末梢表 + <b>5 压力计</b> + 3 噪声记录仪。</p>
     *
     * <p>两组定位传感器：</p>
     * <ul>
     *   <li><b>N1/N2 声学相关仪对</b>：布在主管段 IN→TA 两端（见
     *       {@code GeoCoordinateResolver}），互相关定位到米级 ——
     *       单台噪声仪做不了时延估计，必须成对。</li>
     *   <li><b>PA~PE 压力计组</b>：5 个测点分散在不同分支，用于压力模型法
     *       粗定位到管段（同管段命中 33% → 65%）。布点由
     *       {@code scripts/benchmark_pressure_localization.py} 扫出。</li>
     * </ul>
     */
    public static final List<DeviceSpec> DEVICES = List.of(
            // 鄞州片区（演示区中心正东）
            new DeviceSpec("DC01-IN",   "鄞州-进水表",     DeviceType.ELECTROMAGNETIC_FLOWMETER, "dc01-in",    DeviceUse.INFLOW,  1),
            new DeviceSpec("DC01-TA",   "鄞州-末梢表A",    DeviceType.ELECTROMAGNETIC_FLOWMETER, "dc01-ta",    DeviceUse.TERMINAL, 2),
            new DeviceSpec("DC01-TB",   "鄞州-末梢表B",    DeviceType.ELECTROMAGNETIC_FLOWMETER, "dc01-tb",    DeviceUse.TERMINAL, 3),
            new DeviceSpec("DC01-PA",   "鄞州-压力A",      DeviceType.PRESSURE_METER,            "dc01-pr-a",  DeviceUse.GENERAL, null),
            new DeviceSpec("DC01-PB",   "鄞州-压力B",      DeviceType.PRESSURE_METER,            "dc01-pr-b",  DeviceUse.GENERAL, null),
            new DeviceSpec("DC01-PC",   "鄞州-压力C",      DeviceType.PRESSURE_METER,            "dc01-pr-c",  DeviceUse.GENERAL, null),
            new DeviceSpec("DC01-PD",   "鄞州-压力D",      DeviceType.PRESSURE_METER,            "dc01-pr-d",  DeviceUse.GENERAL, null),
            new DeviceSpec("DC01-PE",   "鄞州-压力E",      DeviceType.PRESSURE_METER,            "dc01-pr-e",  DeviceUse.GENERAL, null),
            new DeviceSpec("DC01-NO",   "鄞州-噪声仪",     DeviceType.NOISE_RECORDER,            "dc01-noise", DeviceUse.GENERAL, null),
            new DeviceSpec("DC01-N1",   "鄞州-相关仪上游", DeviceType.NOISE_RECORDER,            "dc01-n1",    DeviceUse.GENERAL, null),
            new DeviceSpec("DC01-N2",   "鄞州-相关仪下游", DeviceType.NOISE_RECORDER,            "dc01-n2",    DeviceUse.GENERAL, null),
            // 海曙片区（演示区中心正西）
            new DeviceSpec("XC02-IN",   "海曙-进水表",     DeviceType.ELECTROMAGNETIC_FLOWMETER, "xc02-in",    DeviceUse.INFLOW,  4),
            new DeviceSpec("XC02-TA",   "海曙-末梢表A",    DeviceType.ELECTROMAGNETIC_FLOWMETER, "xc02-ta",    DeviceUse.TERMINAL, 5),
            new DeviceSpec("XC02-TB",   "海曙-末梢表B",    DeviceType.ELECTROMAGNETIC_FLOWMETER, "xc02-tb",    DeviceUse.TERMINAL, 6),
            new DeviceSpec("XC02-PA",   "海曙-压力A",      DeviceType.PRESSURE_METER,            "xc02-pr-a",  DeviceUse.GENERAL, null),
            new DeviceSpec("XC02-PB",   "海曙-压力B",      DeviceType.PRESSURE_METER,            "xc02-pr-b",  DeviceUse.GENERAL, null),
            new DeviceSpec("XC02-PC",   "海曙-压力C",      DeviceType.PRESSURE_METER,            "xc02-pr-c",  DeviceUse.GENERAL, null),
            new DeviceSpec("XC02-PD",   "海曙-压力D",      DeviceType.PRESSURE_METER,            "xc02-pr-d",  DeviceUse.GENERAL, null),
            new DeviceSpec("XC02-PE",   "海曙-压力E",      DeviceType.PRESSURE_METER,            "xc02-pr-e",  DeviceUse.GENERAL, null),
            new DeviceSpec("XC02-NO",   "海曙-噪声仪",     DeviceType.NOISE_RECORDER,            "xc02-noise", DeviceUse.GENERAL, null),
            new DeviceSpec("XC02-N1",   "海曙-相关仪上游", DeviceType.NOISE_RECORDER,            "xc02-n1",    DeviceUse.GENERAL, null),
            new DeviceSpec("XC02-N2",   "海曙-相关仪下游", DeviceType.NOISE_RECORDER,            "xc02-n2",    DeviceUse.GENERAL, null),
            // 奉化片区（演示区中心正南）
            new DeviceSpec("NC03-IN",   "奉化-进水表",     DeviceType.ELECTROMAGNETIC_FLOWMETER, "nc03-in",    DeviceUse.INFLOW,  7),
            new DeviceSpec("NC03-TA",   "奉化-末梢表A",    DeviceType.ELECTROMAGNETIC_FLOWMETER, "nc03-ta",    DeviceUse.TERMINAL, 8),
            new DeviceSpec("NC03-TB",   "奉化-末梢表B",    DeviceType.ELECTROMAGNETIC_FLOWMETER, "nc03-tb",    DeviceUse.TERMINAL, 9),
            new DeviceSpec("NC03-PA",   "奉化-压力A",      DeviceType.PRESSURE_METER,            "nc03-pr-a",  DeviceUse.GENERAL, null),
            new DeviceSpec("NC03-PB",   "奉化-压力B",      DeviceType.PRESSURE_METER,            "nc03-pr-b",  DeviceUse.GENERAL, null),
            new DeviceSpec("NC03-PC",   "奉化-压力C",      DeviceType.PRESSURE_METER,            "nc03-pr-c",  DeviceUse.GENERAL, null),
            new DeviceSpec("NC03-PD",   "奉化-压力D",      DeviceType.PRESSURE_METER,            "nc03-pr-d",  DeviceUse.GENERAL, null),
            new DeviceSpec("NC03-PE",   "奉化-压力E",      DeviceType.PRESSURE_METER,            "nc03-pr-e",  DeviceUse.GENERAL, null),
            new DeviceSpec("NC03-NO",   "奉化-噪声仪",     DeviceType.NOISE_RECORDER,            "nc03-noise", DeviceUse.GENERAL, null),
            new DeviceSpec("NC03-N1",   "奉化-相关仪上游", DeviceType.NOISE_RECORDER,            "nc03-n1",    DeviceUse.GENERAL, null),
            new DeviceSpec("NC03-N2",   "奉化-相关仪下游", DeviceType.NOISE_RECORDER,            "nc03-n2",    DeviceUse.GENERAL, null)
    );
}
