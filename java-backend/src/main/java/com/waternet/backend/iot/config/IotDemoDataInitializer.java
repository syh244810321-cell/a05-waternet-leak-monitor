package com.waternet.backend.iot.config;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.waternet.backend.entity.DmaZone;
import com.waternet.backend.entity.PipeDevice;
import com.waternet.backend.mapper.DmaZoneMapper;
import com.waternet.backend.mapper.PipeDeviceMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.Map;

/**
 * IoT 联调演示数据种子：3 个 DMA 分区 + 24 台命名设备。
 *
 * <p>仅在 {@code waternet.iot.demo-seed.enabled=true} 且目标记录不存在时插入。
 * 已有设备会尝试补全 {@code device_name}（不覆盖非空值）。</p>
 */
@Slf4j
@Component
@Order(20)
@RequiredArgsConstructor
public class IotDemoDataInitializer implements CommandLineRunner {

    private final IotProperties properties;
    private final DmaZoneMapper zoneMapper;
    private final PipeDeviceMapper deviceMapper;

    @Override
    public void run(String... args) {
        if (!properties.isEnabled() || !properties.getDemoSeed().isEnabled()) {
            return;
        }

        Map<String, Integer> zoneIdByCode = seedZones();
        for (IotDemoSeedCatalog.DeviceSpec spec : IotDemoSeedCatalog.DEVICES) {
            String zoneCode = resolveZoneCode(spec.deviceId());
            Integer zoneId = zoneIdByCode.get(zoneCode);
            if (zoneId == null) {
                log.warn("演示设备缺少分区映射，跳过: deviceId={}", spec.deviceId());
                continue;
            }
            seedOrUpdateDevice(spec, zoneId);
        }
    }

    private Map<String, Integer> seedZones() {
        Map<String, Integer> zoneIdByCode = new HashMap<>();
        for (IotDemoSeedCatalog.ZoneSpec zoneSpec : IotDemoSeedCatalog.ZONES) {
            DmaZone existing = zoneMapper.selectOne(new LambdaQueryWrapper<DmaZone>()
                    .eq(DmaZone::getZoneCode, zoneSpec.code()));
            if (existing != null) {
                zoneIdByCode.put(zoneSpec.code(), existing.getZoneId());
                continue;
            }

            DmaZone zone = new DmaZone();
            zone.setZoneCode(zoneSpec.code());
            zone.setZoneName(zoneSpec.name());
            zone.setZoneRemark(zoneSpec.remark());
            zone.setIsDelete(false);
            zoneMapper.insert(zone);
            zoneIdByCode.put(zoneSpec.code(), zone.getZoneId());
            log.info("IoT 演示分区已创建: zoneId={}, code={}, name={}",
                    zone.getZoneId(), zoneSpec.code(), zoneSpec.name());
        }
        return zoneIdByCode;
    }

    private void seedOrUpdateDevice(IotDemoSeedCatalog.DeviceSpec spec, int zoneId) {
        PipeDevice existing = deviceMapper.selectById(spec.deviceId());
        if (existing != null) {
            boolean changed = false;
            if (existing.getDeviceName() == null || existing.getDeviceName().isBlank()) {
                existing.setDeviceName(spec.deviceName());
                changed = true;
            }
            if (!Boolean.TRUE.equals(existing.getDeviceStatus())) {
                existing.setDeviceStatus(true);
                changed = true;
            }
            if (spec.isMqttTelemetry()
                    && (existing.getMqttClientid() == null
                    || !spec.mqttClientId().equalsIgnoreCase(existing.getMqttClientid()))) {
                existing.setMqttClientid(spec.mqttClientId());
                changed = true;
            }
            if (changed) {
                deviceMapper.updateById(existing);
                log.info("演示设备元数据已同步: deviceId={}", spec.deviceId());
            }
            return;
        }

        long mqttConflict = deviceMapper.selectCount(new LambdaQueryWrapper<PipeDevice>()
                .eq(PipeDevice::getMqttClientid, spec.mqttClientId()));
        if (mqttConflict > 0) {
            log.warn("MQTT 标识已被占用，跳过演示设备: mqttClientId={}", spec.mqttClientId());
            return;
        }

        PipeDevice device = new PipeDevice();
        device.setDeviceId(spec.deviceId());
        device.setDeviceName(spec.deviceName());
        device.setDeviceType(spec.type().getValue());
        device.setZoneId(zoneId);
        device.setInstallTime(LocalDateTime.now());
        device.setDeviceStatus(true);
        device.setMqttClientid(spec.mqttClientId());
        device.setDeviceUse(spec.deviceUse().getValue());
        device.setIsDelete(false);
        deviceMapper.insert(device);
        log.info("IoT 演示设备已创建: id={}, name={}, mqtt={}", spec.deviceId(), spec.deviceName(), spec.mqttClientId());
    }

    /** 由设备 ID 前缀推断所属分区编码 */
    private String resolveZoneCode(String deviceId) {
        if (deviceId.startsWith("DC01")) {
            return "DMA-YZ-01";
        }
        if (deviceId.startsWith("XC02")) {
            return "DMA-HS-02";
        }
        if (deviceId.startsWith("NC03")) {
            return "DMA-FH-03";
        }
        return null;
    }
}
