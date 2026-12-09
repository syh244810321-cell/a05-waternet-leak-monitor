package com.waternet.backend.dma.task;

import com.waternet.backend.dma.dto.response.NightFlowDayResult;
import com.waternet.backend.dma.enums.StatPeriod;
import com.waternet.backend.dma.service.BalanceStatService;
import com.waternet.backend.dma.service.NightFlowStatService;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.scheduling.annotation.Async;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.util.List;

/**
 * DMA 统计定时任务。
 *
 * <h2>触发时机</h2>
 * <ul>
 *   <li>夜间流量批量统计：每日 04:05 触发，夜间用水低谷（02:00~04:00）数据已全部入库</li>
 *   <li>日产销差批量统计：每日 00:10 触发，统计昨日全天产销差</li>
 *   <li>周产销差批量统计：每周一 05:00 触发，统计上周整周产销差</li>
 *   <li>月产销差批量统计：每月 1 日 00:30 触发，统计上月整月产销差</li>
 *   <li>年产销差批量统计：每年 1 月 1 日 05:00 触发，统计上一年产销差</li>
 * </ul>
 *
 * <p>报表定时任务（{@code ReportScheduleTask}）排在 05:10~05:40，
 * 确保读到的统计表已经写完。</p>
 *
 * <h2>异步执行说明</h2>
 * <p>所有定时方法均标注 {@code @Async("dmaStatExecutor")}，由独立线程池执行，
 * 避免阻塞 Spring 调度线程；线程池配置参见
 * {@link com.waternet.backend.config.DmaAsyncConfig}。</p>
 *
 * <h2>容错设计</h2>
 * <p>任务内部捕获所有异常并记录日志，保证单次任务失败不影响后续任务执行；
 * 各分区统计异常由 Service 层捕获，失败分区会跳过并记录，不抛出到此处。</p>
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class DmaStatScheduleTask {

    private final NightFlowStatService nightFlowStatService;
    private final BalanceStatService   balanceStatService;

    /**
     * 每日 04:05 自动统计昨日（即刚过去的夜间时段所属日期）所有分区夜间最小流量。
     * <p>cron 表达式：秒 分 时 日 月 周</p>
     */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 5 4 * * ?")
    public void dailyNightFlowStat() {
        LocalDate statDate = LocalDate.now();
        log.info("[定时任务] 开始全分区夜间最小流量批量统计，日期：{}", statDate);
        try {
            List<NightFlowDayResult> results = nightFlowStatService.batchStatAllZones(statDate);
            long riskCount = results.stream()
                    .filter(r -> Boolean.TRUE.equals(r.getIsRisk()))
                    .count();
            log.info("[定时任务] 夜间流量统计完成，共 {} 个分区，疑似漏损 {} 个", results.size(), riskCount);
        } catch (Exception ex) {
            log.error("[定时任务] 夜间流量批量统计异常：{}", ex.getMessage(), ex);
        }
    }

    /**
     * 每日 00:10 统计昨日全天（日周期）所有分区产销差。
     */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 10 0 * * ?")
    public void dailyBalanceStat() {
        // 统计昨日
        LocalDate targetDate = LocalDate.now().minusDays(1);
        log.info("[定时任务] 开始全分区日产销差批量统计，目标日期：{}", targetDate);
        try {
            balanceStatService.statAll(StatPeriod.DAY, targetDate);
            log.info("[定时任务] 日产销差统计完成，目标日期：{}", targetDate);
        } catch (Exception ex) {
            log.error("[定时任务] 日产销差批量统计异常：{}", ex.getMessage(), ex);
        }
    }

    /**
     * 每月 1 日 00:30 统计上月整月（月周期）所有分区产销差。
     */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 30 0 1 * ?")
    public void monthlyBalanceStat() {
        // 统计上个月（取当月 1 日的前一天，即上月最后一天，resolveStartTime/resolveEndTime 会计算完整上月区间）
        LocalDate targetDate = LocalDate.now().minusDays(1);
        log.info("[定时任务] 开始全分区月产销差批量统计，目标日期：{}", targetDate);
        try {
            balanceStatService.statAll(StatPeriod.MONTH, targetDate);
            log.info("[定时任务] 月产销差统计完成，目标日期：{}", targetDate);
        } catch (Exception ex) {
            log.error("[定时任务] 月产销差批量统计异常：{}", ex.getMessage(), ex);
        }
    }

    /**
     * 每周一 05:00 统计上周（周周期）所有分区产销差。
     *
     * <p>补这个任务的原因：{@link StatPeriod#WEEK} 一直存在、表结构也支持，
     * 但原先只有日/月两个定时任务，周周期的数据只能靠手工调接口补，
     * 导致周报拿不到产销差。</p>
     */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 0 5 ? * MON")
    public void weeklyBalanceStat() {
        LocalDate targetDate = LocalDate.now().minusWeeks(1);
        log.info("[定时任务] 开始全分区周产销差批量统计，目标日期：{}", targetDate);
        try {
            balanceStatService.statAll(StatPeriod.WEEK, targetDate);
            log.info("[定时任务] 周产销差统计完成，目标日期：{}", targetDate);
        } catch (Exception ex) {
            log.error("[定时任务] 周产销差批量统计异常：{}", ex.getMessage(), ex);
        }
    }

    /**
     * 每年 1 月 1 日 05:00 统计上一年（年周期）所有分区产销差。
     */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 0 5 1 1 ?")
    public void yearlyBalanceStat() {
        LocalDate targetDate = LocalDate.now().minusDays(1);
        log.info("[定时任务] 开始全分区年产销差批量统计，目标日期：{}", targetDate);
        try {
            balanceStatService.statAll(StatPeriod.YEAR, targetDate);
            log.info("[定时任务] 年产销差统计完成，目标日期：{}", targetDate);
        } catch (Exception ex) {
            log.error("[定时任务] 年产销差批量统计异常：{}", ex.getMessage(), ex);
        }
    }
}
