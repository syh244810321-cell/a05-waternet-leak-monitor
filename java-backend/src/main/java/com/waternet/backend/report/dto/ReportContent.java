package com.waternet.backend.report.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;

/**
 * 报表结构化内容，序列化后存入 {@code report_record.content_json}。
 *
 * <p>这是报表的**唯一数据源**：前端页面、Excel 导出、PDF 导出全部消费这一份结构，
 * 避免三处各算一遍导致口径不一致。</p>
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class ReportContent {

    /** 统计周期：1=日 2=周 3=月 4=年 */
    private Short periodType;

    /** 周期中文名，如「日报」 */
    private String periodLabel;

    private LocalDate periodStart;

    private LocalDate periodEnd;

    private LocalDateTime generatedAt;

    /** 全局汇总指标 */
    private Overview overview;

    /** 分区明细 */
    @Builder.Default
    private List<ZoneMetric> zones = new ArrayList<>();

    /** 区间趋势（逐日） */
    private Trend trend;

    /** 与上一周期的环比 */
    private Comparison comparison;

    /** 文字要点，供管理决策快速阅读 */
    @Builder.Default
    private List<String> highlights = new ArrayList<>();

    /** 全局核心指标 */
    @Data
    @Builder
    @NoArgsConstructor
    @AllArgsConstructor
    public static class Overview {
        /** 供水量（m³） */
        private BigDecimal totalInflow;
        /** 用水量 = 售水量（m³） */
        private BigDecimal waterUsage;
        /** 泄漏量（m³）= 供水 − 用水 */
        private BigDecimal leakAmount;
        /** 泄漏率（%）= 泄漏量 / 供水量 */
        private BigDecimal leakRate;
        /** 分区数 / 超限分区数 */
        private Integer zoneCount;
        private Integer overLimitCount;
        /** 设备总数 / 在线数 / 在线率（%） */
        private Integer deviceTotal;
        private Integer deviceOnline;
        private BigDecimal deviceOnlineRate;
        /** 故障设备数（周期内报修过的设备）/ 故障率（%） */
        private Integer faultDeviceCount;
        private BigDecimal faultRate;
        /** 工单：总数 / 已完成 / 完成率（%）/ 平均处理时长（小时） */
        private Integer orderTotal;
        private Integer orderCompleted;
        private BigDecimal orderCompletionRate;
        private BigDecimal avgRepairHours;
        /** 夜间最小流量疑似漏损分区数 */
        private Integer nightRiskCount;
        /** 声波漏点定位处数（实时计算，历史报表中为 0） */
        private Integer leakPointCount;
    }

    /** 单个 DMA 分区指标 */
    @Data
    @Builder
    @NoArgsConstructor
    @AllArgsConstructor
    public static class ZoneMetric {
        private Integer zoneId;
        private String zoneName;
        private BigDecimal totalInflow;
        private BigDecimal waterUsage;
        private BigDecimal leakAmount;
        private BigDecimal leakRate;
        private Boolean overLimit;
        /** 夜间最小流量（m³/h）与是否疑似漏损 */
        private BigDecimal nightMinFlow;
        private Boolean nightRisk;
        private Integer deviceTotal;
        private Integer deviceOnline;
        private Integer faultDeviceCount;
        private BigDecimal faultRate;
        private Integer orderCount;
    }

    /** 区间趋势：逐日数据，供前端画折线 */
    @Data
    @Builder
    @NoArgsConstructor
    @AllArgsConstructor
    public static class Trend {
        @Builder.Default
        private List<String> labels = new ArrayList<>();
        @Builder.Default
        private List<BigDecimal> inflow = new ArrayList<>();
        @Builder.Default
        private List<BigDecimal> waterUsage = new ArrayList<>();
        @Builder.Default
        private List<BigDecimal> leakRate = new ArrayList<>();
    }

    /** 与上一周期的环比变化（百分点或百分比） */
    @Data
    @Builder
    @NoArgsConstructor
    @AllArgsConstructor
    public static class Comparison {
        /** 上一周期区间描述，如「2026-09-10 ~ 2026-09-16」 */
        private String previousRange;
        /** 泄漏率变化（百分点，正数表示恶化） */
        private BigDecimal leakRateDelta;
        /** 供水量变化率（%） */
        private BigDecimal inflowDeltaRate;
        /** 用水量变化率（%） */
        private BigDecimal waterUsageDeltaRate;
    }
}
