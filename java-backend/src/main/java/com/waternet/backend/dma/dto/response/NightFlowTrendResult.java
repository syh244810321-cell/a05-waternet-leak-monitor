package com.waternet.backend.dma.dto.response;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.List;

/**
 * 单分区多日夜间流量趋势统计响应。
 * <p>对应接口：{@code GET /api/dma/flow/single/trend}</p>
 * <p>{@link #records} 按日期升序排列，前端可直接用于绘制折线图。</p>
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class NightFlowTrendResult {

    /** 查询分区 ID */
    private Integer zoneId;

    /** 查询分区名称 */
    private String zoneName;

    /** 回溯天数 */
    private int days;

    /**
     * 各日统计明细，按日期升序，只包含数据库中已存在的历史记录。
     * 对于尚无数据的日期不会插入空占位，前端需自行补零。
     */
    private List<NightFlowDayResult> records;
}
