package com.waternet.backend.order.controller;

import com.waternet.backend.auth.annotation.RequirePermission;
import com.waternet.backend.common.ApiResponse;
import com.waternet.backend.common.PageResult;
import com.waternet.backend.order.dto.request.RepairOrderAssignRequest;
import com.waternet.backend.order.dto.request.RepairOrderPageQuery;
import com.waternet.backend.order.dto.request.RepairOrderStatusUpdateRequest;
import com.waternet.backend.order.dto.response.RepairOrderResponse;
import com.waternet.backend.order.dto.response.RepairOrderStatisticsResponse;
import com.waternet.backend.order.service.RepairOrderManageService;
import com.waternet.backend.order.service.RepairOrderQueryService;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.UUID;

/**
 * 抢修工单查询 REST 接口（联调与前端工单页基础能力）。
 *
 * <h2>接口清单</h2>
 * <pre>
 * GET /api/order/page              分页 + 条件筛选
 * GET /api/order/statistics        各状态数量统计
 * GET /api/order/device/{deviceId} 按设备查工单（验证重复预警抑制）
 * GET /api/order/{orderId}         工单详情
 * PUT /api/order/{orderId}/assign  指派处理人
 * PUT /api/order/{orderId}/status  更新工单状态
 * </pre>
 */
@RestController
@RequestMapping("/api/order")
@RequiredArgsConstructor
public class RepairOrderController {

    private final RepairOrderQueryService repairOrderQueryService;
    private final RepairOrderManageService repairOrderManageService;

    /** 分页查询工单，支持 deviceId / orderStatus / leakLevel 组合筛选 */
    @GetMapping("/page")
    @RequirePermission("api:order:page")
    public ApiResponse<PageResult<RepairOrderResponse>> page(@Valid RepairOrderPageQuery query) {
        return ApiResponse.ok(repairOrderQueryService.page(query));
    }

    /** 各状态工单数量统计 */
    @GetMapping("/statistics")
    @RequirePermission("api:order:statistics")
    public ApiResponse<RepairOrderStatisticsResponse> statistics() {
        return ApiResponse.ok(repairOrderQueryService.statistics());
    }

    /**
     * 按设备 ID 查询关联工单（最近 50 条，创建时间倒序）。
     * <p>静态路径须置于 {@code /{orderId}} 之前。</p>
     */
    @GetMapping("/device/{deviceId}")
    @RequirePermission("api:order:device-list")
    public ApiResponse<List<RepairOrderResponse>> listByDevice(@PathVariable String deviceId) {
        return ApiResponse.ok(repairOrderQueryService.listByDevice(deviceId));
    }

    /** 按工单 ID 查询详情 */
    @GetMapping("/{orderId}")
    @RequirePermission("api:order:view")
    public ApiResponse<RepairOrderResponse> get(@PathVariable UUID orderId) {
        return ApiResponse.ok(repairOrderQueryService.getById(orderId));
    }

    /** 指派抢修处理人（待处理工单将自动转为处理中） */
    @PutMapping("/{orderId}/assign")
    @RequirePermission("api:order:assign")
    public ApiResponse<RepairOrderResponse> assign(@PathVariable UUID orderId,
                                                   @Valid @RequestBody RepairOrderAssignRequest request) {
        return ApiResponse.ok(repairOrderManageService.assign(orderId, request));
    }

    /** 更新工单状态（待处理→处理中→已完成） */
    @PutMapping("/{orderId}/status")
    @RequirePermission("api:order:update-status")
    public ApiResponse<RepairOrderResponse> updateStatus(@PathVariable UUID orderId,
                                                         @Valid @RequestBody RepairOrderStatusUpdateRequest request) {
        return ApiResponse.ok(repairOrderManageService.updateStatus(orderId, request));
    }
}
