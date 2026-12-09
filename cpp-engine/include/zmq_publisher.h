/**
 * @file    zmq_publisher.h
 * @brief   ZeroMQ 数据推送模块 —— 接口声明
 *
 * 封装 ZeroMQ PUB Socket，负责将 C++ 计算结果按协议格式推送至 Java 后端：
 *
 *   ZMQ 帧结构（与 Java ZmqMessageProtocol 完全对齐）：
 *     帧1：Topic 字符串（"FLOW_AGG"）
 *     帧2：UTF-8 JSON 消息体
 *
 *   JSON 字段遵循 FlowAggMessage.java 规范：
 *     version / msgId / source / deviceId / zoneId / deviceType /
 *     aggWindowSec / avgFlow / maxFlow / avgPress / minPress / maxPress /
 *     signalType / abnormalType / isAbnormal / collectTime / dataSource
 *
 * @note  Publisher 在 main 线程中运行，无需额外线程同步。
 *        bind 地址与 Java ZeroMqProperties.connectAddress 对应：
 *        C++ 端 bind，Java 端 connect（PUB-SUB 模型）。
 *
 * @author  WaterNet C++ Engine
 * @version 1.0
 */
#pragma once

#include "hydraulic_solver.h"

#include <chrono>
#include <cstdint>
#include <string>
#include <unordered_map>
#include <vector>

namespace waternet::zmq_pub {

// ============================================================
// 协议常量（与 Java ZmqMessageProtocol 保持同步）
// ============================================================

inline constexpr std::string_view PROTOCOL_VERSION = "1.0";
inline constexpr std::string_view TOPIC_FLOW_AGG   = "FLOW_AGG";
inline constexpr std::string_view SOURCE_CPP        = "CPP";
inline constexpr std::string_view SIGNAL_TYPE       = "FLOW_PRESS_AGG";

/** 异常类型枚举字符串（对应 Java FlowAbnormalType） */
inline constexpr std::string_view ABNORMAL_NONE       = "NONE";
inline constexpr std::string_view ABNORMAL_PRESS_LOW  = "PRESS_LOW";
inline constexpr std::string_view ABNORMAL_PRESS_HIGH = "PRESS_HIGH";
inline constexpr std::string_view ABNORMAL_FLOW_SPIKE = "FLOW_SPIKE";
inline constexpr std::string_view ABNORMAL_FLOW_PRESS = "FLOW_PRESS";

// ============================================================
// 异常检测阈值（与 Java ZmqMessageValidationService 对齐）
// ============================================================

constexpr double PRESS_LOW_THRESHOLD  = 0.15;   ///< MPa，低于此值报 PRESS_LOW
constexpr double PRESS_HIGH_THRESHOLD = 0.80;   ///< MPa，高于此值报 PRESS_HIGH
constexpr double FLOW_SPIKE_RATIO     = 3.0;    ///< 流量超均值 3 倍报 FLOW_SPIKE

// ============================================================
// 数据结构
// ============================================================

/**
 * @brief  待推送的单条 FLOW_AGG 消息（与 FlowAggMessage.java 字段一一对应）
 */
struct FlowAggPayload {
    std::string  device_id;       ///< pipe_device.device_id（UUID）
    int          zone_id;         ///< dma_zone.zone_id
    short        device_type;     ///< pipe_device.device_type（1~4）
    int          agg_window_sec;  ///< 聚合时间窗口（秒）
    double       avg_flow;        ///< 平均流量（m³/h）
    double       max_flow;        ///< 最大流量（m³/h）
    double       avg_press;       ///< 平均压力（MPa）
    double       min_press;       ///< 最小压力（MPa）
    double       max_press;       ///< 最大压力（MPa）
    bool         is_abnormal;     ///< 是否异常
    std::string  abnormal_type;   ///< 异常类型字符串
    short        data_source;     ///< 数据来源编码（3=C++计算）
};

// ============================================================
// ZeroMQ Publisher RAII 类
// ============================================================

/**
 * @brief  ZeroMQ PUB Socket 封装（RAII）
 *
 * 构造时创建 ZMQ Context 和 PUB Socket；
 * 析构时自动调用 close() 释放资源。
 * 禁止拷贝，支持移动。
 */
class Publisher {
public:
    /**
     * @brief  创建 Publisher 并 bind 到指定地址
     * @param  bind_addr  ZMQ bind 地址，默认 "tcp://127.0.0.1:5555"
     * @throws std::runtime_error 当 bind 失败时
     */
    explicit Publisher(const std::string& bind_addr = "tcp://127.0.0.1:5555");

    ~Publisher();

    Publisher(const Publisher&)            = delete;
    Publisher& operator=(const Publisher&) = delete;
    Publisher(Publisher&&)                 noexcept;
    Publisher& operator=(Publisher&&)      noexcept;

    /**
     * @brief  发布一条 FLOW_AGG 消息
     *
     * 内部自动生成 msgId（UUID v4）和 collectTime（当前系统时间）。
     * 发送失败时记录错误日志但不抛异常（保证计算流水线不中断）。
     *
     * @param  payload  待发送数据
     * @return true = 发送成功
     */
    bool publish(const FlowAggPayload& payload);

    /**
     * @brief  批量发布（逐条调用 publish）
     * @param  payloads  消息列表
     * @return 成功发送的条数
     */
    std::size_t publish_batch(const std::vector<FlowAggPayload>& payloads);

    /** @return Socket 是否处于活跃状态 */
    [[nodiscard]] bool is_active() const noexcept;

    /** 主动关闭 Socket 和 Context */
    void close() noexcept;

private:
    struct Impl;
    Impl* impl_ = nullptr;
};

// ============================================================
// 工具函数
// ============================================================

/**
 * @brief  从 FlowPressSummary 列表构造 FlowAggPayload 列表
 *
 * 自动执行异常检测（压力越限 / 流量突增），填充 is_abnormal / abnormal_type 字段。
 *
 * @param  summaries        水力平差摘要列表
 * @param  agg_window_sec   聚合时间窗口（秒）
 * @param  zone_id_map      device_id → zone_id 的映射（从 PostgreSQL 查询）
 * @param  device_type_map  device_id → device_type 的映射
 * @return 可直接推送的 FlowAggPayload 列表
 */
[[nodiscard]]
std::vector<FlowAggPayload> build_payloads(
    const std::vector<hydraulic::FlowPressSummary>& summaries,
    int                                              agg_window_sec,
    const std::unordered_map<std::string, int>&      zone_id_map,
    const std::unordered_map<std::string, short>&    device_type_map);

/**
 * @brief  生成 UUID v4 字符串（用于 msgId，格式：8-4-4-4-12）
 * @return 标准 UUID 字符串，例如 "550e8400-e29b-41d4-a716-446655440000"
 */
[[nodiscard]]
std::string generate_uuid();

/**
 * @brief  获取当前时间的格式化字符串（"yyyy-MM-dd HH:mm:ss"）
 * @return 格式化时间字符串
 */
[[nodiscard]]
std::string current_datetime_str();

/**
 * @brief  将 FlowAggPayload 序列化为 JSON 字符串（无外部 JSON 库依赖）
 * @param  payload   消息内容
 * @param  msg_id    消息唯一 ID
 * @param  datetime  采集时间字符串
 * @return UTF-8 JSON 字符串
 */
[[nodiscard]]
std::string serialize_to_json(const FlowAggPayload& payload,
                               const std::string&    msg_id,
                               const std::string&    datetime);

} // namespace waternet::zmq_pub
