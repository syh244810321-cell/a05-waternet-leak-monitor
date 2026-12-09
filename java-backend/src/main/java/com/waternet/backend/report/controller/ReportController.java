package com.waternet.backend.report.controller;

import com.waternet.backend.auth.annotation.RequirePermission;
import com.waternet.backend.common.ApiResponse;
import com.waternet.backend.common.BusinessException;
import com.waternet.backend.common.ErrorCode;
import com.waternet.backend.dma.enums.StatPeriod;
import com.waternet.backend.entity.ReportRecord;
import com.waternet.backend.report.dto.ReportContent;
import com.waternet.backend.report.service.ReportExportService;
import com.waternet.backend.report.service.ReportService;
import lombok.RequiredArgsConstructor;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.List;

/**
 * 报表中心接口：列表、详情、即时生成、导出。
 */
@RestController
@RequestMapping("/api/report")
@RequiredArgsConstructor
public class ReportController {

    private final ReportService reportService;
    private final ReportExportService exportService;

    /** 报表列表（可按周期筛选） */
    @GetMapping("/list")
    @RequirePermission("api:report:list")
    public ApiResponse<List<ReportRecord>> list(
            @RequestParam(required = false) Short periodType,
            @RequestParam(defaultValue = "50") int limit) {
        return ApiResponse.ok(reportService.list(periodType, limit));
    }

    /** 报表详情（结构化指标） */
    @GetMapping("/{reportId}")
    @RequirePermission("api:report:list")
    public ApiResponse<ReportContent> detail(@PathVariable Long reportId) {
        ReportContent content = reportService.detail(reportId);
        if (content == null) {
            throw new BusinessException(ErrorCode.REPORT_NOT_FOUND, "报表不存在: " + reportId);
        }
        return ApiResponse.ok(content);
    }

    /**
     * 即时生成一份报表并归档。
     * 定时任务会自动跑，这个接口供「立即生成」按钮和补跑历史报表使用。
     */
    @PostMapping("/generate")
    @RequirePermission("api:report:generate")
    public ApiResponse<ReportRecord> generate(
            @RequestParam StatPeriod period,
            @RequestParam(required = false)
            @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate date) {
        LocalDate target = date != null ? date : defaultTargetDate(period);
        return ApiResponse.ok(reportService.generate(period, target));
    }

    /** 预览（不落库），供前端调参看效果 */
    @GetMapping("/preview")
    @RequirePermission("api:report:list")
    public ApiResponse<ReportContent> preview(
            @RequestParam StatPeriod period,
            @RequestParam(required = false)
            @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate date) {
        return ApiResponse.ok(reportService.preview(period, date != null ? date : defaultTargetDate(period)));
    }

    /**
     * 导出报表。
     *
     * @param format {@code xlsx} 或 {@code pdf}
     */
    @GetMapping("/{reportId}/export")
    @RequirePermission("api:report:export")
    public ResponseEntity<byte[]> export(@PathVariable Long reportId,
                                         @RequestParam(defaultValue = "xlsx") String format) {
        ReportRecord record = reportService.findRecord(reportId);
        if (record == null) {
            throw new BusinessException(ErrorCode.REPORT_NOT_FOUND, "报表不存在: " + reportId);
        }
        ReportContent content = reportService.detail(reportId);

        String base = record.getTitle().replaceAll("[\\\\/:*?\"<>|\\s]", "_");
        byte[] body;
        String filename;
        MediaType type;
        if ("pdf".equalsIgnoreCase(format)) {
            body = exportService.toPdf(content);
            filename = base + ".pdf";
            type = MediaType.APPLICATION_PDF;
        } else if ("xlsx".equalsIgnoreCase(format)) {
            body = exportService.toExcel(content);
            filename = base + ".xlsx";
            type = MediaType.parseMediaType(
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
        } else {
            throw new BusinessException(ErrorCode.REPORT_EXPORT_FORMAT_INVALID, "不支持的导出格式: " + format);
        }

        String encoded = URLEncoder.encode(filename, StandardCharsets.UTF_8).replace("+", "%20");
        return ResponseEntity.ok()
                .header(HttpHeaders.CONTENT_TYPE, type.toString())
                .header(HttpHeaders.CONTENT_DISPOSITION,
                        "attachment; filename=\"" + encoded + "\"; filename*=UTF-8''" + encoded)
                .header(HttpHeaders.CONTENT_LENGTH, String.valueOf(body.length))
                .body(body);
    }

    /**
     * 手动生成/预览时的默认目标日期：取**包含今天的那一期**。
     *
     * <p>注意与定时任务的区别：{@code ReportScheduleTask} 是在周期结束后触发的，
     * 取的是"刚结束的那一期"（昨天 / 上周 / 上月 / 去年）；
     * 而这个接口是用户在页面上主动点的，按"当前期"更符合直觉 ——
     * 否则年中点"生成年报"会得到一份去年的空报表。</p>
     */
    static LocalDate defaultTargetDate(StatPeriod period) {
        return LocalDate.now();
    }
}
