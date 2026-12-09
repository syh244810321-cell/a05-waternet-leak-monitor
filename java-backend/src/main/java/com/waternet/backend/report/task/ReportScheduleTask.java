package com.waternet.backend.report.task;

import com.waternet.backend.dma.enums.StatPeriod;
import com.waternet.backend.entity.ReportRecord;
import com.waternet.backend.report.service.ReportService;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.scheduling.annotation.Async;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.LocalDate;

/**
 * 报表定时生成任务。
 *
 * <h2>触发时机（刻意排在统计任务之后）</h2>
 * <ul>
 *   <li>日报：每日 05:10，统计昨日</li>
 *   <li>周报：每周一 05:20，统计上周（周一~周日）</li>
 *   <li>月报：每月 1 日 05:30，统计上月整月</li>
 *   <li>年报：每年 1 月 1 日 05:40，统计上一年</li>
 * </ul>
 *
 * <p>为什么错开：{@link com.waternet.backend.dma.task.DmaStatScheduleTask} 的产销差统计在
 * 00:10 / 05:00 跑、夜间流量在 04:05 跑。报表读的就是这些统计表，
 * 必须等它们写完再生成，否则会生成一份基于旧数据的报表。</p>
 *
 * <p>各任务都自带异常捕获：单次失败只记日志，不影响后续周期。</p>
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class ReportScheduleTask {

    private final ReportService reportService;

    /** 日报：每日 05:10，统计昨日 */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 10 5 * * ?")
    public void dailyReport() {
        generate(StatPeriod.DAY, LocalDate.now().minusDays(1), "日报");
    }

    /** 周报：每周一 05:20，统计上周 */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 20 5 ? * MON")
    public void weeklyReport() {
        generate(StatPeriod.WEEK, LocalDate.now().minusWeeks(1), "周报");
    }

    /** 月报：每月 1 日 05:30，统计上月 */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 30 5 1 * ?")
    public void monthlyReport() {
        generate(StatPeriod.MONTH, LocalDate.now().minusDays(1), "月报");
    }

    /** 年报：每年 1 月 1 日 05:40，统计上一年 */
    @Async("dmaStatExecutor")
    @Scheduled(cron = "0 40 5 1 1 ?")
    public void yearlyReport() {
        generate(StatPeriod.YEAR, LocalDate.now().minusDays(1), "年报");
    }

    private void generate(StatPeriod period, LocalDate targetDate, String label) {
        log.info("[定时任务] 开始生成{}，目标日期：{}", label, targetDate);
        try {
            ReportRecord record = reportService.generate(period, targetDate);
            log.info("[定时任务] {}生成完成：{}（id={}）", label, record.getTitle(), record.getReportId());
        } catch (Exception ex) {
            log.error("[定时任务] {}生成异常：{}", label, ex.getMessage(), ex);
        }
    }
}
