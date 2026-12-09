package com.waternet.backend.dma.dto.request;

import jakarta.validation.constraints.NotNull;
import lombok.Data;
import org.springframework.format.annotation.DateTimeFormat;

import java.time.LocalDate;

/**
 * 单分区单日夜间最小流量统计请求。
 * <p>对应接口：{@code GET /api/dma/flow/single/day}</p>
 */
@Data
public class NightFlowSingleQuery {

    /** 目标 DMA 分区 ID，必填 */
    @NotNull(message = "分区ID不能为空")
    private Integer zoneId;

    /**
     * 统计日期，必填，格式 {@code yyyy-MM-dd}。
     * 统计时段由配置决定（默认 02:00~04:00）。
     */
    @NotNull(message = "统计日期不能为空")
    @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
    private LocalDate statDate;
}
