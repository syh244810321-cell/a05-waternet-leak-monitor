package com.waternet.backend.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.waternet.backend.dma.dto.internal.NightFlowAggRow;
import com.waternet.backend.entity.DeviceFlowPress;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Result;
import org.apache.ibatis.annotations.Results;
import org.apache.ibatis.annotations.Select;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

/**
 * 压力流量时序数据 Mapper。
 * <p>除基础 CRUD 外，提供两个 DMA 统计专用聚合查询方法，
 * 要求在数据库层完成 MIN/AVG/SUM 计算，避免将海量时序数据加载到 JVM 内存。</p>
 */
public interface DeviceFlowPressMapper extends BaseMapper<DeviceFlowPress> {

    /**
     * 查询指定分区在指定时间窗口内的流量聚合统计（夜间流量统计专用）。
     * <p>
     * 只统计在线设备（device_status = TRUE）且未逻辑删除的设备数据。<br>
     * SQL 聚合语义：
     * <ul>
     *   <li>{@code MIN} / {@code AVG} 自动跳过 NULL，即只计算非空有效值</li>
     *   <li>{@code COUNT(*)} 计算所有行（含 NULL），用于分母计算有效率</li>
     *   <li>{@code COUNT(flow_value)} 只计算非 NULL 行，是有效样本数</li>
     * </ul>
     * </p>
     *
     * @param zoneId    DMA 分区 ID
     * @param startTime 统计窗口起始时间（闭区间）
     * @param endTime   统计窗口结束时间（开区间）
     * @return 聚合行；当分区内无任何采样数据时返回全字段为 null / 0 的对象
     */
    @Results(id = "nightFlowAggRowMap", value = {
            @Result(column = "min_flow",    property = "minFlow"),
            @Result(column = "avg_flow",    property = "avgFlow"),
            @Result(column = "total_count", property = "totalCount"),
            @Result(column = "valid_count", property = "validCount")
    })
    @Select("""
            SELECT
                MIN(dfp.flow_value)   AS min_flow,
                AVG(dfp.flow_value)   AS avg_flow,
                COUNT(*)              AS total_count,
                COUNT(dfp.flow_value) AS valid_count
            FROM pipe_device pd
            INNER JOIN device_flow_press dfp ON pd.device_id = dfp.device_id
            WHERE pd.zone_id       = #{zoneId}
              AND pd.device_status = TRUE
              AND pd.is_delete     = FALSE
              AND dfp.collect_time >= #{startTime}
              AND dfp.collect_time  < #{endTime}
            """)
    NightFlowAggRow selectNightFlowAgg(
            @Param("zoneId")    Integer zoneId,
            @Param("startTime") LocalDateTime startTime,
            @Param("endTime")   LocalDateTime endTime);

    /**
     * 汇总指定分区、指定设备用途类型在统计区间内的累计流量（产销差计算专用）。
     * <p>
     * 只统计在线设备且未逻辑删除的设备数据。<br>
     * 当该分区不存在对应用途的设备或无流量数据时，{@code COALESCE} 保证返回 0 而非 null。
     * </p>
     *
     * @param zoneId    DMA 分区 ID
     * @param deviceUse 设备用途值：1=进水监测, 2=用水终端
     * @param startTime 统计区间起始时间（闭区间）
     * @param endTime   统计区间结束时间（开区间）
     * @return 累计流量（m³），保证非 null
     */
    @Select("""
            SELECT COALESCE(SUM(dfp.flow_value), 0)
            FROM pipe_device pd
            INNER JOIN device_flow_press dfp ON pd.device_id = dfp.device_id
            WHERE pd.zone_id       = #{zoneId}
              AND pd.device_use    = #{deviceUse}
              AND pd.device_status = TRUE
              AND pd.is_delete     = FALSE
              AND dfp.collect_time >= #{startTime}
              AND dfp.collect_time  < #{endTime}
            """)
    BigDecimal selectFlowSumByZoneAndUse(
            @Param("zoneId")    Integer zoneId,
            @Param("deviceUse") short deviceUse,
            @Param("startTime") LocalDateTime startTime,
            @Param("endTime")   LocalDateTime endTime);

    /**
     * 用 10 秒内同窗齐全的流量计样本计算最近 5 分钟产销差。
     * 先按表求均值，避免重报或采样快慢改变各表的权重。
     */
    @Select("""
            WITH meters AS (
                SELECT device_id, device_use FROM pipe_device
                WHERE zone_id = #{zoneId} AND device_status = TRUE AND is_delete = FALSE
                  AND device_use IN (1, 2)
            ), bins AS (
                SELECT date_bin(INTERVAL '10 seconds', f.collect_time, TIMESTAMP '2000-01-01') AS bucket,
                       m.device_id, m.device_use, AVG(f.flow_value) AS flow
                FROM device_flow_press f JOIN meters m USING (device_id)
                WHERE f.collect_time >= LOCALTIMESTAMP - INTERVAL '5 minutes'
                  AND f.collect_time <= LOCALTIMESTAMP AND f.flow_value >= 0
                GROUP BY 1, 2, 3
            ), complete AS (
                SELECT bucket, SUM(flow) FILTER (WHERE device_use = 1) AS inflow,
                       SUM(flow) FILTER (WHERE device_use = 2) AS terminal
                FROM bins
                GROUP BY bucket
                HAVING COUNT(*) = (SELECT COUNT(*) FROM meters)
                   AND COUNT(*) FILTER (WHERE device_use = 1) > 0
                   AND COUNT(*) FILTER (WHERE device_use = 2) > 0
            )
            SELECT ROUND((1 - SUM(terminal) / NULLIF(SUM(inflow), 0)) * 100, 4) AS rate,
                   SUM(inflow) AS inflow, SUM(terminal) AS terminal
            FROM complete
            HAVING COUNT(*) >= 3 AND MAX(bucket) >= LOCALTIMESTAMP - INTERVAL '45 seconds'
            """)
    @Results(id = "recentZoneBalanceView", value = {
            @Result(column = "rate", property = "rate"),
            @Result(column = "inflow", property = "inflow"),
            @Result(column = "terminal", property = "terminal")
    })
    RecentZoneBalanceView selectRecentZoneBalance(@Param("zoneId") int zoneId);

    /**
     * {@code selectRecentZoneBalance} 的返回投影：产销差率 + 近 5 分钟进/售水量（m³）。
     *
     * <p><b>必须是 concrete class，不能是 interface。</b> MyBatis 默认 ObjectFactory
     * 会调用无参构造器实例化结果对象，接口没有构造器会抛
     * {@code NoSuchMethodException: ...RecentZoneBalanceView.<init>()}，
     * 连带 /api/dma/balance/recent 与 /api/gis/overview 一起 500（地图整页加载失败）。
     * setter 供 MyBatis 反射注入列值。</p>
     */
    class RecentZoneBalanceView {
        private BigDecimal rate;
        private BigDecimal inflow;
        private BigDecimal terminal;

        public BigDecimal getRate() { return rate; }
        public void setRate(BigDecimal rate) { this.rate = rate; }
        public BigDecimal getInflow() { return inflow; }
        public void setInflow(BigDecimal inflow) { this.inflow = inflow; }
        public BigDecimal getTerminal() { return terminal; }
        public void setTerminal(BigDecimal terminal) { this.terminal = terminal; }
    }

    /**
     * 查询单设备近期流量/压力时序点（看板折线图专用）。
     */
    @Select("""
            SELECT device_id, collect_time, flow_value, press_value, data_source
            FROM (
                SELECT device_id, collect_time, flow_value, press_value, data_source
                FROM device_flow_press
                WHERE device_id = #{deviceId}
                  AND collect_time >= #{since}
                ORDER BY collect_time DESC
                LIMIT #{limit}
            ) recent
            ORDER BY collect_time ASC
            """)
    List<DeviceFlowPress> selectRecentTimeseries(
            @Param("deviceId") String deviceId,
            @Param("since") LocalDateTime since,
            @Param("limit") int limit);
}
