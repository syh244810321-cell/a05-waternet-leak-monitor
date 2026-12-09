package com.waternet.backend.dma.dto.request;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

/**
 * 单分区多日夜间流量趋势统计请求。
 * <p>对应接口：{@code GET /api/dma/flow/single/trend}</p>
 * <p>以今日为基准，向前推 {@link #days} 天，返回每日夜间最小流量统计结果，供前端绘制趋势折线图。</p>
 */
@Data
public class NightFlowTrendQuery {

    /** 目标 DMA 分区 ID，必填 */
    @NotNull(message = "分区ID不能为空")
    private Integer zoneId;

    /**
     * 回溯天数，取值范围 1~365，默认 7。
     * 若查询天数较大且统计数据尚未落库，服务层将只返回已有历史记录，
     * 无记录的日期不会触发实时重算。
     */
    @Min(value = 1, message = "趋势查询天数最小为1天")
    @Max(value = 365, message = "趋势查询天数最大为365天")
    private int days = 7;
}
