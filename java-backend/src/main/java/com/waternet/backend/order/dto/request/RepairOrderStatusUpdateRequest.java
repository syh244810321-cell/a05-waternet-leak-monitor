package com.waternet.backend.order.dto.request;

import jakarta.validation.constraints.NotNull;
import lombok.Data;

/**
 * 抢修工单状态更新请求。
 */
@Data
public class RepairOrderStatusUpdateRequest {

    /** 目标状态：0=待处理 1=处理中 2=已完成 */
    @NotNull(message = "工单状态不能为空")
    private Short orderStatus;
}
