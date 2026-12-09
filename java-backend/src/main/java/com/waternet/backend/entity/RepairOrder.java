package com.waternet.backend.entity;

import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableLogic;
import com.baomidou.mybatisplus.annotation.TableName;
import com.waternet.backend.common.mybatis.JsonbTypeHandler;
import com.waternet.backend.common.mybatis.UuidTypeHandler;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.UUID;

@Data
@TableName(value = "repair_order", autoResultMap = true)
public class RepairOrder {

    @TableId("order_id")
    @TableField(typeHandler = UuidTypeHandler.class)
    private UUID orderId;

    private String deviceId;

    private Short leakLevel;

    private String leakLocation;

    private Short orderStatus;

    private Integer assignUserId;

    private LocalDateTime createTime;

    private LocalDateTime finishTime;

    /** DMA 分区 ID。告警按分区抑制重复，GIS 按分区取未结工单图层 */
    private Integer zoneId;

    /** 算法事件类型：GRADUAL / BURST / UNKNOWN */
    private String eventType;

    /** AI 研判置信度 0~1 */
    private BigDecimal confidence;

    /** 证据类型：LEVEL_SHIFT / TREND / PRESSURE / COMBINED 等 */
    private String evidenceType;

    /** 算法版本 */
    private String modelVersion;

    /** AI 候选管段 Top-K 的 JSON 文本。jsonb 列必须走专用 TypeHandler */
    @TableField(value = "candidate_pipes", typeHandler = JsonbTypeHandler.class)
    private String candidatePipes;

    @TableLogic
    private Boolean isDelete;
}
