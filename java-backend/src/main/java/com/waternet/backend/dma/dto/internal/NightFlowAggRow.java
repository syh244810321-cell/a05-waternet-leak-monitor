package com.waternet.backend.dma.dto.internal;

import lombok.Data;

import java.math.BigDecimal;

/**
 * 夜间流量聚合查询的内部结果行，由 {@code DeviceFlowPressMapper.selectNightFlowAgg} 返回。
 * <p>此类仅用于 Mapper → Service 的内部数据传递，不对外暴露。</p>
 *
 * <p>字段含义：</p>
 * <ul>
 *   <li>{@link #minFlow}    - 时段内最小流量（SQL MIN，跳过 NULL）</li>
 *   <li>{@link #avgFlow}    - 时段内平均流量（SQL AVG，跳过 NULL）</li>
 *   <li>{@link #totalCount} - 总采样行数（SQL COUNT(*)，含 NULL 行）</li>
 *   <li>{@link #validCount} - 有效采样行数（SQL COUNT(column)，仅非 NULL 行）</li>
 * </ul>
 */
@Data
public class NightFlowAggRow {

    /** 时段内最小流量（m³/h），全部为 NULL 时为 null */
    private BigDecimal minFlow;

    /** 时段内平均流量（m³/h），全部为 NULL 时为 null */
    private BigDecimal avgFlow;

    /** 总采样条数（含 NULL 行） */
    private int totalCount;

    /** 有效流量采样条数（非 NULL 行） */
    private int validCount;
}
