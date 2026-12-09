package com.waternet.backend.dma.controller;

import com.waternet.backend.auth.annotation.RequirePermission;
import com.waternet.backend.common.ApiResponse;
import com.waternet.backend.dma.dto.request.BalanceSingleQuery;
import com.waternet.backend.dma.dto.request.NightFlowSingleQuery;
import com.waternet.backend.dma.dto.request.NightFlowTrendQuery;
import com.waternet.backend.dma.dto.request.StatConfigUpdateRequest;
import com.waternet.backend.dma.dto.response.BalanceAllResult;
import com.waternet.backend.dma.dto.response.RecentBalanceResult;
import com.waternet.backend.dma.dto.response.BalanceSingleResult;
import com.waternet.backend.dma.dto.response.BalanceTrendResult;
import com.waternet.backend.dma.dto.response.DmaZoneResponse;
import com.waternet.backend.dma.dto.response.NightFlowDayResult;
import com.waternet.backend.dma.dto.response.NightFlowTrendResult;
import com.waternet.backend.dma.dto.response.StatConfigResponse;
import com.waternet.backend.dma.enums.StatPeriod;
import com.waternet.backend.dma.service.BalanceStatService;
import com.waternet.backend.dma.service.DmaQueryService;
import com.waternet.backend.dma.service.DmaStatConfigService;
import com.waternet.backend.dma.service.NightFlowStatService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.LocalDate;
import java.util.List;

/**
 * DMA 分区漏损统计分析 REST 接口。
 *
 * <h2>接口清单</h2>
 * <pre>
 * GET  /api/dma/list                 查询所有 DMA 分区列表
 * GET  /api/dma/flow/single/day      单分区单日夜间最小流量统计
 * GET  /api/dma/flow/single/trend    单分区多日夜间流量趋势统计
 * GET  /api/dma/flow/all/day         全分区当日夜间流量批量统计
 * GET  /api/dma/balance/single       单分区指定周期产销差计算
 * GET  /api/dma/balance/all          全分区产销差批量统计（按产销差率倒序）
 * GET  /api/dma/balance/trend        分区产销差历史趋势查询
 * GET  /api/dma/config               获取统计配置参数
 * PUT  /api/dma/config               修改统计配置参数
 * </pre>
 */
@RestController
@RequestMapping("/api/dma")
@RequiredArgsConstructor
public class DmaController {

    private final DmaQueryService      dmaQueryService;
    private final NightFlowStatService nightFlowStatService;
    private final BalanceStatService   balanceStatService;
    private final DmaStatConfigService configService;

    // ── 基础数据查询 ──────────────────────────────────────────

    /**
     * 查询所有未删除的 DMA 分区列表。
     * 用于前端下拉选择框及批量统计遍历。
     */
    @GetMapping("/list")
    @RequirePermission("api:dma:zone-list")
    public ApiResponse<List<DmaZoneResponse>> listZones() {
        return ApiResponse.ok(dmaQueryService.listAllZones());
    }

    // ── 夜间最小流量统计 ──────────────────────────────────────

    /**
     * 单分区单日夜间最小流量统计。
     * <p>统计时段由配置决定（默认 02:00~04:00），结果持久化（UPSERT），支持重复调用覆盖。</p>
     *
     * @param zoneId   分区 ID
     * @param statDate 统计日期，格式 {@code yyyy-MM-dd}
     */
    @GetMapping("/flow/single/day")
    @RequirePermission("api:dma:flow-single-day")
    public ApiResponse<NightFlowDayResult> flowSingleDay(
            @Valid NightFlowSingleQuery query) {
        return ApiResponse.ok(nightFlowStatService.statSingleDay(query.getZoneId(), query.getStatDate()));
    }

    /**
     * 单分区多日夜间流量趋势统计（从历史统计表读取，不重算原始数据）。
     *
     * @param zoneId 分区 ID
     * @param days   回溯天数，默认 7，最大 365
     */
    @GetMapping("/flow/single/trend")
    @RequirePermission("api:dma:flow-single-trend")
    public ApiResponse<NightFlowTrendResult> flowSingleTrend(@Valid NightFlowTrendQuery query) {
        return ApiResponse.ok(nightFlowStatService.queryTrend(query.getZoneId(), query.getDays()));
    }

    /**
     * 全分区当日夜间流量批量统计。
     * <p>未指定日期时默认统计当日；批量结果同步返回，分区数量大时耗时较长，
     * 生产环境建议通过定时任务（{@link com.waternet.backend.dma.task.DmaStatScheduleTask}）异步触发。</p>
     *
     * @param statDate 统计日期，默认当日，格式 {@code yyyy-MM-dd}
     */
    @GetMapping("/flow/all/day")
    @RequirePermission("api:dma:flow-all-day")
    public ApiResponse<List<NightFlowDayResult>> flowAllDay(
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate statDate) {
        LocalDate date = (statDate != null) ? statDate : LocalDate.now();
        return ApiResponse.ok(nightFlowStatService.batchStatAllZones(date));
    }

    // ── 产销差计算 ────────────────────────────────────────────

    /**
     * 单分区指定周期产销差计算，结果存入数据库。
     *
     * @param query 请求参数（zoneId、period、targetDate）
     */
    @GetMapping("/balance/single")
    @RequirePermission("api:dma:balance-single")
    public ApiResponse<BalanceSingleResult> balanceSingle(@Valid BalanceSingleQuery query) {
        return ApiResponse.ok(
                balanceStatService.statSingle(query.getZoneId(), query.getPeriod(), query.getTargetDate()));
    }

    /**
     * 全分区产销差批量统计，结果按产销差率倒序排列。
     *
     * @param period     统计周期（DAY/WEEK/MONTH），必填
     * @param targetDate 目标日期，默认当日，格式 {@code yyyy-MM-dd}
     */
    @GetMapping("/balance/all")
    @RequirePermission("api:dma:balance-all")
    public ApiResponse<BalanceAllResult> balanceAll(
            @RequestParam StatPeriod period,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate targetDate) {
        LocalDate date = (targetDate != null) ? targetDate : LocalDate.now();
        return ApiResponse.ok(balanceStatService.statAll(period, date));
    }

    @GetMapping("/balance/recent")
    @RequirePermission("api:dma:balance-all")
    public ApiResponse<RecentBalanceResult> recentBalance() {
        return ApiResponse.ok(balanceStatService.recent());
    }

    /**
     * 分区产销差历史趋势查询（从历史统计表读取，不重算原始数据）。
     * <p>自动回溯约 12 个统计周期的历史记录，按起始时间升序返回。</p>
     *
     * @param zoneId     分区 ID
     * @param period     统计周期类型
     * @param targetDate 基准日期，默认当日
     */
    @GetMapping("/balance/trend")
    @RequirePermission("api:dma:balance-trend")
    public ApiResponse<BalanceTrendResult> balanceTrend(
            @RequestParam Integer zoneId,
            @RequestParam StatPeriod period,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate targetDate) {
        LocalDate date = (targetDate != null) ? targetDate : LocalDate.now();
        return ApiResponse.ok(balanceStatService.queryTrend(zoneId, period, date));
    }

    // ── 统计参数配置 ──────────────────────────────────────────

    /**
     * 获取当前统计参数配置（夜间时段、风险阈值等）。
     */
    @GetMapping("/config")
    @RequirePermission("api:dma:config-view")
    public ApiResponse<StatConfigResponse> getConfig() {
        return ApiResponse.ok(configService.getConfigResponse());
    }

    /**
     * 修改统计参数配置（需管理员权限）。
     */
    @PutMapping("/config")
    @RequirePermission("api:dma:config-update")
    public ApiResponse<StatConfigResponse> updateConfig(@Valid @RequestBody StatConfigUpdateRequest request) {
        return ApiResponse.ok(configService.updateConfig(request));
    }
}
