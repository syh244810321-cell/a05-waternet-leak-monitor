package com.waternet.backend.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.LocalDateTime;

/**
 * DMA分区夜间最小流量统计结果实体，对应 dma_night_flow_stat 表。
 * <p>每个分区每天仅有一条统计记录（唯一键：zone_id + stat_date），
 * 重复触发统计时执行 UPSERT 覆盖旧结果。</p>
 */
@Data
@TableName("dma_night_flow_stat")
public class DmaNightFlowStat {

    @TableId(value = "stat_id", type = IdType.AUTO)
    private Long statId;

    /** 所属 DMA 分区 ID */
    private Integer zoneId;

    /** 统计日期 */
    private LocalDate statDate;

    /** 时段最小瞬时流量（m³/h），无有效数据时为 null */
    private BigDecimal minNightFlow;

    /** 时段平均流量（m³/h），无有效数据时为 null */
    private BigDecimal avgNightFlow;

    /** 时段总采样条数（包含 NULL 行），用于分母计算有效率 */
    private Integer sampleCount;

    /** 有效流量数据条数（flow_value 非 NULL 的行数） */
    private Integer validCount;

    /** 数据有效率（%）= validCount / sampleCount × 100；无采样时为 null */
    private BigDecimal dataValidityRate;

    /** 统计结果是否有效（有效率 ≥ 30% 才认为结果可信） */
    private Boolean isValid;

    /** 是否疑似漏损区域（数据有效 且 最小流量 > 风险阈值） */
    private Boolean isRisk;

    /** 记录写入时间 */
    private LocalDateTime createTime;
}
