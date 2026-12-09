package com.waternet.backend.dma.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.waternet.backend.dma.dto.response.BalanceAllResult;
import com.waternet.backend.dma.dto.response.BalanceSingleResult;
import com.waternet.backend.dma.dto.response.BalanceTrendResult;
import com.waternet.backend.dma.dto.response.RecentBalanceResult;
import com.waternet.backend.dma.enums.DeviceUse;
import com.waternet.backend.dma.enums.StatPeriod;
import com.waternet.backend.entity.DmaBalanceStat;
import com.waternet.backend.entity.DmaStatConfig;
import com.waternet.backend.entity.DmaZone;
import com.waternet.backend.mapper.DmaBalanceStatMapper;
import com.waternet.backend.mapper.DeviceFlowPressMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.Comparator;
import java.util.List;
import java.util.stream.Collectors;

/**
 * 产销差统计核心服务。
 *
 * <h2>核心公式</h2>
 * <pre>
 *   产销差     = 总进水量 − 总售水量
 *   产销差率   = 产销差 ÷ 总进水量 × 100%
 * </pre>
 *
 * <h2>设备分类规则</h2>
 * <ul>
 *   <li>进水量来源：{@code pipe_device.device_use = 1}（分区入口流量计）</li>
 *   <li>售水量来源：{@code pipe_device.device_use = 2}（用水终端远传水表）</li>
 *   <li>device_use = 0 的通用设备不参与产销差计算</li>
 * </ul>
 *
 * <h2>极值保护</h2>
 * <p>当 totalInflow = 0 时，不执行除法运算，balanceRate 置 null 并返回"无进水数据"状态。</p>
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class BalanceStatService {

    /** 产销差率小数位精度（保留 4 位，如 10.2500%） */
    private static final int RATE_SCALE = 4;

    private final DeviceFlowPressMapper flowPressMapper;
    private final DmaBalanceStatMapper  balanceStatMapper;
    private final DmaStatConfigService  configService;
    private final DmaQueryService       queryService;

    @Transactional(readOnly = true)
    public RecentBalanceResult recent() {
        BigDecimal threshold = configService.getConfig().getBalanceRateThreshold();
        var records = queryService.listAllZoneEntities().stream().map(zone -> {
            // 实时窗口：比率与近 5 分钟进/售水量一起返回，保证热力图、排行、明细表同源同数。
            var view = flowPressMapper.selectRecentZoneBalance(zone.getZoneId());
            BigDecimal rate = view != null ? view.getRate() : null;
            BigDecimal inflow = view != null ? view.getInflow() : null;
            BigDecimal terminal = view != null ? view.getTerminal() : null;
            BigDecimal amount = (inflow != null && terminal != null) ? inflow.subtract(terminal) : null;
            return new RecentBalanceResult.ZoneRate(zone.getZoneId(), zone.getZoneName(), rate,
                    rate != null && rate.compareTo(threshold) > 0, inflow, terminal, amount);
        }).toList();
        return new RecentBalanceResult(threshold, records);
    }

    /**
     * 计算单个分区在指定周期内的产销差，并将结果存入数据库。
     *
     * @param zoneId     目标 DMA 分区 ID
     * @param period     统计周期（DAY/WEEK/MONTH）
     * @param targetDate 目标日期，结合 period 计算起止时间
     * @return 产销差统计结果响应 DTO
     * @throws com.waternet.backend.common.BusinessException 分区不存在时抛出
     */
    @Transactional
    public BalanceSingleResult statSingle(Integer zoneId, StatPeriod period, LocalDate targetDate) {
        DmaZone       zone   = queryService.loadZone(zoneId);
        DmaStatConfig config = configService.getConfig();

        // 根据周期类型计算统计区间
        LocalDateTime startTime = period.resolveStartTime(targetDate);
        LocalDateTime endTime   = period.resolveEndTime(targetDate);

        // 在数据库层分别汇总进水量和售水量（避免 JVM 内存压力）
        BigDecimal totalInflow   = flowPressMapper.selectFlowSumByZoneAndUse(
                zoneId, DeviceUse.INFLOW.getValue(), startTime, endTime);
        BigDecimal totalTerminal = flowPressMapper.selectFlowSumByZoneAndUse(
                zoneId, DeviceUse.TERMINAL.getValue(), startTime, endTime);

        // 计算产销差及产销差率
        BalanceMetrics metrics = computeMetrics(totalInflow, totalTerminal, config.getBalanceRateThreshold());

        // 持久化统计结果
        //
        // 幂等写入：同一 (分区, 周期, 起始时间) 先删后插，只保留最新一条。
        // 这个方法同时被 GET /api/dma/balance/all（前端页面会反复调用）和定时任务使用，
        // 直接 insert 会不断堆积重复行 —— 实测曾堆积到 222 倍，
        // 任何基于 dma_balance_stat 的汇总（报表、看板）都会被放大成完全错误的结果。
        DmaBalanceStat entity = buildEntity(zoneId, period, startTime, endTime, totalInflow, totalTerminal, metrics);
        balanceStatMapper.delete(new LambdaQueryWrapper<DmaBalanceStat>()
                .eq(DmaBalanceStat::getZoneId, zoneId)
                .eq(DmaBalanceStat::getPeriodType, period.getValue())
                .eq(DmaBalanceStat::getStartTime, startTime));
        balanceStatMapper.insert(entity);

        log.debug("产销差统计完成 | zoneId={} period={} startTime={} balanceRate={} isOverLimit={}",
                zoneId, period, startTime, metrics.balanceRate, metrics.isOverLimit);

        return buildSingleResult(zone, period, startTime, endTime, totalInflow, totalTerminal, metrics);
    }

    /**
     * 批量统计所有分区在指定周期的产销差，按产销差率倒序排列。
     *
     * @param period     统计周期
     * @param targetDate 目标日期
     * @return 全分区汇总结果
     */
    @Transactional
    public BalanceAllResult statAll(StatPeriod period, LocalDate targetDate) {
        List<DmaZone> zones = queryService.listAllZoneEntities();
        log.info("开始批量产销差统计，共 {} 个分区，周期：{}，目标日期：{}", zones.size(), period, targetDate);

        List<BalanceSingleResult> results = zones.stream()
                .map(zone -> {
                    try {
                        return statSingle(zone.getZoneId(), period, targetDate);
                    } catch (Exception ex) {
                        log.error("分区 {} 产销差统计失败：{}", zone.getZoneId(), ex.getMessage());
                        return null;
                    }
                })
                .filter(r -> r != null)
                // 按产销差率倒序排列，null 排末尾（无进水数据的分区）
                .sorted(Comparator.comparing(BalanceSingleResult::getBalanceRate,
                        Comparator.nullsLast(Comparator.reverseOrder())))
                .collect(Collectors.toList());

        long overLimitCount = results.stream()
                .filter(r -> Boolean.TRUE.equals(r.getIsOverLimit()))
                .count();

        log.info("批量产销差统计完成：成功 {} 个分区，其中损耗超标 {} 个", results.size(), overLimitCount);

        return BalanceAllResult.builder()
                .totalZones(results.size())
                .overLimitCount((int) overLimitCount)
                .records(results)
                .build();
    }

    /**
     * 查询单分区产销差历史趋势（从已落库结果表读取，不重算原始数据）。
     *
     * @param zoneId     目标分区 ID
     * @param period     统计周期类型（筛选同类型历史记录）
     * @param targetDate 以此日期为基准，向前回溯 12 个统计周期
     * @return 趋势数据，按起始时间升序
     */
    public BalanceTrendResult queryTrend(Integer zoneId, StatPeriod period, LocalDate targetDate) {
        DmaZone       zone   = queryService.loadZone(zoneId);
        DmaStatConfig config = configService.getConfig();

        // 回溯 12 个统计周期的起始时间
        LocalDateTime trendStart = resolveTrendStart(period, targetDate);
        LocalDateTime endTime    = period.resolveEndTime(targetDate);

        List<DmaBalanceStat> stats = balanceStatMapper.selectList(
                new LambdaQueryWrapper<DmaBalanceStat>()
                        .eq(DmaBalanceStat::getZoneId, zoneId)
                        .eq(DmaBalanceStat::getPeriodType, period.getValue())
                        .ge(DmaBalanceStat::getStartTime, trendStart)
                        .lt(DmaBalanceStat::getStartTime, endTime)
                        .orderByAsc(DmaBalanceStat::getStartTime)
        );

        List<BalanceSingleResult> records = stats.stream()
                .map(stat -> toSingleResult(stat, zone, period, config))
                .collect(Collectors.toList());

        return BalanceTrendResult.builder()
                .zoneId(zoneId)
                .zoneName(zone.getZoneName())
                .period(period)
                .records(records)
                .build();
    }

    // ── 私有辅助：指标计算 ────────────────────────────────────

    /**
     * 根据进水量和售水量计算产销差、产销差率及超标状态。
     *
     * @param inflow    总进水量
     * @param terminal  总售水量
     * @param threshold 产销差率超标阈值（来自配置）
     * @return 封装的计算指标
     */
    private BalanceMetrics computeMetrics(BigDecimal inflow, BigDecimal terminal, BigDecimal threshold) {
        BalanceMetrics m = new BalanceMetrics();
        m.balanceAmount = inflow.subtract(terminal);

        if (inflow.compareTo(BigDecimal.ZERO) == 0) {
            // 极值保护：总进水量为 0 时禁止做除法，返回"无进水数据"状态
            m.balanceRate  = null;
            m.isOverLimit  = false;
            m.statusLabel  = "无进水数据";
        } else {
            // 产销差率（%）= 产销差 / 总进水量 × 100，保留 4 位小数
            m.balanceRate = m.balanceAmount
                    .multiply(BigDecimal.valueOf(100))
                    .divide(inflow, RATE_SCALE, RoundingMode.HALF_UP);
            m.isOverLimit = m.balanceRate.compareTo(threshold) > 0;
            m.statusLabel = m.isOverLimit ? "损耗超标" : "正常";
        }
        return m;
    }

    private DmaBalanceStat buildEntity(Integer zoneId, StatPeriod period,
                                        LocalDateTime startTime, LocalDateTime endTime,
                                        BigDecimal totalInflow, BigDecimal totalTerminal,
                                        BalanceMetrics m) {
        DmaBalanceStat entity = new DmaBalanceStat();
        entity.setZoneId(zoneId);
        entity.setPeriodType(period.getValue());
        entity.setStartTime(startTime);
        entity.setEndTime(endTime);
        entity.setTotalInflow(totalInflow);
        entity.setTotalTerminal(totalTerminal);
        entity.setBalanceAmount(m.balanceAmount);
        entity.setBalanceRate(m.balanceRate);
        entity.setIsOverLimit(m.isOverLimit);
        entity.setCreateTime(LocalDateTime.now());
        return entity;
    }

    private BalanceSingleResult buildSingleResult(DmaZone zone, StatPeriod period,
                                                   LocalDateTime startTime, LocalDateTime endTime,
                                                   BigDecimal totalInflow, BigDecimal totalTerminal,
                                                   BalanceMetrics m) {
        return BalanceSingleResult.builder()
                .zoneId(zone.getZoneId())
                .zoneName(zone.getZoneName())
                .period(period)
                .startTime(startTime)
                .endTime(endTime)
                .totalInflow(totalInflow)
                .totalTerminal(totalTerminal)
                .balanceAmount(m.balanceAmount)
                .balanceRate(m.balanceRate)
                .isOverLimit(m.isOverLimit)
                .statusLabel(m.statusLabel)
                .build();
    }

    /** 从历史数据库记录构建响应 DTO，不重算原始流量数据。 */
    private BalanceSingleResult toSingleResult(DmaBalanceStat stat, DmaZone zone,
                                                StatPeriod period, DmaStatConfig config) {
        String label;
        if (stat.getBalanceRate() == null) {
            label = "无进水数据";
        } else {
            label = Boolean.TRUE.equals(stat.getIsOverLimit()) ? "损耗超标" : "正常";
        }

        return BalanceSingleResult.builder()
                .zoneId(zone.getZoneId())
                .zoneName(zone.getZoneName())
                .period(period)
                .startTime(stat.getStartTime())
                .endTime(stat.getEndTime())
                .totalInflow(stat.getTotalInflow())
                .totalTerminal(stat.getTotalTerminal())
                .balanceAmount(stat.getBalanceAmount())
                .balanceRate(stat.getBalanceRate())
                .isOverLimit(stat.getIsOverLimit())
                .statusLabel(label)
                .build();
    }

    /**
     * 计算趋势查询的起始时间（回溯 12 个统计周期）。
     * 例如：周期=MONTH，targetDate=2026-06，则回溯 12 个月到 2025-07 月初。
     */
    private LocalDateTime resolveTrendStart(StatPeriod period, LocalDate targetDate) {
        LocalDate trendStartDate = switch (period) {
            case DAY   -> targetDate.minusDays(29);    // 近 30 天
            case WEEK  -> targetDate.minusWeeks(11);   // 近 12 周
            case MONTH -> targetDate.minusMonths(11);  // 近 12 个月
            case YEAR  -> targetDate.minusYears(4);    // 近 5 年
        };
        return period.resolveStartTime(trendStartDate);
    }

    // ── 内部值对象（仅限本类使用）─────────────────────────────

    /** 产销差各派生指标的临时容器，避免方法签名过长。 */
    private static class BalanceMetrics {
        BigDecimal balanceAmount;
        BigDecimal balanceRate;
        boolean    isOverLimit;
        String     statusLabel;
    }
}
