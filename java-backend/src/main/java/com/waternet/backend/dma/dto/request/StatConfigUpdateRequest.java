package com.waternet.backend.dma.dto.request;

import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

import java.math.BigDecimal;

/**
 * 统计参数配置修改请求。
 * <p>对应接口：{@code PUT /api/dma/config}</p>
 * <p>所有字段均为必填，调用方须一次性提交完整配置。
 * 服务层会额外校验 statHourStart &lt; statHourEnd。</p>
 */
@Data
public class StatConfigUpdateRequest {

    /**
     * 夜间统计起始小时，取值 0~22。
     * 须严格小于 {@link #statHourEnd}，校验在 Service 层执行。
     */
    @NotNull(message = "统计起始小时不能为空")
    @Min(value = 0, message = "统计起始小时最小为0")
    @Max(value = 22, message = "统计起始小时最大为22")
    private Short statHourStart;

    /**
     * 夜间统计结束小时，取值 1~23。
     * 须严格大于 {@link #statHourStart}，校验在 Service 层执行。
     */
    @NotNull(message = "统计结束小时不能为空")
    @Min(value = 1, message = "统计结束小时最小为1")
    @Max(value = 23, message = "统计结束小时最大为23")
    private Short statHourEnd;

    /**
     * 夜间最小流量风险阈值（m³/h），取值 0.01~500.00。
     * 夜间最小流量超过此值则标记为疑似漏损区域。
     */
    @NotNull(message = "流量风险阈值不能为空")
    @DecimalMin(value = "0.01", message = "流量风险阈值最小为0.01")
    @DecimalMax(value = "500.00", message = "流量风险阈值最大为500.00")
    private BigDecimal flowRiskThreshold;

    /**
     * 产销差率超标阈值（%），取值 0.01~100.00。
     * 产销差率超过此值则标记为损耗超标，默认 10.00%。
     */
    @NotNull(message = "产销差率阈值不能为空")
    @DecimalMin(value = "0.01", message = "产销差率阈值最小为0.01")
    @DecimalMax(value = "100.00", message = "产销差率阈值最大为100.00")
    private BigDecimal balanceRateThreshold;
}
