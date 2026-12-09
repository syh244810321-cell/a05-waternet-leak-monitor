/**
 * @file    zmq_publisher.cpp
 * @brief   ZeroMQ 数据推送模块 —— 实现
 *
 * ZMQ PUB Socket 生命周期：
 *   构造 → zmq_ctx_new() + zmq_socket(PUB) + zmq_bind()
 *   使用 → zmq_send() 两帧（Topic + JSON Body）
 *   析构 → zmq_close() + zmq_ctx_destroy()
 *
 * JSON 序列化采用手写字符串格式化（std::format），避免引入 nlohmann/json 等外部依赖，
 * 保持构建系统简洁。浮点数精度保留 4 位小数（与 Java BigDecimal HALF_UP 对齐）。
 *
 * UUID v4 生成使用 C++20 <random>，种子由 std::random_device 提供。
 *
 * @see zmq_publisher.h
 */
#include "zmq_publisher.h"

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <format>
#include "wn_print.h"
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <unordered_map>

// ZeroMQ C 接口
#include <zmq.h>

namespace waternet::zmq_pub {

// ============================================================
// PIMPL 实现体
// ============================================================

struct Publisher::Impl {
    void* context = nullptr;  ///< ZMQ Context
    void* socket  = nullptr;  ///< ZMQ PUB Socket
    bool  active  = false;
};

// ============================================================
// Publisher 构造 / 析构
// ============================================================

Publisher::Publisher(const std::string& bind_addr) : impl_(new Impl{}) {
    impl_->context = zmq_ctx_new();
    if (!impl_->context) {
        delete impl_;
        impl_ = nullptr;
        throw std::runtime_error("[ZmqPublisher] zmq_ctx_new() 失败");
    }

    impl_->socket = zmq_socket(impl_->context, ZMQ_PUB);
    if (!impl_->socket) {
        zmq_ctx_destroy(impl_->context);
        delete impl_;
        impl_ = nullptr;
        throw std::runtime_error("[ZmqPublisher] zmq_socket(PUB) 失败");
    }

    // 设置发送高水位线（防止慢订阅者堆积）：1000 条消息
    const int hwm = 1000;
    zmq_setsockopt(impl_->socket, ZMQ_SNDHWM, &hwm, sizeof(hwm));

    // 设置发送超时：500 ms（避免 publish 阻塞计算流水线）
    const int send_timeout = 500;
    zmq_setsockopt(impl_->socket, ZMQ_SNDTIMEO, &send_timeout, sizeof(send_timeout));

    const int rc = zmq_bind(impl_->socket, bind_addr.c_str());
    if (rc != 0) {
        const int err = zmq_errno();
        zmq_close(impl_->socket);
        zmq_ctx_destroy(impl_->context);
        delete impl_;
        impl_ = nullptr;

        // 把裸 errno 翻译成人话 —— 只报 "errno=100" 排查起来非常费劲，
        // 尤其是 EADDRINUSE：几乎总是"已经有一个引擎实例在跑"。
        std::string hint;
        if (err == EADDRINUSE) {
            hint = "地址已被占用：多半是已经有一个 waternet_engine.exe 在运行。\n"
                   "      处置：先执行 .\\stop-engine.ps1 停掉旧实例再启动；\n"
                   "      或查占用者：netstat -ano | findstr :5555（末列 PID 即持有者）";
        } else if (err == EACCES) {
            hint = "权限不足，无法绑定该地址：1024 以下端口需要管理员权限，"
                   "或端口被安全策略/防火墙占用";
        } else if (err == EADDRNOTAVAIL) {
            hint = "该地址在本机不可用：请检查 ZMQ_BIND 里的 IP 是否为本机网卡地址"
                   "（config/engine.env）";
        } else if (err == ENODEV) {
            hint = "ZMQ_BIND 里的传输协议或地址格式不被识别，"
                   "正确格式形如 tcp://127.0.0.1:5555";
        } else {
            hint = "未知错误，请用 zmq_strerror 进一步确认";
        }

        throw std::runtime_error(std::format(
            "[ZmqPublisher] zmq_bind({}) 失败: {}（errno={}）\n      {}",
            bind_addr, zmq_strerror(err), err, hint));
    }

    impl_->active = true;
    println("[ZmqPublisher] INFO PUB Socket bind: {}", bind_addr);
}

Publisher::~Publisher() {
    close();
    delete impl_;
}

Publisher::Publisher(Publisher&& other) noexcept : impl_(other.impl_) {
    other.impl_ = nullptr;
}

Publisher& Publisher::operator=(Publisher&& other) noexcept {
    if (this != &other) {
        close();
        delete impl_;
        impl_       = other.impl_;
        other.impl_ = nullptr;
    }
    return *this;
}

void Publisher::close() noexcept {
    if (!impl_) return;
    if (impl_->socket) {
        zmq_close(impl_->socket);
        impl_->socket = nullptr;
    }
    if (impl_->context) {
        zmq_ctx_destroy(impl_->context);
        impl_->context = nullptr;
    }
    impl_->active = false;
}

bool Publisher::is_active() const noexcept {
    return impl_ && impl_->active;
}

// ============================================================
// 发布单条消息
// ============================================================

bool Publisher::publish(const FlowAggPayload& payload) {
    if (!is_active()) {
        println("[ZmqPublisher] ERROR Socket 未就绪，跳过发送 device={}",
                     payload.device_id);
        return false;
    }

    const std::string msg_id  = generate_uuid();
    const std::string dt_str  = current_datetime_str();
    const std::string topic   = std::string(TOPIC_FLOW_AGG);
    const std::string body    = serialize_to_json(payload, msg_id, dt_str);

    // 帧1：Topic（SNDMORE 标志表示多帧消息）
    int rc = zmq_send(impl_->socket,
                      topic.c_str(),
                      topic.size(),
                      ZMQ_SNDMORE);
    if (rc < 0) {
        println("[ZmqPublisher] ERROR 发送 Topic 帧失败 device={} errno={}",
                     payload.device_id, zmq_errno());
        return false;
    }

    // 帧2：JSON Body
    rc = zmq_send(impl_->socket, body.c_str(), body.size(), 0);
    if (rc < 0) {
        println("[ZmqPublisher] ERROR 发送 Body 帧失败 device={} errno={}",
                     payload.device_id, zmq_errno());
        return false;
    }

    println("[ZmqPublisher] INFO 推送 FLOW_AGG device={} avg_flow={:.2f} m³/h "
                 "avg_press={:.4f} MPa abnormal={}",
                 payload.device_id, payload.avg_flow, payload.avg_press,
                 payload.is_abnormal ? payload.abnormal_type : "NONE");
    return true;
}

std::size_t Publisher::publish_batch(const std::vector<FlowAggPayload>& payloads) {
    std::size_t success = 0;
    for (const auto& p : payloads) {
        if (publish(p)) ++success;
    }
    println("[ZmqPublisher] INFO 批量推送完成: {}/{}", success, payloads.size());
    return success;
}

// ============================================================
// UUID v4 生成
// ============================================================

std::string generate_uuid() {
    // 使用线程局部随机引擎，避免每次构造开销
    thread_local std::mt19937_64 engine{std::random_device{}()};
    thread_local std::uniform_int_distribution<uint64_t> dist;

    const uint64_t hi = dist(engine);
    const uint64_t lo = dist(engine);

    // 按 RFC 4122 v4 规范设置版本位和变体位
    const uint64_t hi_v4  = (hi & 0xFFFFFFFFFFFF0FFFULL) | 0x0000000000004000ULL;
    const uint64_t lo_var = (lo & 0x3FFFFFFFFFFFFFFFULL) | 0x8000000000000000ULL;

    return std::format("{:08x}-{:04x}-{:04x}-{:04x}-{:012x}",
                       static_cast<uint32_t>(hi_v4 >> 32),
                       static_cast<uint16_t>(hi_v4 >> 16),
                       static_cast<uint16_t>(hi_v4),
                       static_cast<uint16_t>(lo_var >> 48),
                       lo_var & 0x0000FFFFFFFFFFFFULL);
}

// ============================================================
// 当前时间格式化（"yyyy-MM-dd HH:mm:ss"）
// ============================================================

std::string current_datetime_str() {
    const auto now   = std::chrono::system_clock::now();
    const auto t_c   = std::chrono::system_clock::to_time_t(now);
    std::tm    tm_val{};

#ifdef _WIN32
    localtime_s(&tm_val, &t_c);
#else
    localtime_r(&t_c, &tm_val);
#endif

    return std::format("{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}",
                       tm_val.tm_year + 1900,
                       tm_val.tm_mon  + 1,
                       tm_val.tm_mday,
                       tm_val.tm_hour,
                       tm_val.tm_min,
                       tm_val.tm_sec);
}

// ============================================================
// JSON 序列化（手写，无外部库依赖）
// ============================================================

std::string serialize_to_json(const FlowAggPayload& p,
                               const std::string&    msg_id,
                               const std::string&    datetime) {
    // 布尔值序列化为 JSON 小写字面量
    const std::string_view is_abnormal_str = p.is_abnormal ? "true" : "false";

    return std::format(
        R"({{)"
        R"("version":"{}")"
        R"(,"msgId":"{}")"
        R"(,"source":"{}")"
        R"(,"deviceId":"{}")"
        R"(,"zoneId":{})"
        R"(,"deviceType":{})"
        R"(,"aggWindowSec":{})"
        R"(,"avgFlow":{:.4f})"
        R"(,"maxFlow":{:.4f})"
        R"(,"avgPress":{:.4f})"
        R"(,"minPress":{:.4f})"
        R"(,"maxPress":{:.4f})"
        R"(,"signalType":"{}")"
        R"(,"abnormalType":"{}")"
        R"(,"isAbnormal":{})"
        R"(,"collectTime":"{}")"
        R"(,"dataSource":{})"
        R"(}})",
        PROTOCOL_VERSION,
        msg_id,
        SOURCE_CPP,
        p.device_id,
        p.zone_id,
        p.device_type,
        p.agg_window_sec,
        p.avg_flow,
        p.max_flow,
        p.avg_press,
        p.min_press,
        p.max_press,
        SIGNAL_TYPE,
        p.abnormal_type.empty() ? ABNORMAL_NONE : std::string_view{p.abnormal_type},
        is_abnormal_str,
        datetime,
        p.data_source);
}

// ============================================================
// FlowPressSummary → FlowAggPayload（含异常检测）
// ============================================================

std::vector<FlowAggPayload> build_payloads(
    const std::vector<hydraulic::FlowPressSummary>&  summaries,
    int                                               agg_window_sec,
    const std::unordered_map<std::string, int>&       zone_id_map,
    const std::unordered_map<std::string, short>&     device_type_map)
{
    // 只用电磁流量计构造流量基准。
    // 压力计/噪声仪在 FLOW_AGG 中的 avg_flow 为 0，若混入全网均值，
    // 会把正常进水表误判成 FLOW_SPIKE。device_type=4 对应电磁流量计。
    double global_avg_flow = 0.0;
    std::size_t flow_meter_count = 0;
    for (const auto& s : summaries) {
        const int device_type = device_type_map.contains(s.device_id)
            ? device_type_map.at(s.device_id) : 0;
        if (device_type == 4 && s.avg_flow > 0.0) {
            global_avg_flow += s.avg_flow;
            ++flow_meter_count;
        }
    }
    if (flow_meter_count > 0) {
        global_avg_flow /= static_cast<double>(flow_meter_count);
    }

    std::vector<FlowAggPayload> result;
    result.reserve(summaries.size());

    for (const auto& s : summaries) {
        // 查询设备属性（未找到则使用默认值）
        const int   zone_id     = zone_id_map.count(s.device_id)
                                    ? zone_id_map.at(s.device_id) : 1;
        const short device_type = device_type_map.count(s.device_id)
                                    ? device_type_map.at(s.device_id) : 1;

        // 异常检测（按优先级排序，取最严重的一类）
        bool        is_abnormal   = false;
        std::string abnormal_type = std::string(ABNORMAL_NONE);

        if (s.avg_press < PRESS_LOW_THRESHOLD) {
            is_abnormal   = true;
            abnormal_type = std::string(ABNORMAL_PRESS_LOW);
        } else if (s.avg_press > PRESS_HIGH_THRESHOLD) {
            is_abnormal   = true;
            abnormal_type = std::string(ABNORMAL_PRESS_HIGH);
        }

        // FLOW_SPIKE 只适用于流量计，不能用于压力/噪声设备。
        if (device_type == 4 && global_avg_flow > 1e-6 &&
            s.max_flow > global_avg_flow * FLOW_SPIKE_RATIO)
        {
            is_abnormal = true;
            // 若同时有压力异常，合并为 FLOW_PRESS
            abnormal_type = (abnormal_type != std::string(ABNORMAL_NONE))
                              ? std::string(ABNORMAL_FLOW_PRESS)
                              : std::string(ABNORMAL_FLOW_SPIKE);
        }

        result.push_back(FlowAggPayload{
            .device_id      = s.device_id,
            .zone_id        = zone_id,
            .device_type    = device_type,
            .agg_window_sec = agg_window_sec,
            .avg_flow       = s.avg_flow,
            .max_flow       = s.max_flow,
            .avg_press      = s.avg_press,
            .min_press      = s.min_press,
            .max_press      = s.max_press,
            .is_abnormal    = is_abnormal,
            .abnormal_type  = std::move(abnormal_type),
            .data_source    = 3,   // 3 = C++ 计算引擎
        });
    }

    return result;
}

} // namespace waternet::zmq_pub
