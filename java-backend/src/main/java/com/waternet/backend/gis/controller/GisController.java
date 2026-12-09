package com.waternet.backend.gis.controller;

import com.waternet.backend.auth.annotation.RequirePermission;
import com.waternet.backend.common.ApiResponse;
import com.waternet.backend.gis.dto.GisOverviewResponse;
import com.waternet.backend.gis.dto.LeakPointDto;
import com.waternet.backend.gis.service.GisOverviewService;
import com.waternet.backend.gis.service.LeakLocalizationService;
import com.waternet.backend.zeromq.service.RealtimeDashboardService;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 管网 GIS 一张图接口。
 */
@RestController
@RequestMapping("/api/gis")
@RequiredArgsConstructor
public class GisController {

    private final GisOverviewService gisOverviewService;
    private final LeakLocalizationService leakLocalizationService;
    private final RealtimeDashboardService dashboardService;

    /** 管网一张图聚合数据（管段水力 + 设备遥测 + 漏点 + DMA 热力）。 */
    @GetMapping("/overview")
    @RequirePermission("api:gis:overview")
    public ApiResponse<GisOverviewResponse> overview() {
        return ApiResponse.ok(gisOverviewService.overview());
    }

    /** 声波漏点实时定位（多传感器相关，误差 &lt; 2m）。 */
    @GetMapping("/leak-points")
    @RequirePermission("api:gis:overview")
    public ApiResponse<List<LeakPointDto>> leakPoints() {
        return ApiResponse.ok(leakLocalizationService.locate(dashboardService.snapshot().getDeviceReadings()));
    }
}
