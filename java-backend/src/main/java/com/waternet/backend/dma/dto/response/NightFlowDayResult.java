package com.waternet.backend.dma.dto.response;

import com.waternet.backend.dma.enums.FlowDataStatus;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;
import java.time.LocalDate;

/**
 * 单分区单日夜间最小流量统计结果响应。
 * <p>对应接口：{@code GET /api/dma/flow/single/day}
 * 及 {@code GET /api/dma/flow/all/day} 中的单条记录</p>
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class NightFlowDayResult {

    // ── 分区信息 ──────────────────────────────────────────────
    private Integer zoneId;
    private String  zoneName;

    // ── 时间信息 ──────────────────────────────────────────────
    /** 统计日期 */
    private LocalDate statDate;
    /** 实际统计时段起始小时（如 2 表示 02:00） */
    private int statHourStart;
    /** 实际统计时段结束小时（如 4 表示 04:00） */
    private int statHourEnd;

    // ── 统计结果 ──────────────────────────────────────────────
    /** 时段最小瞬时流量（m³/h），数据无效时为 null */
    private BigDecimal minNightFlow;
    /** 时段平均流量（m³/h），数据无效时为 null */
    private BigDecimal avgNightFlow;
    /** 总采样条数 */
    private int sampleCount;
    /** 有效采样条数（非 NULL） */
    private int validCount;
    /** 数据有效率（%） */
    private BigDecimal dataValidityRate;

    // ── 状态标记 ──────────────────────────────────────────────
    /** 数据质量状态 */
    private FlowDataStatus dataStatus;
    /** 统计结果是否有效（有效率 ≥ 30%） */
    private Boolean isValid;
    /** 是否疑似漏损区域 */
    private Boolean isRisk;
}
