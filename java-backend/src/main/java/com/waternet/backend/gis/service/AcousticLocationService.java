package com.waternet.backend.gis.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.waternet.backend.gis.dto.AcousticLocationDto;
import com.waternet.backend.gis.dto.GisPipeSegmentDto;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 读取 AI 侧写出的声学定位结果，供 GIS 展示。
 *
 * <h2>为什么读文件而不是走 ZMQ</h2>
 * <p>声学定位的节奏是**秒级**（每 5 秒一帧波形），而 {@code AI_ALARM} 那条链路是
 * 分钟级且带建单语义 —— 塞进去会重复开单。声学结果只用于**展示与位置精化**，
 * 所以走一份轻量留痕文件即可，与本项目已有的 {@code ground-truth.jsonl} /
 * {@code ai-alarms.jsonl} 是同一种模式。</p>
 *
 * <h2>缓存</h2>
 * <p>用 (mtime, size) 做变更检测：文件没动就直接返回上次结果，
 * 避免每个 GIS 请求都去解析整个文件（前端会反复刷新）。</p>
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class AcousticLocationService {

    private static final DateTimeFormatter TIME_PATTERN =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    private final ObjectMapper objectMapper;

    /** 声学定位留痕路径；相对路径按 JVM 工作目录解析（默认从 java-backend 启动） */
    @Value("${waternet.acoustic.locations-path:../local-runtime/acoustic-locations.jsonl}")
    private String locationsPath;

    private final Object cacheLock = new Object();
    private volatile List<AcousticLocationDto> cache = List.of();
    private volatile long cachedModified = -1L;
    private volatile long cachedSize = -1L;
    private volatile boolean missingLogged = false;

    /**
     * 取每个分区最新一条声学定位，并把里程插值成经纬度。
     *
     * <p>插值用的是**已经画出来的那条管段**的端点坐标（与 {@code stampGeometry}
     * 同样的理由）：标记必须严丝合缝落在底图线上，否则看图的人会以为位置偏了。</p>
     *
     * @param segments 当前已绘制管段（来自 {@code GisOverviewService}）
     */
    public List<AcousticLocationDto> locate(List<GisPipeSegmentDto> segments) {
        List<AcousticLocationDto> latest = readLatest();
        if (latest.isEmpty() || segments == null || segments.isEmpty()) {
            return List.of();
        }

        Map<String, GisPipeSegmentDto> byPipeNo = new HashMap<>();
        for (GisPipeSegmentDto segment : segments) {
            byPipeNo.put(segment.getPipeId(), segment);
        }

        List<AcousticLocationDto> result = new ArrayList<>();
        for (AcousticLocationDto item : latest) {
            GisPipeSegmentDto segment = byPipeNo.get(item.getPipeNo());
            if (segment == null
                    || segment.getFromLng() == null || segment.getToLng() == null
                    || item.getPositionM() == null) {
                // 拓扑里找不到对应管段就不上图，避免画出一个悬空的点
                continue;
            }
            Double lengthM = segment.getLengthM();
            double fraction = (lengthM != null && lengthM > 1e-6)
                    ? clamp(item.getPositionM() / lengthM, 0.0, 1.0)
                    : 0.5;

            item.setPipeLengthM(lengthM);
            item.setLng(segment.getFromLng() + fraction * (segment.getToLng() - segment.getFromLng()));
            item.setLat(segment.getFromLat() + fraction * (segment.getToLat() - segment.getFromLat()));
            result.add(item);
        }
        return result;
    }

    /** 按 (mtime, size) 缓存地读取留痕，返回每个分区的最新一条。 */
    private List<AcousticLocationDto> readLatest() {
        Path path = resolvePath();
        if (!Files.exists(path)) {
            if (!missingLogged) {
                log.info("尚未产生声学定位留痕（{}），GIS 不显示声学图层。"
                        + "注入泄漏并启动 AI 模块后会自动出现。", path);
                missingLogged = true;
            }
            return List.of();
        }
        missingLogged = false;

        try {
            long modified = Files.getLastModifiedTime(path).toMillis();
            long size = Files.size(path);
            synchronized (cacheLock) {
                if (modified == cachedModified && size == cachedSize) {
                    return cache;
                }
                cache = parse(path);
                cachedModified = modified;
                cachedSize = size;
                return cache;
            }
        } catch (IOException ex) {
            log.warn("读取声学定位留痕失败: {}", ex.getMessage());
            return cache;
        }
    }

    private List<AcousticLocationDto> parse(Path path) {
        Map<Integer, AcousticLocationDto> newest = new HashMap<>();
        int parsed = 0;
        try {
            for (String line : Files.readAllLines(path, StandardCharsets.UTF_8)) {
                line = line.trim();
                if (line.isEmpty()) {
                    continue;
                }
                try {
                    JsonNode node = objectMapper.readTree(line);
                    if (!node.path("trusted").asBoolean(false)) {
                        continue;   // 多帧一致性未通过的帧不上图
                    }
                    Integer zoneId = node.path("zoneId").asInt(0);
                    if (zoneId <= 0) {
                        continue;
                    }
                    AcousticLocationDto dto = AcousticLocationDto.builder()
                            .zoneId(zoneId)
                            .pipeNo(node.path("pipeNo").asText(""))
                            .positionM(node.path("positionM").asDouble(0.0))
                            .sensorA(node.path("sensorA").asText(""))
                            .sensorB(node.path("sensorB").asText(""))
                            .delayMs(node.path("delayMs").asDouble(0.0))
                            .confidence(node.path("confidence").asDouble(0.0))
                            .evidence(node.path("evidence").asText(""))
                            .locatedAt(parseTime(node.path("at").asText("")))
                            .build();
                    // 文件是追加写的，同分区后出现的覆盖先出现的
                    newest.put(zoneId, dto);
                    parsed++;
                } catch (IOException ignored) {
                    // 单行坏了不影响其余
                }
            }
        } catch (IOException ex) {
            log.warn("声学定位留痕解析失败: {}", ex.getMessage());
            return List.of();
        }
        if (parsed > 0) {
            log.debug("声学定位留痕解析完成: {} 条，覆盖 {} 个分区", parsed, newest.size());
        }
        return List.copyOf(newest.values());
    }

    private Path resolvePath() {
        Path path = Paths.get(locationsPath);
        if (!path.isAbsolute()) {
            path = Paths.get(System.getProperty("user.dir", ".")).resolve(path).normalize();
        }
        return path;
    }

    private static LocalDateTime parseTime(String raw) {
        try {
            return LocalDateTime.parse(raw, TIME_PATTERN);
        } catch (RuntimeException ex) {
            return null;
        }
    }

    private static double clamp(double value, double low, double high) {
        return Math.max(low, Math.min(high, value));
    }
}
