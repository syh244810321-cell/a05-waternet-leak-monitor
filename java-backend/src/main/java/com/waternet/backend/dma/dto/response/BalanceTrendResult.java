package com.waternet.backend.dma.dto.response;

import com.waternet.backend.dma.enums.StatPeriod;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.List;

/**
 * 分区产销差历史趋势响应。
 * <p>对应接口：{@code GET /api/dma/balance/trend}</p>
 * <p>返回指定分区、指定周期类型的历史统计记录，按起始时间升序，供前端绘制趋势折线图。</p>
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class BalanceTrendResult {

    private Integer  zoneId;
    private String   zoneName;
    private StatPeriod period;

    /**
     * 历史统计记录列表，按 startTime 升序排列。
     * 只返回数据库中已存在的记录。
     */
    private List<BalanceSingleResult> records;
}
