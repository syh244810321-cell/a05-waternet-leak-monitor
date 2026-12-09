package com.waternet.backend.dma.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.waternet.backend.dma.dto.internal.NightFlowAggRow;
import com.waternet.backend.dma.dto.response.NightFlowDayResult;
import com.waternet.backend.dma.dto.response.NightFlowTrendResult;
import com.waternet.backend.dma.enums.FlowDataStatus;
import com.waternet.backend.entity.DmaNightFlowStat;
import com.waternet.backend.entity.DmaStatConfig;
import com.waternet.backend.entity.DmaZone;
import com.waternet.backend.mapper.DmaNightFlowStatMapper;
import com.waternet.backend.mapper.DeviceFlowPressMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;
import java.util.stream.Collectors;

/**
 * 夜间最小流量统计核心服务。
 *
 * <h2>业务逻辑</h2>
 * <ol>
 *   <li>从 {@link DmaStatConfigService} 读取当前统计时段配置（默认 02:00~04:00）</li>
 *   <li>调用 {@link DeviceFlowPressMapper#selectNightFlowAgg} 在数据库层完成 MIN/AVG/COUNT 聚合，
 *       避免将海量时序数据加载到 JVM</li>
 *   <li>计算数据有效率（validCount / sampleCount × 100），低于 30% 则标记结果无效</li>
 *   <li>对比配置的风险阈值，标记疑似漏损分区</li>
 *   <li>通过 UPSERT 将结果持久化，支持同一天重复触发统计</li>
 * </ol>
 *
 * <h2>脏数据防御</h2>
 * <p>数据库层面已有 CHECK 约束保证 flow_value ∈ [0, 500]，NULL 值由 SQL AVG/MIN 自动跳过。</p>
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class NightFlowStatService {

    /** 数据有效率最低阈值（30%），低于此值认为统计结果不可靠 */
    private static final BigDecimal MIN_VALIDITY_RATE = new BigDecimal("30.00");

    private final DeviceFlowPressMapper  flowPressMapper;
    private final DmaNightFlowStatMapper nightFlowStatMapper;
    private final DmaStatConfigService   configService;
    private final DmaQueryService        queryService;

    /**
     * 统计单个分区单日的夜间最小流量，并将结果持久化（UPSERT）。
     *
     * @param zoneId   目标 DMA 分区 ID
     * @param statDate 统计日期
     * @return 统计结果响应 DTO
     * @throws com.waternet.backend.common.BusinessException 分区不存在时抛出
     */
    @Transactional
    public NightFlowDayResult statSingleDay(Integer zoneId, LocalDate statDate) {
        DmaZone       zone   = queryService.loadZone(zoneId);
        DmaStatConfig config = configService.getConfig();

        // 构建夜间统计时间窗口 [startTime, endTime)
        LocalDateTime startTime = statDate.atTime(config.getStatHourStart(), 0, 0);
        LocalDateTime endTime   = statDate.atTime(config.getStatHourEnd(),   0, 0);

        // 数据库层聚合计算，避免 JVM 内存压力
        NightFlowAggRow agg = flowPressMapper.selectNightFlowAgg(zoneId, startTime, endTime);

        // 计算派生指标
        NightFlowMetrics metrics = computeMetrics(agg, config.getFlowRiskThreshold());

        // 持久化（UPSERT：同一分区同一日期覆盖旧结果）
        nightFlowStatMapper.upsert(
                zoneId,
                statDate,
                metrics.minFlow,
                metrics.avgFlow,
                metrics.sampleCount,
                metrics.validCount,
                metrics.validityRate,
                metrics.isValid,
                metrics.isRisk
        );

        log.debug("夜间流量统计完成 | zoneId={} statDate={} minFlow={} isRisk={}",
                zoneId, statDate, metrics.minFlow, metrics.isRisk);

        return buildDayResult(zone, statDate, config, metrics);
    }

    /**
     * 批量统计所有分区当日的夜间最小流量。
     * <p>顺序遍历所有有效分区，确保数据库连接不过度并发占用。
     * 对于大型系统（分区数 > 100），建议将此方法标记 {@code @Async} 异步执行。</p>
     *
     * @param statDate 统计日期（通常为当日）
     * @return 所有分区的统计结果列表
     */
    @Transactional
    public List<NightFlowDayResult> batchStatAllZones(LocalDate statDate) {
        List<DmaZone> zones = queryService.listAllZoneEntities();
        log.info("开始批量夜间流量统计，共 {} 个分区，统计日期：{}", zones.size(), statDate);

        List<NightFlowDayResult> results = zones.stream()
                .map(zone -> {
                    try {
                        return statSingleDay(zone.getZoneId(), statDate);
                    } catch (Exception ex) {
                        // 单个分区失败不阻断整批统计，记录日志后跳过
                        log.error("分区 {} 夜间流量统计失败：{}", zone.getZoneId(), ex.getMessage());
                        return null;
                    }
                })
                .filter(r -> r != null)
                .collect(Collectors.toList());

        long riskCount = results.stream().filter(r -> Boolean.TRUE.equals(r.getIsRisk())).count();
        log.info("批量夜间流量统计完成：成功 {} 个分区，其中疑似漏损 {} 个", results.size(), riskCount);
        return results;
    }

    /**
     * 查询单分区多日夜间流量历史趋势（从已落库的统计结果表读取，无需重算）。
     *
     * @param zoneId 目标分区 ID
     * @param days   回溯天数（1~365）
     * @return 趋势数据，按日期升序
     */
    public NightFlowTrendResult queryTrend(Integer zoneId, int days) {
        DmaZone       zone   = queryService.loadZone(zoneId);
        DmaStatConfig config = configService.getConfig();

        LocalDate endDate   = LocalDate.now();
        LocalDate startDate = endDate.minusDays(days - 1L);

        List<DmaNightFlowStat> stats = nightFlowStatMapper.selectList(
                new LambdaQueryWrapper<DmaNightFlowStat>()
                        .eq(DmaNightFlowStat::getZoneId, zoneId)
                        .ge(DmaNightFlowStat::getStatDate, startDate)
                        .le(DmaNightFlowStat::getStatDate, endDate)
                        .orderByAsc(DmaNightFlowStat::getStatDate)
        );

        List<NightFlowDayResult> records = stats.stream()
                .map(stat -> toTrendRecord(stat, zone, config))
                .collect(Collectors.toList());

        return NightFlowTrendResult.builder()
                .zoneId(zoneId)
                .zoneName(zone.getZoneName())
                .days(days)
                .records(records)
                .build();
    }

    // ── 私有辅助：指标计算 ────────────────────────────────────

    /**
     * 根据原始聚合行计算所有派生统计指标。
     *
     * @param agg            数据库聚合结果（可能为 null 或全字段为 0）
     * @param riskThreshold  流量风险阈值（来自配置）
     * @return 封装后的计算结果
     */
    private NightFlowMetrics computeMetrics(NightFlowAggRow agg, BigDecimal riskThreshold) {
        NightFlowMetrics m = new NightFlowMetrics();

        if (agg == null || agg.getTotalCount() == 0) {
            // 时段内无任何采样数据
            m.sampleCount  = 0;
            m.validCount   = 0;
            m.dataStatus   = FlowDataStatus.NO_DATA;
            m.isValid      = false;
            m.isRisk       = false;
            return m;
        }

        m.minFlow    = agg.getMinFlow();
        m.avgFlow    = agg.getAvgFlow();
        m.sampleCount = agg.getTotalCount();
        m.validCount  = agg.getValidCount();

        // 有效率 = 有效条数 / 总条数 × 100，保留 2 位小数
        if (m.sampleCount > 0) {
            m.validityRate = BigDecimal.valueOf(m.validCount)
                    .multiply(BigDecimal.valueOf(100))
                    .divide(BigDecimal.valueOf(m.sampleCount), 2, RoundingMode.HALF_UP);
        }

        // 判断数据质量
        if (m.validCount == 0) {
            m.dataStatus = FlowDataStatus.NO_DATA;
            m.isValid    = false;
        } else if (m.validityRate.compareTo(MIN_VALIDITY_RATE) < 0) {
            m.dataStatus = FlowDataStatus.INSUFFICIENT;
            m.isValid    = false;
        } else {
            m.dataStatus = FlowDataStatus.VALID;
            m.isValid    = true;
        }

        // 漏损风险判断：数据有效 且 最小流量超过阈值
        m.isRisk = m.isValid
                && m.minFlow != null
                && m.minFlow.compareTo(riskThreshold) > 0;

        return m;
    }

    private NightFlowDayResult buildDayResult(DmaZone zone, LocalDate statDate,
                                               DmaStatConfig config, NightFlowMetrics m) {
        return NightFlowDayResult.builder()
                .zoneId(zone.getZoneId())
                .zoneName(zone.getZoneName())
                .statDate(statDate)
                .statHourStart(config.getStatHourStart())
                .statHourEnd(config.getStatHourEnd())
                .minNightFlow(m.minFlow)
                .avgNightFlow(m.avgFlow)
                .sampleCount(m.sampleCount)
                .validCount(m.validCount)
                .dataValidityRate(m.validityRate)
                .dataStatus(m.dataStatus)
                .isValid(m.isValid)
                .isRisk(m.isRisk)
                .build();
    }

    /** 从已落库的历史统计记录构建响应 DTO（不重算原始数据）。 */
    private NightFlowDayResult toTrendRecord(DmaNightFlowStat stat, DmaZone zone,
                                              DmaStatConfig config) {
        FlowDataStatus status;
        if (stat.getSampleCount() == 0) {
            status = FlowDataStatus.NO_DATA;
        } else if (!Boolean.TRUE.equals(stat.getIsValid())) {
            status = FlowDataStatus.INSUFFICIENT;
        } else {
            status = FlowDataStatus.VALID;
        }

        return NightFlowDayResult.builder()
                .zoneId(zone.getZoneId())
                .zoneName(zone.getZoneName())
                .statDate(stat.getStatDate())
                .statHourStart(config.getStatHourStart())
                .statHourEnd(config.getStatHourEnd())
                .minNightFlow(stat.getMinNightFlow())
                .avgNightFlow(stat.getAvgNightFlow())
                .sampleCount(stat.getSampleCount())
                .validCount(stat.getValidCount())
                .dataValidityRate(stat.getDataValidityRate())
                .dataStatus(status)
                .isValid(stat.getIsValid())
                .isRisk(stat.getIsRisk())
                .build();
    }

    // ── 内部值对象（仅限本类使用）─────────────────────────────

    /** 夜间流量各派生指标的临时容器，避免方法签名过长。 */
    private static class NightFlowMetrics {
        BigDecimal    minFlow;
        BigDecimal    avgFlow;
        int           sampleCount;
        int           validCount;
        BigDecimal    validityRate;
        FlowDataStatus dataStatus = FlowDataStatus.NO_DATA;
        boolean       isValid;
        boolean       isRisk;
    }
}
