package com.waternet.backend.zeromq.dto.message;

import com.fasterxml.jackson.annotation.JsonFormat;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * C++ {@code FLOW_AGG} 主题消息体（改进版跨语言约定 v1.0）。
 *
 * <p>相比需求文档初版，补充压力维度、聚合窗口、异常类型与设备类型字段，
 * 与 {@code device_flow_press} 表字段及 {@code pipe_device} 资产模型对齐。
 * Java 侧仅消费此聚合结果，<strong>不写入时序表</strong>。</p>
 *
 * <pre>{@code
 * {
 *   "version": "1.0",
 *   "msgId": "550e8400-e29b-41d4-a716-446655440000",
 *   "source": "CPP",
 *   "deviceId": "设备UUID",
 *   "zoneId": 1,
 *   "deviceType": 1,
 *   "aggWindowSec": 300,
 *   "avgFlow": 100.20,
 *   "maxFlow": 125.50,
 *   "avgPress": 0.45,
 *   "minPress": 0.38,
 *   "maxPress": 0.52,
 *   "signalType": "FLOW_PRESS_AGG",
 *   "abnormalType": "NONE",
 *   "isAbnormal": false,
 *   "collectTime": "2026-06-13 10:20:00",
 *   "dataSource": 1
 * }
 * }</pre>
 */
@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class FlowAggMessage {

    /** 协议版本，当前固定 1.0 */
    private String version;

    /** 消息唯一 ID，用于去重 */
    private String msgId;

    /** 消息来源，C++ 固定为 CPP */
    private String source;

    /** 设备 ID，对应 pipe_device.device_id */
    private String deviceId;

    /** DMA 分区 ID，对应 dma_zone.zone_id */
    private Integer zoneId;

    /** 设备类型 1~4，对应 pipe_device.device_type */
    private Short deviceType;

    /** 聚合时间窗口（秒），如 300 表示近 5 分钟均值 */
    private Integer aggWindowSec;

    /** 窗口内平均流量（m³/h），值域 0~500 */
    private BigDecimal avgFlow;

    /** 窗口内最大流量（m³/h） */
    private BigDecimal maxFlow;

    /** 窗口内平均压力（MPa），值域 0~1.6 */
    private BigDecimal avgPress;

    /** 窗口内最低压力（MPa） */
    private BigDecimal minPress;

    /** 窗口内最高压力（MPa） */
    private BigDecimal maxPress;

    /** 信号类型，固定 FLOW_PRESS_AGG */
    private String signalType;

    /** 异常类型：NONE / PRESS_LOW / PRESS_HIGH / FLOW_SPIKE / FLOW_PRESS */
    private String abnormalType;

    /** 是否异常，true 时触发看板预警 */
    private Boolean isAbnormal;

    /** 聚合数据代表时刻，对齐 collect_time 语义 */
    @JsonFormat(pattern = "yyyy-MM-dd HH:mm:ss")
    private LocalDateTime collectTime;

    /** 数据来源编码，对齐 device_flow_press.data_source */
    private Short dataSource;
}
