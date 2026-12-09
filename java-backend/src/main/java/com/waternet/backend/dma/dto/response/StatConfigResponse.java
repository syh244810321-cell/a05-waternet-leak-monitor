package com.waternet.backend.dma.dto.response;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 统计参数配置响应。
 * <p>对应接口：{@code GET /api/dma/config} 和 {@code PUT /api/dma/config}</p>
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class StatConfigResponse {

    /** 夜间统计起始小时（如 2 表示 02:00） */
    private Short statHourStart;

    /** 夜间统计结束小时（如 4 表示 04:00） */
    private Short statHourEnd;

    /** 夜间最小流量风险阈值（m³/h） */
    private BigDecimal flowRiskThreshold;

    /** 产销差率超标阈值（%） */
    private BigDecimal balanceRateThreshold;

    /** 配置最后修改时间 */
    private LocalDateTime updateTime;
}
