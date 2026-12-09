package com.waternet.backend.zeromq.service;

import com.waternet.backend.dma.service.DmaQueryService;
import com.waternet.backend.emergency.service.BurstAutoDetectService;
import com.waternet.backend.iot.dto.internal.NormalizedIotReading;
import com.waternet.backend.iot.enums.IotAbnormalType;
import com.waternet.backend.iot.enums.IotDataSource;
import com.waternet.backend.zeromq.config.ZeroMqProperties;
import com.waternet.backend.zeromq.dto.message.AiAlarmMessage;
import com.waternet.backend.zeromq.dto.message.FlowAggMessage;
import com.waternet.backend.zeromq.dto.response.DashboardSnapshotResponse;
import com.waternet.backend.zeromq.enums.FlowAbnormalType;
import com.waternet.backend.zeromq.util.ZmqJsonCodec;
import com.waternet.backend.zeromq.websocket.DashboardWebSocketHandler;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentLinkedDeque;

/**
 * 实时看板数据缓存与 WebSocket 推送服务。
 *
 * <p>将 IoT 原始读数、C++ 聚合读数与 Python/C++ 预警事件缓存在内存，供前端看板轮询或 WebSocket 订阅。
 * IoT 原始数据入库由 {@code iot} 模块负责；C++ {@code FLOW_AGG} 仍<strong>不写入时序表</strong>。</p>
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class RealtimeDashboardService {

    private static final int MAX_ALARM_EVENTS = 50;

    /**
     * 读数有效期（秒）：{@code collectTime} 距今超过它就算"过期"。
     *
     * <p>为什么需要它：{@code readingCache} 只有 put、**没有任何过期清理**。
     * 采集一停（IoT 模拟器挂了 / demo-stop 之后），缓存会永远冻结在最后一次读数上，
     * 于是"噪声异常点"永久挂在图上、大屏的压力流量也停在最后值 —— 看起来像系统还在正常工作。
     * 加了这个之后，过期读数会被标 {@code stale=true}，报警判定跳过它，前端可以标"离线"。</p>
     *
     * <p>≤ 0 表示不做过期判断（退回旧行为）。默认 300 秒 = 5 分钟，
     * 远大于 MQTT 5 秒 / Modbus 5 秒 / C++ 聚合 60 秒的上报周期，不会误杀正常数据。</p>
     */
    @Value("${waternet.realtime.reading-ttl-seconds:300}")
    private long readingTtlSeconds;

    private final DashboardWebSocketHandler webSocketHandler;
    private final ZmqJsonCodec jsonCodec;
    private final com.waternet.backend.iot.service.IotDeviceRegistryService deviceRegistry;
    private final DmaQueryService dmaQueryService;
    private final BurstAutoDetectService burstAutoDetectService;
    private final ZeroMqProperties zmqProperties;

    /** 设备最新聚合读数缓存，key = deviceId */
    private final ConcurrentHashMap<String, DashboardSnapshotResponse.DeviceReading> readingCache =
            new ConcurrentHashMap<>();

    /** 最近预警事件（FIFO，上限 50 条） */
    private final ConcurrentLinkedDeque<DashboardSnapshotResponse.AlarmEvent> alarmEvents =
            new ConcurrentLinkedDeque<>();

    /** 同设备同类型预警去重（key → 上次推送时间） */
    private final ConcurrentHashMap<String, LocalDateTime> recentAlarmDedup = new ConcurrentHashMap<>();

    /**
     * 更新 IoT 原始读数缓存并推送看板（MQTT / Modbus 入库成功后调用）。
     */
    public void publishIotReading(NormalizedIotReading reading) {
        DashboardSnapshotResponse.DeviceReading snapshot = DashboardSnapshotResponse.DeviceReading.builder()
                .deviceId(reading.getDeviceId())
                .deviceName(deviceRegistry.resolveDeviceName(reading.getDeviceId()))
                .zoneId(reading.getZoneId())
                .deviceType(reading.getDeviceType())
                .avgFlow(reading.getFlowValue())
                .avgPress(reading.getPressValue())
                .noiseFreq(reading.getNoiseFreq())
                .noiseDb(reading.getNoiseDb())
                .dataSource(reading.getDataSource() != null ? reading.getDataSource().getValue() : null)
                .isAbnormal(reading.isAbnormal())
                .abnormalType(reading.getAbnormalType())
                .collectTime(reading.getCollectTime())
                .receivedAt(LocalDateTime.now())
                .build();

        readingCache.put(reading.getDeviceId(), snapshot);

        if (reading.isAbnormal() && !IotAbnormalType.NONE.getCode().equals(reading.getAbnormalType())) {
            String dedupKey = "IOT:" + reading.getDeviceId() + ":" + reading.getAbnormalType();
            if (shouldEmitAlarm(dedupKey)) {
                String deviceName = deviceRegistry.resolveDeviceName(reading.getDeviceId());
                String location = resolveLeakLocation(reading.getZoneId(), null);
                String reason = resolveIotAbnormalLabel(reading.getAbnormalType());
                alarmEvents.addFirst(DashboardSnapshotResponse.AlarmEvent.builder()
                        .eventType("IOT_ABNORMAL")
                        .msgId(reading.getDeviceId() + "-" + reading.getCollectTime())
                        .deviceId(reading.getDeviceId())
                        .deviceName(deviceName)
                        .zoneId(reading.getZoneId())
                        .leakLocation(location)
                        .alarmReason(reason)
                        .title("IoT 传感异常")
                        .description(reason + "（flow=" + reading.getFlowValue()
                                + "，press=" + reading.getPressValue()
                                + "，noiseDb=" + reading.getNoiseDb() + "）")
                        .eventTime(reading.getCollectTime())
                        .receivedAt(LocalDateTime.now())
                        .orderCreated(false)
                        .build());
                trimAlarmEvents();
            }
        }

        broadcastSnapshot();
        log.debug("IoT 读数已推送看板: deviceId={}", reading.getDeviceId());
    }

    /**
     * 更新 C++ 聚合读数缓存并推送看板。
     *
     * <p>若该设备已有 MQTT/Modbus 实测缓存，则<strong>不覆盖</strong>流量/压力数值
     * （避免 EPANET 仿真均值盖掉 IoT 时序）；仅合并异常标记并触发预警。</p>
     */
    public void publishFlowAgg(FlowAggMessage message) {
        boolean actionable = Boolean.TRUE.equals(message.getIsAbnormal())
                && isDiscriminativeCppSignal(message);
        DashboardSnapshotResponse.DeviceReading existing = readingCache.get(message.getDeviceId());
        if (existing != null && isIotTelemetry(existing.getDataSource())) {
            if (actionable) {
                existing.setIsAbnormal(true);
                existing.setAbnormalType(message.getAbnormalType());
                emitCppAbnormalAlarm(message);
                burstAutoDetectService.onFlowAbnormal(message);
            }
            broadcastSnapshot();
            log.debug("FLOW_AGG 不覆盖 IoT 实测: deviceId={}", message.getDeviceId());
            return;
        }

        DashboardSnapshotResponse.DeviceReading reading = DashboardSnapshotResponse.DeviceReading.builder()
                .deviceId(message.getDeviceId())
                .deviceName(deviceRegistry.resolveDeviceName(message.getDeviceId()))
                .zoneId(message.getZoneId())
                .deviceType(message.getDeviceType())
                .avgFlow(message.getAvgFlow())
                .avgPress(message.getAvgPress())
                .dataSource((short) 3)
                .isAbnormal(actionable)
                .abnormalType(actionable ? message.getAbnormalType() : IotAbnormalType.NONE.getCode())
                .collectTime(message.getCollectTime())
                .receivedAt(LocalDateTime.now())
                .build();

        readingCache.put(message.getDeviceId(), reading);

        if (actionable) {
            emitCppAbnormalAlarm(message);
            burstAutoDetectService.onFlowAbnormal(message);
        }

        broadcastSnapshot();
        log.info("C++ 聚合数据已缓存: deviceId={}, abnormal={}", message.getDeviceId(), actionable);
    }

    /**
     * 判断 C++ 上报的异常类型是否具备判别力。
     *
     * <p>随包分发的 {@code cpp-engine/build/waternet_engine.exe} 早于源码修复，旧版把
     * 压力计/噪声仪恒为 0 的流量混进全网流量均值，均值被拉到约真实值的三分之一，
     * 于是每台进水表每一轮都会超过 {@code FLOW_SPIKE_RATIO} 而报 FLOW_SPIKE。
     * 该信号不携带任何漏损信息，若放行会同时污染看板「最近预警」和
     * {@link com.waternet.backend.emergency.service.BurstAutoDetectService} 的自动爆管推演。
     * 重新编译 cpp-engine 后本方法可直接去掉。</p>
     *
     * <p>PRESS_LOW / PRESS_HIGH / FLOW_PRESS 含真实压力证据，不在此列。</p>
     */
    private boolean isDiscriminativeCppSignal(FlowAggMessage message) {
        return !FlowAbnormalType.FLOW_SPIKE.getCode().equalsIgnoreCase(message.getAbnormalType());
    }

    private void emitCppAbnormalAlarm(FlowAggMessage message) {
        String dedupKey = "CPP:" + message.getDeviceId() + ":" + message.getAbnormalType();
        if (!shouldEmitAlarm(dedupKey)) {
            return;
        }
        alarmEvents.addFirst(DashboardSnapshotResponse.AlarmEvent.builder()
                .eventType("CPP_ABNORMAL")
                .msgId(message.getMsgId())
                .deviceId(message.getDeviceId())
                .deviceName(deviceRegistry.resolveDeviceName(message.getDeviceId()))
                .zoneId(message.getZoneId())
                .leakLocation(resolveLeakLocation(message.getZoneId(), null))
                .alarmReason(resolveFlowAbnormalLabel(message.getAbnormalType()))
                .title("流量/压力异常信号")
                .description(resolveFlowAbnormalLabel(message.getAbnormalType())
                        + "（avgFlow=" + message.getAvgFlow()
                        + "，avgPress=" + message.getAvgPress() + "）")
                .eventTime(message.getCollectTime())
                .receivedAt(LocalDateTime.now())
                .orderCreated(false)
                .build());
        trimAlarmEvents();
    }

    private boolean isIotTelemetry(Short dataSource) {
        if (dataSource == null) {
            return false;
        }
        return dataSource == IotDataSource.MQTT.getValue()
                || dataSource == IotDataSource.MODBUS_TCP.getValue();
    }

    /**
     * 发布 Python AI 预警至看板，并标记是否已创建工单。
     */
    public void publishAiAlarm(AiAlarmMessage message, boolean orderCreated) {
        String deviceName = deviceRegistry.resolveDeviceName(message.getDeviceId());
        String location = resolveLeakLocation(message.getZoneId(), message.getLeakLocation());
        String reason = StringUtils.hasText(message.getAlarmDesc())
                ? message.getAlarmDesc()
                : "AI 研判漏损预警";
        alarmEvents.addFirst(DashboardSnapshotResponse.AlarmEvent.builder()
                .eventType("PYTHON_AI_ALARM")
                .msgId(message.getMsgId())
                .deviceId(message.getDeviceId())
                .deviceName(deviceName)
                .zoneId(message.getZoneId())
                .leakLevel(message.getLeakLevel())
                .leakLocation(location)
                .alarmReason(reason)
                .title("AI 漏损预警")
                .description(reason)
                .eventTime(message.getAlarmTime())
                .receivedAt(LocalDateTime.now())
                .orderCreated(orderCreated)
                .algorithmEventType(message.getEventType())
                .confidence(message.getConfidence())
                .evidenceType(message.getEvidenceType())
                .candidatePipes(message.getCandidatePipes())
                .suggestAction(message.getSuggestAction())
                .modelVersion(message.getModelVersion())
                .build());
        trimAlarmEvents();
        broadcastSnapshot();
        log.info("Python AI 预警已推送看板: deviceId={}, orderCreated={}", message.getDeviceId(), orderCreated);
    }

    /** 获取当前看板快照（HTTP 轮询接口使用） */
    public DashboardSnapshotResponse snapshot() {
        List<DashboardSnapshotResponse.DeviceReading> readings = new ArrayList<>(readingCache.values());
        markStale(readings);
        readings.sort(Comparator.comparing(DashboardSnapshotResponse.DeviceReading::getDeviceId));

        return DashboardSnapshotResponse.builder()
                .deviceReadings(readings)
                .recentAlarms(new ArrayList<>(alarmEvents))
                .build();
    }

    /**
     * 按当前时间给每条读数打上"是否过期"标记。
     *
     * <p>在快照出口处算而不是写缓存时算：过期是**随时间推移才成立**的，写缓存那一刻一定是新鲜的。
     * 同一个对象反复置位也幂等（值只取决于 collectTime 和当前时间），所以不必另存一份。</p>
     */
    private void markStale(List<DashboardSnapshotResponse.DeviceReading> readings) {
        LocalDateTime deadline = staleDeadline();
        for (DashboardSnapshotResponse.DeviceReading reading : readings) {
            reading.setStale(isStale(reading, deadline));
        }
    }

    /**
     * 最近有**新鲜读数**的设备数 —— 给"设备上报率"这类 KPI 用。
     *
     * <p>与 {@code readingCache.size()} 的区别：它排除过期读数。
     * 采集一停，这个数会跟着掉到 0，而 {@code pipe_device.device_status}（配置开关）不会 ——
     * 只看后者的话，数据全断了大屏仍报"100% 在线"。</p>
     */
    public int freshReadingCount() {
        LocalDateTime deadline = staleDeadline();
        int fresh = 0;
        for (DashboardSnapshotResponse.DeviceReading reading : readingCache.values()) {
            if (!isStale(reading, deadline)) {
                fresh++;
            }
        }
        return fresh;
    }

    /** 过期判定的时间界线；TTL ≤ 0（不判断过期）时返回 null */
    private LocalDateTime staleDeadline() {
        return readingTtlSeconds > 0 ? LocalDateTime.now().minusSeconds(readingTtlSeconds) : null;
    }

    private boolean isStale(DashboardSnapshotResponse.DeviceReading reading, LocalDateTime deadline) {
        return deadline != null && reading.getCollectTime() != null
                && reading.getCollectTime().isBefore(deadline);
    }

    public int readingCacheSize() {
        return readingCache.size();
    }

    public int alarmEventCount() {
        return alarmEvents.size();
    }

    private void trimAlarmEvents() {
        while (alarmEvents.size() > MAX_ALARM_EVENTS) {
            alarmEvents.removeLast();
        }
    }

    /**
     * 同一设备同一异常类型在配置窗口内只推送一次预警，避免轮询刷屏。
     */
    private boolean shouldEmitAlarm(String dedupKey) {
        int windowMinutes = zmqProperties.getAlarm().getDuplicateWindowMinutes();
        LocalDateTime now = LocalDateTime.now();
        LocalDateTime windowStart = now.minusMinutes(windowMinutes);

        LocalDateTime last = recentAlarmDedup.get(dedupKey);
        if (last != null && !last.isBefore(windowStart)) {
            return false;
        }
        recentAlarmDedup.put(dedupKey, now);
        return true;
    }

    private void broadcastSnapshot() {
        String json = jsonCodec.toJson(snapshot());
        if (StringUtils.hasText(json)) {
            webSocketHandler.broadcast(json);
        }
    }

    private String resolveLeakLocation(Integer zoneId, String leakLocation) {
        if (StringUtils.hasText(leakLocation)) {
            return leakLocation;
        }
        return resolveZoneName(zoneId);
    }

    private String resolveZoneName(Integer zoneId) {
        if (zoneId == null) {
            return "未知分区";
        }
        try {
            return dmaQueryService.loadZone(zoneId).getZoneName();
        } catch (Exception ex) {
            return "DMA-" + zoneId;
        }
    }

    private String resolveFlowAbnormalLabel(String abnormalType) {
        if (!StringUtils.hasText(abnormalType)) {
            return "流量/压力异常";
        }
        for (FlowAbnormalType type : FlowAbnormalType.values()) {
            if (type.getCode().equalsIgnoreCase(abnormalType)) {
                return type.getLabel();
            }
        }
        return abnormalType;
    }

    private String resolveIotAbnormalLabel(String abnormalType) {
        if (!StringUtils.hasText(abnormalType)) {
            return "传感数据异常";
        }
        return switch (abnormalType.toUpperCase()) {
            case "PRESS_LOW" -> "压力低于下限";
            case "PRESS_HIGH" -> "压力高于上限";
            case "FLOW_SPIKE" -> "流量异常波动";
            case "NOISE_HIGH" -> "噪声分贝超标";
            default -> abnormalType;
        };
    }
}
