package com.waternet.backend.dma.dto.request;

import com.waternet.backend.dma.enums.StatPeriod;
import jakarta.validation.constraints.NotNull;
import lombok.Data;
import org.springframework.format.annotation.DateTimeFormat;

import java.time.LocalDate;

/**
 * 单分区指定周期产销差计算请求。
 * <p>对应接口：{@code GET /api/dma/balance/single}</p>
 * <p>统计区间由 {@link #period} 和 {@link #targetDate} 共同决定：
 * <ul>
 *   <li>DAY：targetDate 当天</li>
 *   <li>WEEK：targetDate 所在周（周一~周日，ISO 8601）</li>
 *   <li>MONTH：targetDate 所在自然月</li>
 * </ul>
 * </p>
 */
@Data
public class BalanceSingleQuery {

    /** 目标 DMA 分区 ID，必填 */
    @NotNull(message = "分区ID不能为空")
    private Integer zoneId;

    /**
     * 统计周期类型，必填，取值：{@code DAY} / {@code WEEK} / {@code MONTH}。
     * Spring MVC 自动将字符串转换为枚举（大小写敏感）。
     */
    @NotNull(message = "统计周期不能为空")
    private StatPeriod period;

    /**
     * 目标日期，必填，格式 {@code yyyy-MM-dd}。
     * 服务层将根据 period 计算完整的统计起止时间。
     */
    @NotNull(message = "目标日期不能为空")
    @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
    private LocalDate targetDate;
}
