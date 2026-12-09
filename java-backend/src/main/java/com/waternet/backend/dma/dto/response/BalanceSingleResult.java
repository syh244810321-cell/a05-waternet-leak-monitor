package com.waternet.backend.dma.dto.response;

import com.waternet.backend.dma.enums.StatPeriod;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 单分区指定周期产销差计算结果响应。
 * <p>对应接口：{@code GET /api/dma/balance/single}</p>
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class BalanceSingleResult {

    // ── 分区信息 ──────────────────────────────────────────────
    private Integer zoneId;
    private String  zoneName;

    // ── 统计周期信息 ───────────────────────────────────────────
    /** 统计周期类型 */
    private StatPeriod period;
    /** 统计区间起始时间 */
    private LocalDateTime startTime;
    /** 统计区间结束时间（开区间） */
    private LocalDateTime endTime;

    // ── 统计结果 ──────────────────────────────────────────────
    /** 总进水量（m³） */
    private BigDecimal totalInflow;
    /** 总售水量（m³） */
    private BigDecimal totalTerminal;
    /** 产销差（m³）= 进水量 - 售水量 */
    private BigDecimal balanceAmount;
    /**
     * 产销差率（%）= 产销差 / 进水量 × 100。
     * 当 totalInflow = 0 时为 null（无进水数据，无法计算比率）。
     */
    private BigDecimal balanceRate;

    // ── 状态标记 ──────────────────────────────────────────────
    /**
     * 是否损耗超标（产销差率 > 配置阈值）。
     * 当 balanceRate 为 null 时固定为 false。
     */
    private Boolean isOverLimit;

    /**
     * 状态描述标签，供前端展示："正常" / "损耗超标" / "无进水数据"。
     */
    private String statusLabel;
}
