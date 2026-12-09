package com.waternet.backend.gis.dto;

import lombok.Builder;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 声学相关定位结果（AI 侧算出，供 GIS 展示）。
 *
 * <p>与 {@link LeakPointDto} 的区别：那个是**单台**噪声仪超阈值后取自身坐标
 * （退化实现，误差半径是写死的），这个是**成对**噪声仪做互相关得到的真实位置 ——
 * 精度到米级，且带可信度判据（多帧一致性不达标时不会出现在这里）。</p>
 */
@Data
@Builder
public class AcousticLocationDto {

    /** DMA 分区 */
    private Integer zoneId;

    /** 漏点所在管段编号，如 P-2 */
    private String pipeNo;

    /** 漏点沿管段的里程（米，从管段起点 fromNode 算起） */
    private Double positionM;

    /** 该管段总长（米），用于在图上按比例落点 */
    private Double pipeLengthM;

    /** 插值得到的 WGS84 经度 */
    private Double lng;

    /** 插值得到的 WGS84 纬度 */
    private Double lat;

    /** 参与互相关的两台传感器设备号 */
    private String sensorA;
    private String sensorB;

    /** 到达时延（毫秒，正 = B 滞后于 A） */
    private Double delayMs;

    /** 0~1，来自多帧一致性与相关峰质量 */
    private Double confidence;

    /** 可读证据，如「连续 8 帧一致（±0.03 m）」 */
    private String evidence;

    /** AI 侧出结果的时间 */
    private LocalDateTime locatedAt;
}
