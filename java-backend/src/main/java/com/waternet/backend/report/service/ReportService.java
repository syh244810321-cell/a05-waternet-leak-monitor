package com.waternet.backend.report.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.waternet.backend.dma.enums.StatPeriod;
import com.waternet.backend.entity.DmaBalanceStat;
import com.waternet.backend.entity.DmaNightFlowStat;
import com.waternet.backend.entity.DmaZone;
import com.waternet.backend.entity.PipeDevice;
import com.waternet.backend.entity.RepairOrder;
import com.waternet.backend.entity.ReportRecord;
import com.waternet.backend.mapper.DmaBalanceStatMapper;
import com.waternet.backend.mapper.DmaNightFlowStatMapper;
import com.waternet.backend.mapper.DmaZoneMapper;
import com.waternet.backend.mapper.PipeDeviceMapper;
import com.waternet.backend.mapper.RepairOrderMapper;
import com.waternet.backend.mapper.ReportRecordMapper;
import com.waternet.backend.report.dto.ReportContent;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

/**
 * 报表聚合服务：把分散在产销差、夜间流量、设备台账、抢修工单里的数据，
 * 按日/周/月/年聚合成一份可用于管理决策的报表。
 *
 * <h2>指标口径</h2>
 * <ul>
 *   <li><b>用水量</b> = 售水量 = {@code dma_balance_stat.total_terminal}（终端计量设备累计流量）</li>
 *   <li><b>泄漏率</b> = 泄漏量 / 供水量 = {@code (total_inflow − total_terminal) / total_inflow}</li>
 *   <li><b>设备故障率</b> = 周期内产生过报修工单的设备数 / 设备总数</li>
 *   <li><b>设备在线率</b> = {@code device_status = true} 的设备数 / 设备总数</li>
 *   <li><b>夜间疑似漏损</b> = {@code dma_night_flow_stat.is_risk}（夜间最小流量 > 配置阈值）</li>
 * </ul>
 *
 * <p><b>为什么报表要落快照</b>：产销差、夜间流量都是周期性批量写入的历史表，
 * 但设备在线状态、工单状态会随时间变化。报表一旦生成就固定下来，
 * 才能保证"上个月的月报"以后再看还是当时的样子。</p>
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class ReportService {

    private static final DateTimeFormatter DATE_FMT = DateTimeFormatter.ofPattern("yyyy-MM-dd");
    private static final DateTimeFormatter DATETIME_FMT = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm");

    private final DmaBalanceStatMapper balanceStatMapper;
    private final DmaNightFlowStatMapper nightFlowStatMapper;
    private final DmaZoneMapper zoneMapper;
    private final PipeDeviceMapper deviceMapper;
    private final RepairOrderMapper orderMapper;
    private final ReportRecordMapper reportRecordMapper;
    private final ObjectMapper objectMapper;

    // ------------------------------------------------------------------ 对外入口

    /**
     * 生成并归档一份报表。同一 (周期, 区间) 重复生成时覆盖旧记录。
     */
    @Transactional
    public ReportRecord generate(StatPeriod period, LocalDate targetDate) {
        ReportContent content = buildContent(period, targetDate);

        ReportRecord record = new ReportRecord();
        record.setPeriodType(period.getValue());
        record.setPeriodStart(content.getPeriodStart());
        record.setPeriodEnd(content.getPeriodEnd());
        record.setTitle(buildTitle(period, content));
        record.setSummary(buildSummary(content));
        try {
            record.setContentJson(objectMapper.writeValueAsString(content));
        } catch (Exception ex) {
            throw new IllegalStateException("报表结构化内容序列化失败: " + ex.getMessage(), ex);
        }
        record.setContentMd(toMarkdown(content));
        record.setCreateTime(LocalDateTime.now());

        // 覆盖式写入：先删同键旧记录，避免像 dma_balance_stat 那样堆积重复行
        reportRecordMapper.delete(new LambdaQueryWrapper<ReportRecord>()
                .eq(ReportRecord::getPeriodType, period.getValue())
                .eq(ReportRecord::getPeriodStart, content.getPeriodStart())
                .eq(ReportRecord::getPeriodEnd, content.getPeriodEnd()));
        reportRecordMapper.insert(record);
        return record;
    }

    /** 列表查询（不含大字段） */
    public List<ReportRecord> list(Short periodType, int limit) {
        LambdaQueryWrapper<ReportRecord> wrapper = new LambdaQueryWrapper<ReportRecord>()
                .select(ReportRecord.class, f -> !"content_json".equals(f.getColumn())
                        && !"content_md".equals(f.getColumn()))
                .orderByDesc(ReportRecord::getPeriodStart)
                .orderByDesc(ReportRecord::getReportId)
                .last("LIMIT " + Math.max(1, Math.min(limit, 200)));
        if (periodType != null) {
            wrapper.eq(ReportRecord::getPeriodType, periodType);
        }
        return reportRecordMapper.selectList(wrapper);
    }

    /** 详情：把 JSON 还原成结构化对象 */
    public ReportContent detail(Long reportId) {
        ReportRecord record = reportRecordMapper.selectById(reportId);
        if (record == null) {
            return null;
        }
        try {
            return objectMapper.readValue(record.getContentJson(), ReportContent.class);
        } catch (Exception ex) {
            throw new IllegalStateException("报表内容反序列化失败: " + ex.getMessage(), ex);
        }
    }

    public ReportRecord findRecord(Long reportId) {
        return reportRecordMapper.selectById(reportId);
    }

    /** 不落库地预览某个周期的报表（供前端"立即生成"用） */
    public ReportContent preview(StatPeriod period, LocalDate targetDate) {
        return buildContent(period, targetDate);
    }

    // ------------------------------------------------------------------ 聚合核心

    public ReportContent buildContent(StatPeriod period, LocalDate targetDate) {
        LocalDate start = period.resolveStartTime(targetDate).toLocalDate();
        LocalDate end = period.resolveEndTime(targetDate).toLocalDate().minusDays(1);

        Snapshot current = load(period, start, end);
        ReportContent.Overview overview = buildOverview(current);

        ReportContent content = ReportContent.builder()
                .periodType(period.getValue())
                .periodLabel(period.getLabel() + "报")
                .periodStart(start)
                .periodEnd(end)
                .generatedAt(LocalDateTime.now())
                .overview(overview)
                .zones(buildZoneMetrics(current, start, end))
                .trend(buildTrend(period, start, end))
                .comparison(buildComparison(period, targetDate, overview))
                .build();
        content.setHighlights(buildHighlights(content));
        return content;
    }

    /** 一个周期内用到的全部原始数据 */
    private record Snapshot(List<DmaBalanceStat> balance,
                            List<DmaNightFlowStat> nightFlow,
                            List<PipeDevice> devices,
                            List<RepairOrder> orders,
                            Map<Integer, String> zoneNames) {
    }

    /**
     * 产销差统计行的防御性去重：同一 (分区, 周期, 起始时间) 只保留 create_time 最新的一条。
     *
     * <p>{@code BalanceStatService.statSingle} 原先是裸 insert，而它同时被一个会写库的
     * GET 接口和定时任务使用，页面刷新就会重复插入（实测堆积过 222 倍）。
     * 服务端已改为幂等写入，这里再兜一层：即便库里还有历史遗留的重复行，
     * 报表也不会因为重复而把汇总值放大。</p>
     */
    private List<DmaBalanceStat> dedupe(List<DmaBalanceStat> rows) {
        Map<String, DmaBalanceStat> latest = new LinkedHashMap<>();
        for (DmaBalanceStat row : rows) {
            String key = row.getZoneId() + "|" + row.getPeriodType() + "|" + row.getStartTime();
            DmaBalanceStat current = latest.get(key);
            if (current == null || isNewerThan(row, current)) {
                latest.put(key, row);
            }
        }
        return new ArrayList<>(latest.values());
    }

    private boolean isNewerThan(DmaBalanceStat a, DmaBalanceStat b) {
        LocalDateTime ta = a.getCreateTime();
        LocalDateTime tb = b.getCreateTime();
        if (ta == null) {
            return false;
        }
        if (tb == null) {
            return true;
        }
        int cmp = ta.compareTo(tb);
        if (cmp != 0) {
            return cmp > 0;
        }
        return a.getStatId() != null && b.getStatId() != null && a.getStatId() > b.getStatId();
    }

    private Snapshot load(StatPeriod period, LocalDate start, LocalDate end) {
        // 产销差统计行的 start_time 一定等于周期起始（日=当天 00:00、周=周一 00:00、月=1 日 00:00、
        // 年=1 月 1 日 00:00，由 StatPeriod.resolveStartTime 统一决定），所以直接等值匹配最稳。
        //
        // 不要用 [start, end) 区间去"包含"目标日期：LocalTime.MAX = 23:59:59.999999999
        // 超出 PostgreSQL timestamp 的微秒精度，会被进位成次日 00:00:00，
        // 结果把下一天的记录也匹配进来（实测日报供水被算成两天的量）。
        List<DmaBalanceStat> balance = dedupe(balanceStatMapper.selectList(new LambdaQueryWrapper<DmaBalanceStat>()
                .eq(DmaBalanceStat::getPeriodType, period.getValue())
                .eq(DmaBalanceStat::getStartTime, start.atStartOfDay())));

        List<DmaNightFlowStat> nightFlow = nightFlowStatMapper.selectList(
                new LambdaQueryWrapper<DmaNightFlowStat>()
                        .ge(DmaNightFlowStat::getStatDate, start)
                        .le(DmaNightFlowStat::getStatDate, end));

        List<PipeDevice> devices = deviceMapper.selectList(new LambdaQueryWrapper<PipeDevice>()
                .eq(PipeDevice::getIsDelete, false));

        List<RepairOrder> orders = orderMapper.selectList(new LambdaQueryWrapper<RepairOrder>()
                .eq(RepairOrder::getIsDelete, false)
                .ge(RepairOrder::getCreateTime, start.atStartOfDay())
                .lt(RepairOrder::getCreateTime, end.plusDays(1).atStartOfDay()));

        Map<Integer, String> zoneNames = new LinkedHashMap<>();
        for (DmaZone zone : zoneMapper.selectList(null)) {
            zoneNames.put(zone.getZoneId(), zone.getZoneName());
        }
        return new Snapshot(balance, nightFlow, devices, orders, zoneNames);
    }

    private ReportContent.Overview buildOverview(Snapshot s) {
        BigDecimal inflow = sum(s.balance(), DmaBalanceStat::getTotalInflow);
        BigDecimal usage = sum(s.balance(), DmaBalanceStat::getTotalTerminal);
        BigDecimal leak = inflow.subtract(usage);

        int deviceTotal = s.devices().size();
        long deviceOnline = s.devices().stream()
                .filter(d -> Boolean.TRUE.equals(d.getDeviceStatus())).count();

        Set<String> faultDevices = s.orders().stream()
                .map(RepairOrder::getDeviceId).collect(Collectors.toSet());

        long completed = s.orders().stream()
                .filter(o -> Short.valueOf((short) 2).equals(o.getOrderStatus())).count();
        List<Long> repairMinutes = s.orders().stream()
                .filter(o -> o.getFinishTime() != null && o.getCreateTime() != null)
                .map(o -> Duration.between(o.getCreateTime(), o.getFinishTime()).toMinutes())
                .filter(m -> m >= 0)
                .toList();

        long nightRisk = s.nightFlow().stream()
                .filter(n -> Boolean.TRUE.equals(n.getIsRisk())).count();

        return ReportContent.Overview.builder()
                .totalInflow(inflow)
                .waterUsage(usage)
                .leakAmount(leak)
                .leakRate(rate(leak, inflow))
                .zoneCount(s.balance().stream().map(DmaBalanceStat::getZoneId).distinct().toList().size())
                .overLimitCount((int) s.balance().stream()
                        .filter(b -> Boolean.TRUE.equals(b.getIsOverLimit())).count())
                .deviceTotal(deviceTotal)
                .deviceOnline((int) deviceOnline)
                .deviceOnlineRate(percent(deviceOnline, deviceTotal))
                .faultDeviceCount(faultDevices.size())
                .faultRate(percent(faultDevices.size(), deviceTotal))
                .orderTotal(s.orders().size())
                .orderCompleted((int) completed)
                .orderCompletionRate(percent(completed, s.orders().size()))
                .avgRepairHours(repairMinutes.isEmpty() ? null
                        : BigDecimal.valueOf(repairMinutes.stream().mapToLong(Long::longValue).average().orElse(0))
                                .divide(BigDecimal.valueOf(60), 2, RoundingMode.HALF_UP))
                .nightRiskCount((int) nightRisk)
                .leakPointCount(0)
                .build();
    }

    private List<ReportContent.ZoneMetric> buildZoneMetrics(Snapshot s, LocalDate start, LocalDate end) {
        Map<Integer, List<DmaNightFlowStat>> nightByZone = s.nightFlow().stream()
                .collect(Collectors.groupingBy(DmaNightFlowStat::getZoneId));
        Map<Integer, List<RepairOrder>> orderByZone = new HashMap<>();
        Map<String, Integer> deviceZone = s.devices().stream()
                .collect(Collectors.toMap(PipeDevice::getDeviceId, PipeDevice::getZoneId, (a, b) -> a));
        for (RepairOrder o : s.orders()) {
            Integer zone = deviceZone.get(o.getDeviceId());
            if (zone != null) {
                orderByZone.computeIfAbsent(zone, k -> new ArrayList<>()).add(o);
            }
        }

        List<ReportContent.ZoneMetric> list = new ArrayList<>();
        for (DmaBalanceStat b : s.balance().stream()
                .sorted(Comparator.comparing(DmaBalanceStat::getZoneId)).toList()) {
            int zoneId = b.getZoneId();
            List<DmaNightFlowStat> nights = nightByZone.getOrDefault(zoneId, List.of());
            List<PipeDevice> zoneDevices = s.devices().stream()
                    .filter(d -> Integer.valueOf(zoneId).equals(d.getZoneId())).toList();
            List<RepairOrder> zoneOrders = orderByZone.getOrDefault(zoneId, List.of());
            Set<String> faultDevices = zoneOrders.stream()
                    .map(RepairOrder::getDeviceId).collect(Collectors.toSet());
            long online = zoneDevices.stream()
                    .filter(d -> Boolean.TRUE.equals(d.getDeviceStatus())).count();

            BigDecimal minNight = nights.stream()
                    .map(DmaNightFlowStat::getMinNightFlow)
                    .filter(java.util.Objects::nonNull)
                    .min(Comparator.naturalOrder()).orElse(null);

            list.add(ReportContent.ZoneMetric.builder()
                    .zoneId(zoneId)
                    .zoneName(s.zoneNames().getOrDefault(zoneId, "DMA-" + zoneId))
                    .totalInflow(b.getTotalInflow())
                    .waterUsage(b.getTotalTerminal())
                    .leakAmount(b.getBalanceAmount())
                    .leakRate(b.getBalanceRate())
                    .overLimit(b.getIsOverLimit())
                    .nightMinFlow(minNight)
                    .nightRisk(nights.stream().anyMatch(n -> Boolean.TRUE.equals(n.getIsRisk())))
                    .deviceTotal(zoneDevices.size())
                    .deviceOnline((int) online)
                    .faultDeviceCount(faultDevices.size())
                    .faultRate(percent(faultDevices.size(), zoneDevices.size()))
                    .orderCount(zoneOrders.size())
                    .build());
        }
        return list;
    }

    /** 逐日趋势：从日周期数据里取区间内的每一天 */
    private ReportContent.Trend buildTrend(StatPeriod period, LocalDate start, LocalDate end) {
        // 日报区间只有一天，趋势图就一个点、毫无信息量。
        // 所以日报改用"近 30 天"做背景趋势（口径与 BalanceStatService.resolveTrendStart 一致），
        // 其余周期仍按自身区间取。
        LocalDate trendStart = period == StatPeriod.DAY ? end.minusDays(29) : start;

        List<DmaBalanceStat> daily = dedupe(balanceStatMapper.selectList(new LambdaQueryWrapper<DmaBalanceStat>()
                .eq(DmaBalanceStat::getPeriodType, StatPeriod.DAY.getValue())
                .ge(DmaBalanceStat::getStartTime, trendStart.atStartOfDay())
                .lt(DmaBalanceStat::getStartTime, end.plusDays(1).atStartOfDay())
                .orderByAsc(DmaBalanceStat::getStartTime)));

        // 同一天多个分区 → 先按天汇总再输出
        Map<LocalDate, List<DmaBalanceStat>> byDay = daily.stream()
                .collect(Collectors.groupingBy(d -> d.getStartTime().toLocalDate(), LinkedHashMap::new,
                        Collectors.toList()));

        ReportContent.Trend trend = ReportContent.Trend.builder().build();
        for (Map.Entry<LocalDate, List<DmaBalanceStat>> e : byDay.entrySet()) {
            BigDecimal inflow = sum(e.getValue(), DmaBalanceStat::getTotalInflow);
            BigDecimal usage = sum(e.getValue(), DmaBalanceStat::getTotalTerminal);
            trend.getLabels().add(e.getKey().format(DateTimeFormatter.ofPattern("MM-dd")));
            trend.getInflow().add(inflow);
            trend.getWaterUsage().add(usage);
            trend.getLeakRate().add(rate(inflow.subtract(usage), inflow));
        }
        return trend;
    }

    private ReportContent.Comparison buildComparison(StatPeriod period, LocalDate targetDate,
                                                     ReportContent.Overview current) {
        LocalDate prevTarget = switch (period) {
            case DAY -> targetDate.minusDays(1);
            case WEEK -> targetDate.minusWeeks(1);
            case MONTH -> targetDate.minusMonths(1);
            case YEAR -> targetDate.minusYears(1);
        };
        LocalDate prevStart = period.resolveStartTime(prevTarget).toLocalDate();
        LocalDate prevEnd = period.resolveEndTime(prevTarget).toLocalDate().minusDays(1);

        Snapshot prev = load(period, prevStart, prevEnd);
        ReportContent.Overview previous = buildOverview(prev);

        return ReportContent.Comparison.builder()
                .previousRange(prevStart.format(DATE_FMT) + " ~ " + prevEnd.format(DATE_FMT))
                .leakRateDelta(subtract(current.getLeakRate(), previous.getLeakRate()))
                .inflowDeltaRate(changeRate(current.getTotalInflow(), previous.getTotalInflow()))
                .waterUsageDeltaRate(changeRate(current.getWaterUsage(), previous.getWaterUsage()))
                .build();
    }

    private List<String> buildHighlights(ReportContent content) {
        List<String> lines = new ArrayList<>();
        ReportContent.Overview o = content.getOverview();
        if (o == null) {
            return lines;
        }
        lines.add(String.format("本期供水 %s 立方米、用水 %s 立方米，泄漏率 %s%%（超限分区 %d/%d 个）",
                fmt(o.getTotalInflow()), fmt(o.getWaterUsage()), pct(o.getLeakRate()),
                nz(o.getOverLimitCount()), nz(o.getZoneCount())));

        content.getZones().stream()
                .max(Comparator.comparing(z -> z.getLeakRate() == null ? BigDecimal.ZERO : z.getLeakRate()))
                .ifPresent(worst -> lines.add(String.format("泄漏率最高的分区是 %s（%s%%），建议优先排查",
                        worst.getZoneName(), pct(worst.getLeakRate()))));

        if (nz(o.getNightRiskCount()) > 0) {
            lines.add(String.format("夜间最小流量超过阈值、疑似漏损的分区有 %d 个", o.getNightRiskCount()));
        }
        lines.add(String.format("设备在线率 %s%%，本期报修设备 %d 台、故障率 %s%%",
                pct(o.getDeviceOnlineRate()), nz(o.getFaultDeviceCount()), pct(o.getFaultRate())));
        if (nz(o.getOrderTotal()) > 0) {
            lines.add(String.format("抢修工单 %d 单，完成 %d 单（完成率 %s%%），平均处理时长 %s 小时",
                    nz(o.getOrderTotal()), nz(o.getOrderCompleted()), pct(o.getOrderCompletionRate()),
                    o.getAvgRepairHours() == null ? "—" : o.getAvgRepairHours().toPlainString()));
        }
        ReportContent.Comparison c = content.getComparison();
        if (c != null && c.getLeakRateDelta() != null) {
            String dir = c.getLeakRateDelta().signum() > 0 ? "上升" : "下降";
            lines.add(String.format("与上一周期（%s）相比，泄漏率%s %s 个百分点",
                    c.getPreviousRange(), dir, pct(c.getLeakRateDelta().abs())));
        }
        return lines;
    }

    // ------------------------------------------------------------------ Markdown

    public String toMarkdown(ReportContent c) {
        StringBuilder sb = new StringBuilder();
        ReportContent.Overview o = c.getOverview();
        sb.append("# ").append(c.getPeriodStart().format(DATE_FMT));
        if (!c.getPeriodStart().equals(c.getPeriodEnd())) {
            sb.append(" ~ ").append(c.getPeriodEnd().format(DATE_FMT));
        }
        sb.append(" ").append(c.getPeriodLabel()).append("\n\n");
        sb.append("> 统计区间：").append(c.getPeriodStart().format(DATE_FMT))
                .append(" ~ ").append(c.getPeriodEnd().format(DATE_FMT))
                .append("　｜　生成时间：").append(c.getGeneratedAt().format(DATETIME_FMT)).append("\n\n");

        sb.append("## 一、核心指标\n\n");
        sb.append("| 指标 | 数值 |\n|---|---|\n");
        sb.append("| 供水量 | ").append(fmt(o.getTotalInflow())).append(" 立方米 |\n");
        sb.append("| 用水量 | ").append(fmt(o.getWaterUsage())).append(" 立方米 |\n");
        sb.append("| 泄漏量 | ").append(fmt(o.getLeakAmount())).append(" 立方米 |\n");
        sb.append("| 泄漏率 | ").append(pct(o.getLeakRate())).append("% |\n");
        sb.append("| 超限分区 | ").append(nz(o.getOverLimitCount())).append(" / ")
                .append(nz(o.getZoneCount())).append(" 个 |\n");
        sb.append("| 设备在线率 | ").append(pct(o.getDeviceOnlineRate())).append("%（")
                .append(nz(o.getDeviceOnline())).append("/").append(nz(o.getDeviceTotal())).append("） |\n");
        sb.append("| 设备故障率 | ").append(pct(o.getFaultRate())).append("%（报修 ")
                .append(nz(o.getFaultDeviceCount())).append(" 台） |\n");
        sb.append("| 抢修工单 | ").append(nz(o.getOrderTotal())).append(" 单，完成 ")
                .append(nz(o.getOrderCompleted())).append(" 单（")
                .append(pct(o.getOrderCompletionRate())).append("%） |\n");
        sb.append("| 平均处理时长 | ").append(o.getAvgRepairHours() == null ? "—"
                : o.getAvgRepairHours().toPlainString() + " 小时").append(" |\n");
        sb.append("| 夜间疑似漏损分区 | ").append(nz(o.getNightRiskCount())).append(" 个 |\n\n");

        sb.append("## 二、分区明细\n\n");
        sb.append("| 分区 | 供水量 | 用水量 | 泄漏率 | 超限 | 夜间最小流量 | 疑似漏损 | 故障设备 |\n");
        sb.append("|---|---|---|---|---|---|---|---|\n");
        for (ReportContent.ZoneMetric z : c.getZones()) {
            sb.append("| ").append(z.getZoneName())
                    .append(" | ").append(fmt(z.getTotalInflow()))
                    .append(" | ").append(fmt(z.getWaterUsage()))
                    .append(" | ").append(pct(z.getLeakRate())).append("%")
                    .append(" | ").append(Boolean.TRUE.equals(z.getOverLimit()) ? "是" : "否")
                    .append(" | ").append(z.getNightMinFlow() == null ? "—" : z.getNightMinFlow().toPlainString())
                    .append(" | ").append(Boolean.TRUE.equals(z.getNightRisk()) ? "是" : "否")
                    .append(" | ").append(nz(z.getFaultDeviceCount()))
                    .append(" |\n");
        }
        sb.append("\n");

        if (c.getComparison() != null) {
            sb.append("## 三、环比\n\n");
            sb.append("- 对比区间：").append(c.getComparison().getPreviousRange()).append("\n");
            sb.append("- 泄漏率变化：").append(signed(c.getComparison().getLeakRateDelta()))
                    .append(" 个百分点\n");
            sb.append("- 供水量变化：").append(signed(c.getComparison().getInflowDeltaRate())).append("%\n");
            sb.append("- 用水量变化：").append(signed(c.getComparison().getWaterUsageDeltaRate())).append("%\n\n");
        }

        if (!c.getHighlights().isEmpty()) {
            sb.append("## 四、要点与建议\n\n");
            for (String line : c.getHighlights()) {
                sb.append("- ").append(line).append("\n");
            }
            sb.append("\n");
        }
        return sb.toString();
    }

    private String buildTitle(StatPeriod period, ReportContent c) {
        String range = c.getPeriodStart().format(DATE_FMT);
        if (!c.getPeriodStart().equals(c.getPeriodEnd())) {
            range += "~" + c.getPeriodEnd().format(DATE_FMT);
        }
        return range + " " + period.getLabel() + "报";
    }

    private String buildSummary(ReportContent c) {
        ReportContent.Overview o = c.getOverview();
        return String.format("供水 %s 立方米、用水 %s 立方米、泄漏率 %s%%、超限 %d 个分区、工单 %d 单",
                fmt(o.getTotalInflow()), fmt(o.getWaterUsage()), pct(o.getLeakRate()),
                nz(o.getOverLimitCount()), nz(o.getOrderTotal()));
    }

    // ------------------------------------------------------------------ 数值工具

    private BigDecimal sum(List<DmaBalanceStat> rows,
                           java.util.function.Function<DmaBalanceStat, BigDecimal> getter) {
        return rows.stream()
                .map(getter)
                .filter(java.util.Objects::nonNull)
                .reduce(BigDecimal.ZERO, BigDecimal::add)
                .setScale(2, RoundingMode.HALF_UP);
    }

    /** 占比，分母为 0 时返回 null */
    private BigDecimal rate(BigDecimal part, BigDecimal total) {
        if (total == null || total.signum() == 0 || part == null) {
            return null;
        }
        return part.divide(total, 6, RoundingMode.HALF_UP)
                .multiply(BigDecimal.valueOf(100))
                .setScale(2, RoundingMode.HALF_UP);
    }

    private BigDecimal percent(long part, long total) {
        if (total <= 0) {
            return null;
        }
        return BigDecimal.valueOf(part)
                .divide(BigDecimal.valueOf(total), 6, RoundingMode.HALF_UP)
                .multiply(BigDecimal.valueOf(100))
                .setScale(2, RoundingMode.HALF_UP);
    }

    private BigDecimal changeRate(BigDecimal current, BigDecimal previous) {
        if (current == null || previous == null || previous.signum() == 0) {
            return null;
        }
        return current.subtract(previous)
                .divide(previous, 6, RoundingMode.HALF_UP)
                .multiply(BigDecimal.valueOf(100))
                .setScale(2, RoundingMode.HALF_UP);
    }

    private BigDecimal subtract(BigDecimal a, BigDecimal b) {
        if (a == null || b == null) {
            return null;
        }
        return a.subtract(b).setScale(2, RoundingMode.HALF_UP);
    }

    private String fmt(BigDecimal v) {
        return v == null ? "—" : v.setScale(2, RoundingMode.HALF_UP).toPlainString();
    }

    private String pct(BigDecimal v) {
        return v == null ? "—" : v.setScale(2, RoundingMode.HALF_UP).toPlainString();
    }

    private String signed(BigDecimal v) {
        if (v == null) {
            return "—";
        }
        return (v.signum() > 0 ? "+" : "") + v.setScale(2, RoundingMode.HALF_UP).toPlainString();
    }

    private int nz(Integer v) {
        return v == null ? 0 : v;
    }
}
