package com.waternet.backend.gis.dto;

import com.waternet.backend.dma.dto.response.BalanceSingleResult;
import com.waternet.backend.dma.dto.response.RecentBalanceResult;
import com.waternet.backend.zeromq.dto.response.DashboardSnapshotResponse;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.ArrayList;
import java.util.List;
import java.time.LocalDateTime;

/** 管网一张图聚合数据。 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class GisOverviewResponse {

    public record ZoneAlert(Integer zoneId, String eventType, LocalDateTime detectedAt) {}

    private boolean collectionManaged;

    private LocalDateTime collectionStartedAt;

    @Builder.Default
    private List<ZoneAlert> zoneAlerts = new ArrayList<>();

    @Builder.Default
    private List<GisPipeSegmentDto> pipeSegments = new ArrayList<>();

    @Builder.Default
    private List<DashboardSnapshotResponse.DeviceReading> deviceReadings = new ArrayList<>();

    @Builder.Default
    private List<LeakPointDto> leakPoints = new ArrayList<>();

    /** AI 判定的疑似漏损管段（来自未结工单），与 pipeSegments 按管段编号关联 */
    @Builder.Default
    private List<AiLeakPipeDto> aiLeakPipes = new ArrayList<>();

    /**
     * 声学相关定位结果（成对噪声仪互相关，米级）。
     *
     * <p>与 {@link #aiLeakPipes} 是**互补的两级**：AI 管段是压力模型法给出的
     * 「可能在哪条管段」，这里是声学给出的「就在这条管段的多少米处」。</p>
     */
    @Builder.Default
    private List<AcousticLocationDto> acousticLocations = new ArrayList<>();

    @Builder.Default
    private List<BalanceSingleResult> balanceRecords = new ArrayList<>();

    private RecentBalanceResult recentBalance;

    /**
     * 产销差率告警阈值（百分点，来自 {@code dma_stat_config.balance_rate_threshold}）。
     *
     * <p>前端「漏损热力图」的配色要用它做**绝对**分档，不能在前端硬编码 ——
     * 这个值用户可以改（{@code PUT /api/dma/config}），硬编码会悄悄跟配置脱节。</p>
     */
    private java.math.BigDecimal balanceRateThreshold;
}
