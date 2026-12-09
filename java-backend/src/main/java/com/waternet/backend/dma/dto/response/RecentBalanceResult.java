package com.waternet.backend.dma.dto.response;

import java.math.BigDecimal;
import java.util.List;

/**
 * 近 5 分钟实时产销差（漏损热力图 / 实时排行 / 实时明细共用数据源）。
 *
 * <p>{@code balanceRate == null} 表示该分区当前没有完整采样窗口（采集停止或
 * 最新完整桶超过 45 秒），前端按“采样不足/回退统计口径”处理。</p>
 *
 * <p>水量字段（{@code totalInflow}/{@code totalTerminal}/{@code balanceAmount}）
 * 是近 5 分钟窗口的累计值，单位 m³；同样在无完整窗口时为 null。</p>
 */
public record RecentBalanceResult(BigDecimal threshold, List<ZoneRate> records) {
    public record ZoneRate(int zoneId, String zoneName, BigDecimal balanceRate, boolean isOverLimit,
                           BigDecimal totalInflow, BigDecimal totalTerminal, BigDecimal balanceAmount) {}
}
