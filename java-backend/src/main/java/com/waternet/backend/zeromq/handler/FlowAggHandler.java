package com.waternet.backend.zeromq.handler;

import com.waternet.backend.entity.PipeDevice;
import com.waternet.backend.zeromq.config.ZeroMqProperties;
import com.waternet.backend.zeromq.dto.message.FlowAggMessage;
import com.waternet.backend.zeromq.enums.FlowAbnormalType;
import com.waternet.backend.zeromq.enums.ZmqMessageSource;
import com.waternet.backend.zeromq.protocol.ZmqMessageProtocol;
import com.waternet.backend.zeromq.service.MsgIdDedupService;
import com.waternet.backend.zeromq.service.RealtimeDashboardService;
import com.waternet.backend.zeromq.service.ZmqMessageValidationService;
import com.waternet.backend.zeromq.util.ZmqJsonCodec;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

/**
 * C++ {@code FLOW_AGG} 主题业务处理器。
 *
 * <p>解析聚合流量/压力 JSON 消息，更新看板缓存；异常信号触发预警展示。
 * <strong>禁止写入 device_flow_press</strong>，时序入库由 C++ 负责。</p>
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class FlowAggHandler implements ZmqMessageHandler {

    private final ZeroMqProperties properties;
    private final ZmqJsonCodec jsonCodec;
    private final MsgIdDedupService dedupService;
    private final ZmqMessageValidationService validationService;
    private final RealtimeDashboardService dashboardService;

    @Override
    public String topic() {
        return properties.getTopic().getCppFlowAgg();
    }

    @Override
    public void handle(String jsonBody) {
        FlowAggMessage message = jsonCodec.parse(jsonBody, FlowAggMessage.class, "FLOW_AGG");
        if (message == null) {
            return;
        }

        if (!validateEnvelope(message)) {
            return;
        }

        PipeDevice device = validationService.validateDeviceAndZone(message.getDeviceId(), message.getZoneId());
        if (device == null) {
            return;
        }

        if (message.getDeviceType() != null && !validationService.validateDeviceType(message.getDeviceType())) {
            return;
        }

        if (!validationService.validateFlowRange(message.getAvgFlow(), "avgFlow")
                || !validationService.validateFlowRange(message.getMaxFlow(), "maxFlow")
                || !validationService.validatePressRange(message.getAvgPress(), "avgPress")
                || !validationService.validatePressRange(message.getMinPress(), "minPress")
                || !validationService.validatePressRange(message.getMaxPress(), "maxPress")) {
            return;
        }

        if (!hasAtLeastOneReading(message)) {
            log.warn("FLOW_AGG 缺少有效流量/压力读数，判定为脏数据已丢弃: msgId={}", message.getMsgId());
            return;
        }

        if (StringUtils.hasText(message.getSignalType())
                && !ZmqMessageProtocol.SIGNAL_FLOW_PRESS_AGG.equalsIgnoreCase(message.getSignalType())) {
            log.warn("FLOW_AGG signalType 非预期值，已丢弃: {}", message.getSignalType());
            return;
        }

        if (StringUtils.hasText(message.getAbnormalType())
                && !FlowAbnormalType.isValid(message.getAbnormalType())) {
            log.warn("FLOW_AGG abnormalType 非法，已丢弃: {}", message.getAbnormalType());
            return;
        }

        if (message.getIsAbnormal() == null) {
            message.setIsAbnormal(false);
        }

        dashboardService.publishFlowAgg(message);
    }

    private boolean validateEnvelope(FlowAggMessage message) {
        if (!validationService.validateMsgId(message.getMsgId())) {
            return false;
        }
        if (!dedupService.tryAccept(message.getMsgId())) {
            return false;
        }
        if (!ZmqMessageProtocol.VERSION.equals(message.getVersion())) {
            log.warn("FLOW_AGG 协议版本不支持，已丢弃: version={}", message.getVersion());
            return false;
        }
        if (!ZmqMessageSource.CPP.getCode().equalsIgnoreCase(message.getSource())) {
            log.warn("FLOW_AGG 来源标识非法，已丢弃: source={}", message.getSource());
            return false;
        }
        if (message.getCollectTime() == null) {
            log.warn("FLOW_AGG 缺少 collectTime，判定为脏数据已丢弃: msgId={}", message.getMsgId());
            return false;
        }
        return true;
    }

    /** 聚合消息至少须包含一项流量或压力读数 */
    private boolean hasAtLeastOneReading(FlowAggMessage message) {
        return message.getAvgFlow() != null
                || message.getMaxFlow() != null
                || message.getAvgPress() != null
                || message.getMinPress() != null
                || message.getMaxPress() != null;
    }
}
