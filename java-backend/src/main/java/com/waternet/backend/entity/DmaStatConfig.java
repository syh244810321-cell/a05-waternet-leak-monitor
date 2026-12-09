package com.waternet.backend.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * DMA统计参数配置表实体，对应 dma_stat_config 表。
 * <p>全局单行配置，系统启动时若表为空则自动写入默认值。</p>
 * <ul>
 *   <li>stat_hour_start / stat_hour_end：夜间统计时段（默认 02:00~04:00）</li>
 *   <li>flow_risk_threshold：夜间流量漏损风险阈值（单位：m³/h）</li>
 *   <li>balance_rate_threshold：产销差率超标阈值（单位：%）</li>
 * </ul>
 */
@Data
@TableName("dma_stat_config")
public class DmaStatConfig {

    @TableId(value = "config_id", type = IdType.AUTO)
    private Integer configId;

    /** 夜间统计起始小时，默认 2（即 02:00:00） */
    private Short statHourStart;

    /** 夜间统计结束小时，默认 4（即 04:00:00） */
    private Short statHourEnd;

    /** 夜间最小流量风险阈值（m³/h），最小流量超出此值则标记疑似漏损 */
    private BigDecimal flowRiskThreshold;

    /** 产销差率超标阈值（%），产销差率超出此值则标记损耗超标 */
    private BigDecimal balanceRateThreshold;

    /** 配置最后修改时间 */
    private LocalDateTime updateTime;
}
