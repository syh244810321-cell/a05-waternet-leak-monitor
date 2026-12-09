package com.waternet.backend.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * DMA分区产销差统计结果实体，对应 dma_balance_stat 表。
 * <p>支持日、周、月三种统计周期，同一分区可存储多条不同时间段的历史记录。</p>
 * <p>产销差公式：balance_amount = total_inflow - total_terminal</p>
 * <p>产销差率公式：balance_rate = balance_amount / total_inflow × 100（当 total_inflow = 0 时置 null）</p>
 */
@Data
@TableName("dma_balance_stat")
public class DmaBalanceStat {

    @TableId(value = "stat_id", type = IdType.AUTO)
    private Long statId;

    /** 所属 DMA 分区 ID */
    private Integer zoneId;

    /** 统计周期类型：1=日, 2=周, 3=月 */
    private Short periodType;

    /** 统计区间起始时间（闭区间） */
    private LocalDateTime startTime;

    /** 统计区间结束时间（开区间） */
    private LocalDateTime endTime;

    /** 统计周期内总进水量（m³），来自 device_use=1 的进水监测设备 */
    private BigDecimal totalInflow;

    /** 统计周期内总售水量（m³），来自 device_use=2 的用水终端计量设备 */
    private BigDecimal totalTerminal;

    /** 产销差（m³）= 总进水量 - 总售水量 */
    private BigDecimal balanceAmount;

    /** 产销差率（%）= 产销差 / 总进水量 × 100；无进水数据时为 null */
    private BigDecimal balanceRate;

    /** 是否损耗超标（产销差率 > 配置阈值） */
    private Boolean isOverLimit;

    /** 记录写入时间 */
    private LocalDateTime createTime;
}
