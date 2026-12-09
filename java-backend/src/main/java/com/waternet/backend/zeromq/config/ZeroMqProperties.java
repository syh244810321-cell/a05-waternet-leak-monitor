package com.waternet.backend.zeromq.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

/**
 * ZeroMQ 本地通信配置，对应 {@code application-dev.yml} 中 {@code waternet.zmq} 节点。
 *
 * <p>Java 作为订阅端（SUB），通过 {@link #connectAddress} 连接 C++/Python 发布端（PUB）。</p>
 */
@Data
@Component
@ConfigurationProperties(prefix = "waternet.zmq")
public class ZeroMqProperties {

    /** 是否启用 ZeroMQ 订阅客户端 */
    private boolean enabled = true;

    /**
     * 订阅端连接地址（C++ FLOW_AGG），如 {@code tcp://127.0.0.1:5555}。
     * 兼容旧字段 {@code bind-address}（历史命名，实际为 connect 地址）。
     */
    private String connectAddress = "tcp://127.0.0.1:5555";

    /**
     * Python AI_ALARM 发布端连接地址（独立端口，避免与 C++ PUB 冲突）。
     * 如 {@code tcp://127.0.0.1:5556}。
     */
    private String pythonPubConnectAddress = "tcp://127.0.0.1:5556";

    /** @deprecated 兼容旧配置键，等同于 connectAddress */
    @Deprecated
    private String bindAddress;

    /** 套接字断连后重连间隔（毫秒） */
    private long reconnectIntervalMs = 5_000;

    /** 接收消息超时（毫秒），用于监听循环优雅退出检测 */
    private long recvTimeoutMs = 1_000;

    /** 监听线程异常退出后的重启等待（毫秒） */
    private long threadRestartDelayMs = 3_000;

    private Topic topic = new Topic();
    private Dedup dedup = new Dedup();
    private Alarm alarm = new Alarm();

    /** 获取 Python AI_ALARM 发布端连接地址 */
    public String resolvedPythonPubConnectAddress() {
        if (pythonPubConnectAddress != null && !pythonPubConnectAddress.isBlank()) {
            return pythonPubConnectAddress;
        }
        return "tcp://127.0.0.1:5556";
    }
    /** 获取 C++ FLOW_AGG 连接地址（优先 connectAddress，回退 bindAddress） */
    public String resolvedConnectAddress() {
        if (connectAddress != null && !connectAddress.isBlank()) {
            return connectAddress;
        }
        if (bindAddress != null && !bindAddress.isBlank()) {
            return bindAddress;
        }
        return "tcp://127.0.0.1:5555";
    }

    @Data
    public static class Topic {
        /** C++ 流量/压力聚合与异常信号主题 */
        private String cppFlowAgg = "FLOW_AGG";
        /** Python AI 漏损预警主题 */
        private String pythonAiAlarm = "AI_ALARM";
    }

    @Data
    public static class Dedup {
        /** msgId 去重缓存保留时长（分钟） */
        private int msgIdCacheMinutes = 30;
    }

    @Data
    public static class Alarm {
        /** 同一设备重复预警抑制窗口（分钟） */
        private int duplicateWindowMinutes = 5;
    }
}
