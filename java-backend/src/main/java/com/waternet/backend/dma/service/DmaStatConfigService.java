package com.waternet.backend.dma.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.waternet.backend.common.BusinessException;
import com.waternet.backend.common.ErrorCode;
import com.waternet.backend.dma.dto.request.StatConfigUpdateRequest;
import com.waternet.backend.dma.dto.response.StatConfigResponse;
import com.waternet.backend.entity.DmaStatConfig;
import com.waternet.backend.mapper.DmaStatConfigMapper;
import jakarta.annotation.PostConstruct;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

/**
 * DMA 统计参数配置服务。
 *
 * <p>管理全局唯一的统计配置行，负责：
 * <ol>
 *   <li>应用启动时自动写入默认配置（若表为空）</li>
 *   <li>提供 {@link #getConfig()} 供其他 Service 读取当前配置</li>
 *   <li>提供 {@link #updateConfig(StatConfigUpdateRequest)} 供管理员修改配置</li>
 * </ol>
 * </p>
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class DmaStatConfigService {

    // 默认配置常量
    private static final short      DEFAULT_HOUR_START  = 2;
    private static final short      DEFAULT_HOUR_END    = 4;
    private static final BigDecimal DEFAULT_FLOW_RISK   = new BigDecimal("50.00");
    private static final BigDecimal DEFAULT_BALANCE_RATE = new BigDecimal("10.00");

    private final DmaStatConfigMapper configMapper;

    /**
     * 应用启动后自动检查配置表，若为空则写入默认值。
     * 使用 {@code @PostConstruct} 保证在 Bean 注入完成后执行。
     */
    @PostConstruct
    public void ensureDefaultConfig() {
        Long count = configMapper.selectCount(new LambdaQueryWrapper<>());
        if (count == 0) {
            DmaStatConfig config = buildDefault();
            configMapper.insert(config);
            log.info("DMA 统计配置表为空，已自动写入默认配置：夜间 {}:00~{}:00，流量阈值 {} m³/h，产销差率阈值 {}%",
                    DEFAULT_HOUR_START, DEFAULT_HOUR_END, DEFAULT_FLOW_RISK, DEFAULT_BALANCE_RATE);
        }
    }

    /**
     * 读取当前统计配置。
     * <p>正常情况下配置行由 {@link #ensureDefaultConfig()} 保证存在；
     * 若因外部操作导致配置行缺失，此处自动重建默认值。</p>
     *
     * @return 当前有效配置实体
     */
    public DmaStatConfig getConfig() {
        List<DmaStatConfig> list = configMapper.selectList(new LambdaQueryWrapper<>());
        if (list.isEmpty()) {
            // 防御性自愈：配置行意外丢失时自动重建
            log.warn("DMA 统计配置行缺失，自动重建默认配置");
            DmaStatConfig config = buildDefault();
            configMapper.insert(config);
            return config;
        }
        return list.get(0);
    }

    /**
     * 获取当前配置的响应 DTO（供 Controller 直接返回）。
     *
     * @return 配置响应 DTO
     */
    public StatConfigResponse getConfigResponse() {
        return toResponse(getConfig());
    }

    /**
     * 修改统计参数配置。
     *
     * @param request 完整的配置更新请求
     * @return 更新后的配置响应 DTO
     * @throws BusinessException 起始小时 ≥ 结束小时时抛出 {@link ErrorCode#STAT_CONFIG_HOUR_INVALID}
     */
    @Transactional
    public StatConfigResponse updateConfig(StatConfigUpdateRequest request) {
        if (request.getStatHourStart() >= request.getStatHourEnd()) {
            throw new BusinessException(ErrorCode.STAT_CONFIG_HOUR_INVALID);
        }

        DmaStatConfig config = getConfig();
        config.setStatHourStart(request.getStatHourStart());
        config.setStatHourEnd(request.getStatHourEnd());
        config.setFlowRiskThreshold(request.getFlowRiskThreshold());
        config.setBalanceRateThreshold(request.getBalanceRateThreshold());
        config.setUpdateTime(LocalDateTime.now());

        configMapper.updateById(config);
        log.info("DMA 统计配置已更新：夜间 {}:00~{}:00，流量阈值 {} m³/h，产销差率阈值 {}%",
                config.getStatHourStart(), config.getStatHourEnd(),
                config.getFlowRiskThreshold(), config.getBalanceRateThreshold());
        return toResponse(config);
    }

    // ── 私有辅助方法 ─────────────────────────────────────────

    private DmaStatConfig buildDefault() {
        DmaStatConfig config = new DmaStatConfig();
        config.setStatHourStart(DEFAULT_HOUR_START);
        config.setStatHourEnd(DEFAULT_HOUR_END);
        config.setFlowRiskThreshold(DEFAULT_FLOW_RISK);
        config.setBalanceRateThreshold(DEFAULT_BALANCE_RATE);
        config.setUpdateTime(LocalDateTime.now());
        return config;
    }

    private StatConfigResponse toResponse(DmaStatConfig config) {
        return StatConfigResponse.builder()
                .statHourStart(config.getStatHourStart())
                .statHourEnd(config.getStatHourEnd())
                .flowRiskThreshold(config.getFlowRiskThreshold())
                .balanceRateThreshold(config.getBalanceRateThreshold())
                .updateTime(config.getUpdateTime())
                .build();
    }
}
