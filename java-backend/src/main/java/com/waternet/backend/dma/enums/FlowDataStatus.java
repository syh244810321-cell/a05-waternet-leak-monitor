package com.waternet.backend.dma.enums;

/**
 * 夜间流量数据质量状态，反映统计时段内数据采集完整性。
 * <ul>
 *   <li>{@link #VALID}        - 数据有效（有效率 ≥ 30%，统计结果可信）</li>
 *   <li>{@link #INSUFFICIENT} - 有效数据不足（有效率 < 30%，结果仅供参考）</li>
 *   <li>{@link #NO_DATA}      - 无任何采样数据（统计区间内无记录）</li>
 * </ul>
 */
public enum FlowDataStatus {

    /** 数据有效，有效率达标（≥ 30%），统计结果可用于漏损研判 */
    VALID("数据有效"),

    /** 有效数据不足（有效率 < 30%），统计结果可能存在偏差 */
    INSUFFICIENT("有效数据不足，统计结果仅供参考"),

    /** 统计时段内无任何采样数据，通常因设备全部离线或尚未安装 */
    NO_DATA("无采样数据，无法统计");

    private final String description;

    FlowDataStatus(String description) {
        this.description = description;
    }

    public String getDescription() {
        return description;
    }
}
