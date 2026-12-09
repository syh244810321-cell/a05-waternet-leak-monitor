package com.waternet.backend.emergency.service;

import com.waternet.backend.emergency.dto.BurstPipeDto;
import com.waternet.backend.emergency.dto.BurstSimulateRequest;
import com.waternet.backend.emergency.dto.BurstSimulateResponse;
import com.waternet.backend.emergency.dto.EmergencyActiveStateDto;
import com.waternet.backend.emergency.model.NetworkGraph;
import com.waternet.backend.emergency.model.TopologyPipe;
import com.waternet.backend.iot.service.IotDeviceRegistryService;
import com.waternet.backend.zeromq.dto.message.FlowAggMessage;
import com.waternet.backend.zeromq.enums.FlowAbnormalType;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * 爆管应急自动检测：压力突变 / 流量异常时自动触发关阀推演与抢修方案。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class BurstAutoDetectService {

    private final BurstSimulateService burstSimulateService;
    private final NetworkTopologyLoader topologyLoader;
    private final EmergencyActiveStateService activeStateService;
    private final IotDeviceRegistryService deviceRegistry;

    /** 同设备自动推演冷却（分钟） */
    private static final int COOLDOWN_MINUTES = 10;
    private final Map<String, LocalDateTime> lastAutoTrigger = new ConcurrentHashMap<>();

    public void onFlowAbnormal(FlowAggMessage message) {
        if (!Boolean.TRUE.equals(message.getIsAbnormal()) || !isBurstLike(message.getAbnormalType())) {
            return;
        }
        String dedupKey = message.getDeviceId() + ":" + message.getAbnormalType();
        if (!shouldTrigger(dedupKey)) {
            return;
        }

        BurstPipeDto burstPipe = resolveBurstPipe(message);
        if (burstPipe == null) {
            log.warn("爆管自动推演失败：未找到设备关联管段 deviceId={}", message.getDeviceId());
            return;
        }

        BurstSimulateRequest request = new BurstSimulateRequest();
        request.setZoneId(message.getZoneId());
        request.setBurstPipes(List.of(burstPipe));
        request.setScenarioNote("自动检测：" + resolveAbnormalLabel(message.getAbnormalType())
                + "，设备 " + message.getDeviceId());

        try {
            BurstSimulateResponse simulation = burstSimulateService.simulate(request);
            EmergencyActiveStateDto state = EmergencyActiveStateDto.builder()
                    .active(true)
                    .triggerSource("AUTO_CPP")
                    .triggerDeviceId(message.getDeviceId())
                    .triggerDeviceName(deviceRegistry.resolveDeviceName(message.getDeviceId()))
                    .abnormalType(message.getAbnormalType())
                    .detectedAt(LocalDateTime.now())
                    .simulation(simulation)
                    .build();
            activeStateService.activate(state);
            lastAutoTrigger.put(dedupKey, LocalDateTime.now());
            log.info("爆管自动推演完成: deviceId={}, valves={}, outageDevices={}",
                    message.getDeviceId(),
                    simulation.getValveCloseCount(),
                    simulation.getUnservedDeviceCount());
        } catch (Exception ex) {
            log.error("爆管自动推演异常: deviceId={}, err={}", message.getDeviceId(), ex.getMessage());
        }
    }

    private boolean isBurstLike(String abnormalType) {
        if (!StringUtils.hasText(abnormalType)) {
            return false;
        }
        String code = abnormalType.toUpperCase(Locale.ROOT);
        return FlowAbnormalType.FLOW_SPIKE.getCode().equals(code)
                || FlowAbnormalType.FLOW_PRESS.getCode().equals(code)
                || FlowAbnormalType.PRESS_LOW.getCode().equals(code);
    }

    private BurstPipeDto resolveBurstPipe(FlowAggMessage message) {
        NetworkGraph graph = topologyLoader.load(message.getZoneId());
        String nodeId = message.getDeviceId();
        TopologyPipe matched = graph.getPipes().values().stream()
                .filter(p -> nodeId.equalsIgnoreCase(p.getFromNode()) || nodeId.equalsIgnoreCase(p.getToNode()))
                .filter(p -> !p.getFromNode().toUpperCase(Locale.ROOT).startsWith("SRC-"))
                .findFirst()
                .orElse(null);
        if (matched == null) {
            return null;
        }
        BurstPipeDto burstPipe = new BurstPipeDto();
        burstPipe.setFromNode(matched.getFromNode());
        burstPipe.setToNode(matched.getToNode());
        burstPipe.setDiameterMm(matched.getDiameterMm());
        burstPipe.setPriority(1);
        return burstPipe;
    }

    private boolean shouldTrigger(String dedupKey) {
        LocalDateTime last = lastAutoTrigger.get(dedupKey);
        if (last == null) {
            return true;
        }
        return last.isBefore(LocalDateTime.now().minusMinutes(COOLDOWN_MINUTES));
    }

    private String resolveAbnormalLabel(String abnormalType) {
        for (FlowAbnormalType type : FlowAbnormalType.values()) {
            if (type.getCode().equalsIgnoreCase(abnormalType)) {
                return type.getLabel();
            }
        }
        return abnormalType;
    }
}
