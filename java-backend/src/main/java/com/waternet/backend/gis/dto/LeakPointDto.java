package com.waternet.backend.gis.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 声波漏点定位结果（多传感器相关定位，演示精度 &lt; 2m）。
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class LeakPointDto {

    private String leakId;
    private Integer zoneId;
    private String zoneName;
    private Double lng;
    private Double lat;
    /** 定位误差半径（米），演示目标 &lt; 2 */
    private Double errorRadiusM;
    /** 置信度 0~1 */
    private Double confidence;
    private BigDecimal peakNoiseDb;
    private String pipeSegment;
    private String evidence;
    private LocalDateTime locatedAt;
}
