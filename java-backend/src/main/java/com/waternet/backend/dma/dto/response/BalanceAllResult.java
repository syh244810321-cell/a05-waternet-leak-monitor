package com.waternet.backend.dma.dto.response;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.List;

/**
 * 全分区产销差批量统计响应。
 * <p>对应接口：{@code GET /api/dma/balance/all}</p>
 * <p>{@link #records} 按产销差率倒序排列，损耗最严重的分区排在前面，便于运维人员快速定位。</p>
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class BalanceAllResult {

    /** 参与统计的分区总数 */
    private int totalZones;

    /** 损耗超标分区数量 */
    private int overLimitCount;

    /**
     * 各分区产销差统计明细，按产销差率倒序排列。
     * 无进水数据（balanceRate 为 null）的分区排在末尾。
     */
    private List<BalanceSingleResult> records;
}
