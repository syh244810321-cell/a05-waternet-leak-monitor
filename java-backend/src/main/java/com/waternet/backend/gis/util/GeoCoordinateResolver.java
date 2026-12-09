package com.waternet.backend.gis.util;

import java.util.Locale;
import java.util.Map;

/**
 * GIS 坐标解析（与前端 {@code utils/geo.ts} 算法一致，保证前后端点位对齐）。
 *
 * <p>演示区中心为<b>宁波市中心</b>（三江口 / 天一广场一带）。数据库 {@code pipe_device}
 * 未存经纬度，因此按"分区中心 + 分区内固定管点偏移"确定性推算，规则如下：
 *
 * <pre>
 *   鄞州 DMA (zone 1)  ← 演示区中心正东 700 m
 *   海曙 DMA (zone 2)  ← 演示区中心正西 700 m
 *   奉化 DMA (zone 3)  ← 演示区中心正南 700 m
 *
 *   每个分区内 6 个管点（相对分区中心，单位米）：
 *     IN (0, 0)      进水表 —— 分区的根
 *     TA (180, 120)  末梢表 A
 *     TB (180,-120)  末梢表 B
 *     PA (-180, 0)   压力表 A
 *     PB (340, 200)  压力表 B（挂在 TA 之后）
 *     NO (340,-200)  噪声仪（挂在 TB 之后）
 * </pre>
 *
 * <p>该布局与 {@code pipe_topology} 的 15 条管段连接关系一一对应：
 * 每区 5 段管 = IN→TA、IN→TB、IN→PA、TA→PB、TB→NO，管长约 180~216 m。
 * 与 {@link com.waternet.backend.emergency.config.PipeGeometrySeeder} 写入
 * {@code pipe_topology.pipe_geom} 的几何完全一致。
 */
public final class GeoCoordinateResolver {

    /** 演示区中心：宁波市中心（三江口 / 天一广场一带） */
    private static final double CENTER_LNG = 121.550400;
    private static final double CENTER_LAT = 29.874600;

    /**
     * 29.87°N 处 1 米对应的经纬度增量。
     * 经度 1° ≈ 96624 m，纬度 1° ≈ 110850 m（WGS84 椭球，按该纬度实测）。
     */
    private static final double DEG_PER_M_LNG = 1.0 / 96624.0;
    private static final double DEG_PER_M_LAT = 1.0 / 110850.0;

    /** 三个 DMA 分区中心相对演示区中心的偏移（米，x=正东，y=正北） */
    private static final Map<Integer, double[]> ZONE_OFFSET_M = Map.of(
            1, new double[]{700, 0},     // 鄞州 DMA
            2, new double[]{-700, 0},    // 海曙 DMA
            3, new double[]{0, -700}     // 奉化 DMA
    );

    /**
     * 分区内各管点相对分区中心的偏移（米），键为设备号后缀。
     *
     * <p>{@code N1 / N2} 是**声学相关仪对**：必须落在同一条管段（IN→TA，216.3 m）
     * 的两端才能做互相关定位。这里沿 IN→TA 方向各内缩 10 m，
     * 使两台传感器的间距为 196.3 m，与 {@code sim_config.ACOUSTIC_*} 严格对齐
     * （单位方向向量 = (180,120)/216.3 = (0.83205, 0.55470)）。</p>
     */
    private static final Map<String, double[]> NODE_OFFSET_M = Map.ofEntries(
            Map.entry("IN", new double[]{0, 0}),
            Map.entry("TA", new double[]{180, 120}),
            Map.entry("TB", new double[]{180, -120}),
            Map.entry("PA", new double[]{-180, 0}),
            Map.entry("PB", new double[]{340, 200}),
            Map.entry("NO", new double[]{340, -200}),
            // 距 IN 端 10 m
            Map.entry("N1", new double[]{8.32, 5.55}),
            // 距 TA 端 10 m（即距 IN 端 206.3 m）
            Map.entry("N2", new double[]{171.68, 114.45}),
            // ── 追加压力计：装在 TA/TB/NO 同一座阀门井里，测的是那个节点的压力，
            //    地图坐标沿垂直方向偏 15 m，避免与末梢表/噪声仪标记重叠。
            //    测点归属见 IOT-Simulate/demo_network.py 的 PRESSURE_SENSOR_NODE。
            Map.entry("PC", new double[]{172, 132}),
            Map.entry("PD", new double[]{188, -132}),
            Map.entry("PE", new double[]{347, -187})
    );

    private GeoCoordinateResolver() {
    }

    /**
     * 按分区 ID 与设备 ID 解析 WGS84 坐标 [lng, lat]。
     *
     * <p>设备号后缀（IN/TA/TB/PA/PB/NO）决定分区内位置；后缀不认识时在该分区内
     * 用确定性哈希小幅散开，保证同一设备位置稳定、不会重叠到分区中心。
     */
    public static double[] resolveDeviceCoordinate(int zoneId, String deviceId) {
        double[] offset = nodeOffset(deviceId);
        return applyOffset(zoneId, offset[0], offset[1]);
    }

    /**
     * 按分区 ID 解析分区中心 WGS84 坐标 [lng, lat]，用于漏损热力图聚合。
     */
    public static double[] resolveZoneCenter(int zoneId) {
        return applyOffset(zoneId, 0, 0);
    }

    /**
     * 解析拓扑节点坐标。{@code SRC-*} 为虚拟水源节点，落在分区中心。
     */
    public static double[] resolveNodeCoordinate(int zoneId, String nodeId) {
        if (nodeId != null && nodeId.toUpperCase(Locale.ROOT).startsWith("SRC-")) {
            return resolveZoneCenter(zoneId);
        }
        return resolveDeviceCoordinate(zoneId, nodeId);
    }

    /** 分区中心 + 分区内偏移（米）→ WGS84 坐标 */
    private static double[] applyOffset(int zoneId, double offsetXM, double offsetYM) {
        double[] zone = ZONE_OFFSET_M.getOrDefault(zoneId, fallbackZoneOffset(zoneId));
        double eastM = zone[0] + offsetXM;
        double northM = zone[1] + offsetYM;
        return new double[]{
                CENTER_LNG + eastM * DEG_PER_M_LNG,
                CENTER_LAT + northM * DEG_PER_M_LAT
        };
    }

    /** 取设备号后缀对应的分区内偏移；未知后缀按哈希在 200 m 半径内散开 */
    private static double[] nodeOffset(String deviceId) {
        if (deviceId != null) {
            int dash = deviceId.lastIndexOf('-');
            String suffix = (dash >= 0 ? deviceId.substring(dash + 1) : deviceId)
                    .trim().toUpperCase(Locale.ROOT);
            double[] known = NODE_OFFSET_M.get(suffix);
            if (known != null) {
                return known;
            }
            double angle = hash01(deviceId) * 2 * Math.PI;
            double radius = 120 + hash01(new StringBuilder(deviceId).reverse().toString()) * 80;
            return new double[]{Math.cos(angle) * radius, Math.sin(angle) * radius};
        }
        return new double[]{0, 0};
    }

    /** 未知分区的兜底偏移：绕演示区中心散开，避免全部叠在中心 */
    private static double[] fallbackZoneOffset(int zoneId) {
        double angle = (zoneId % 8) * Math.PI / 4;
        double radius = 700;
        return new double[]{Math.cos(angle) * radius, Math.sin(angle) * radius};
    }

    private static double hash01(String input) {
        int hash = 0;
        for (int i = 0; i < input.length(); i++) {
            hash = (hash << 5) - hash + input.charAt(i);
        }
        return Math.abs(hash % 10000) / 10000.0;
    }
}
