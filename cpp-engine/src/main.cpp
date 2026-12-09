/**
 * @file    main.cpp
 * @brief   WaterNet C++ 实时计算引擎 —— 主入口
 *
 * 程序架构（单线程事件循环）：
 *
 *   ┌──────────────────────────────────────────────────────────┐
 *   │  启动 → 加载配置 → 绑定 ZMQ PUB Socket                  │
 *   │                                                          │
 *   │  ┌─────────────── 主计算循环（每 AGG_INTERVAL_SEC 一次）─┤
 *   │  │                                                       │
 *   │  │  1. 从 PostgreSQL 拉取噪声数据 + 设备元信息           │
 *   │  │  2. 声波降噪（中值 + Butterworth + 特征提取）         │
 *   │  │  3. 从 PostgreSQL 加载管网拓扑与实测流量/压力           │
 *   │  │  4. Hardy-Cross 水力平差（边界条件来自实测值）        │
 *   │  │  5. EPANET 精化仿真（.inp 由数据库拓扑动态生成）      │
 *   │  │  6. 从 device_flow_press 聚合构造 FLOW_AGG 消息     │
 *   │  │  7. ZeroMQ PUB 推送至 Java 后端                       │
 *   │  │                                                       │
 *   │  └────────────────────────────────────────────────────── ┘
 *   └──────────────────────────────────────────────────────────┘
 *
 * 信号处理：SIGINT / SIGTERM → 优雅退出（关闭 ZMQ Socket，释放资源）
 *
 * 配置文件：config/engine.env（KEY=VALUE 格式，支持 # 注释）
 *
 * @author  WaterNet C++ Engine
 * @version 1.0
 */
#include "noise_denoiser.h"
#include "hydraulic_solver.h"
#include "epanet_runner.h"
#include "zmq_publisher.h"
#include "pg_reader.h"

#include <atomic>
#include <chrono>
#include <csignal>
#include <filesystem>
#include <format>
#include <fstream>
#include "wn_print.h"
#include <sstream>
#include <string>
#include <thread>
#include <unordered_map>

// ============================================================
// 全局停止标志（信号处理）
// ============================================================

namespace {

std::atomic<bool> g_stop{false};

void signal_handler(int sig) {
    println("\n[Main] 收到信号 {}，准备退出...", sig);
    g_stop.store(true, std::memory_order_release);
}

// ============================================================
// 配置加载（engine.env）
// ============================================================

/**
 * @brief  从 KEY=VALUE 格式文件加载配置
 * @param  path  配置文件路径
 * @return 配置 Map；文件不存在时返回空 Map（使用默认值）
 */
std::unordered_map<std::string, std::string> load_config(
    const std::filesystem::path& path)
{
    std::unordered_map<std::string, std::string> cfg;

    if (!std::filesystem::exists(path)) {
        println("[Main] WARN 配置文件不存在: {}，使用内置默认值",
                     path.string());
        return cfg;
    }

    std::ifstream f(path);
    std::string line;
    while (std::getline(f, line)) {
        // 跳过注释和空行
        if (line.empty() || line[0] == '#') continue;
        const auto eq = line.find('=');
        if (eq == std::string::npos) continue;
        const std::string key = line.substr(0, eq);
        const std::string val = line.substr(eq + 1);
        cfg[key] = val;
    }
    println("[Main] INFO 已加载配置 {} 项: {}", cfg.size(), path.string());
    return cfg;
}

/**
 * @brief  从配置 Map 中取值，不存在则返回默认值
 */
std::string cfg_get(const std::unordered_map<std::string, std::string>& cfg,
                    const std::string& key,
                    const std::string& default_val)
{
    const auto it = cfg.find(key);
    return (it != cfg.end()) ? it->second : default_val;
}

} // anonymous namespace

// ============================================================
// 主程序入口
// ============================================================

int main() {
    wn_init_console_utf8();

    println("================================================================");
    println(" WaterNet C++ 实时计算引擎 v1.0");
    println(" 功能：声波降噪 / 水力平差 / EPANET 仿真 / ZeroMQ 推送");
    println("================================================================");

    // 注册信号处理（SIGINT = Ctrl+C，SIGTERM = 系统停止）
    std::signal(SIGINT,  signal_handler);
    std::signal(SIGTERM, signal_handler);

    // --- 加载配置 ---
    const auto cfg = load_config("config/engine.env");

    const std::string pg_conn_str  = cfg_get(cfg, "PG_CONN",
        "host=localhost port=5432 dbname=postgres user=postgres password=CHANGE_ME_LOCALLY");
    const std::string zmq_bind     = cfg_get(cfg, "ZMQ_BIND",
        "tcp://127.0.0.1:5555");
    const int agg_interval_sec     = std::stoi(cfg_get(cfg, "AGG_INTERVAL_SEC", "300"));
    const int noise_query_min      = std::stoi(cfg_get(cfg, "NOISE_QUERY_MIN",  "10"));
    const std::string epanet_inp   = cfg_get(cfg, "EPANET_INP", "epanet/demo.inp");

    println("[Main] 配置: ZMQ_BIND={} AGG_INTERVAL={}s EPANET_INP={}",
                 zmq_bind, agg_interval_sec, epanet_inp);

    // --- 初始化 ZeroMQ Publisher ---
    std::optional<waternet::zmq_pub::Publisher> publisher;
    try {
        publisher.emplace(zmq_bind);
    } catch (const std::exception& ex) {
        println("[Main] FATAL ZeroMQ 初始化失败: {}", ex.what());
        return 1;
    }

    // --- 测试数据库连接 ---
    const bool db_ok = waternet::pg::test_connection(pg_conn_str);
    if (!db_ok) {
        println("[Main] FATAL 数据库不可用，引擎需要 PostgreSQL 实测数据才能运行");
        return 1;
    }

    // --- EPANET 配置 ---
    waternet::epanet::EpanetConfig epanet_cfg{
        .inp_file      = epanet_inp,
        .rpt_file      = "epanet/demo.rpt",
        .out_file      = "epanet/demo.out",
        .duration_sec  = 3600,
        .hyd_step_sec  = 300,
    };

    println("[Main] 引擎启动，聚合周期 {}s，按 Ctrl+C 退出", agg_interval_sec);
    println("----------------------------------------------------------------");

    // ============================================================
    // 主计算循环
    // ============================================================
    while (!g_stop.load(std::memory_order_acquire)) {
        const auto loop_start = std::chrono::steady_clock::now();

        println("\n[Main] ===== 新一轮计算开始 =====");

        // --------------------------------------------------
        // Step 1: 从 PostgreSQL 拉取数据
        // --------------------------------------------------
        const int flow_window_min = std::max(1, agg_interval_sec / 60);

        auto noise_records = waternet::pg::fetch_noise_records(
            pg_conn_str, noise_query_min);

        auto device_metas = waternet::pg::fetch_device_meta(pg_conn_str);

        auto flow_press_agg = waternet::pg::fetch_flow_press_agg(
            pg_conn_str, flow_window_min);

        auto [zone_map, type_map] = waternet::pg::build_device_maps(device_metas);

        // --------------------------------------------------
        // Step 2: 声波降噪
        // --------------------------------------------------
        std::vector<waternet::noise::DenoisedFeature> noise_features;
        if (!noise_records.empty()) {
            noise_features = waternet::noise::denoise_batch(noise_records);
            println("[Main] 降噪完成: {} 台设备特征提取完毕",
                         noise_features.size());
        } else {
            println("[Main] INFO 无噪声数据，跳过降噪步骤");
        }

        // --------------------------------------------------
        // Step 3~7: 仿真 + ZMQ 推送（需 pipe_topology）
        // --------------------------------------------------
        auto network_opt = waternet::pg::fetch_network(pg_conn_str, flow_window_min);
        if (!network_opt) {
            println("[Main] WARN pipe_topology 无数据，跳过仿真（请确认 Java 后端已写入演示拓扑）");
            auto summaries = waternet::pg::to_flow_press_summaries(flow_press_agg);
            if (!summaries.empty()) {
                const auto payloads = waternet::zmq_pub::build_payloads(
                    summaries, agg_interval_sec, zone_map, type_map);
                const auto sent = publisher->publish_batch(payloads);
                println("[Main] 无拓扑，仅推送实测聚合: {}/{} 条", sent, payloads.size());
            }
        } else {
            waternet::hydraulic::Network network = std::move(*network_opt);

            const auto sim_result = waternet::epanet::run_simulation(epanet_cfg, network);
            println("[Main] 仿真完成: {} nodes={} links={} source={}",
                         sim_result.message,
                         sim_result.nodes.size(),
                         sim_result.links.size(),
                         sim_result.from_epanet ? "EPANET" : "HardyCross");

            auto summaries = waternet::pg::to_flow_press_summaries(flow_press_agg);
            if (summaries.empty()) {
                println("[Main] WARN 统计窗口内无流量/压力实测，回退使用仿真摘要");
                summaries = waternet::epanet::extract_summary(sim_result);
            } else {
                println("[Main] FLOW_AGG 来自数据库实测聚合: {} 台设备", summaries.size());
            }

            const auto payloads = waternet::zmq_pub::build_payloads(
                summaries, agg_interval_sec, zone_map, type_map);

            if (!payloads.empty()) {
                const auto sent = publisher->publish_batch(payloads);
                println("[Main] ZMQ 推送: {}/{} 条成功", sent, payloads.size());
            } else {
                println("[Main] WARN 无可推送的消息（数据库无实测且仿真摘要为空）");
            }
        }

        // --------------------------------------------------
        // 等待下一个聚合周期（支持信号中断）
        // --------------------------------------------------
        const auto loop_end     = std::chrono::steady_clock::now();
        const auto elapsed_ms   = std::chrono::duration_cast<std::chrono::milliseconds>(
                                      loop_end - loop_start).count();
        const auto sleep_ms     = std::max(0LL,
            static_cast<long long>(agg_interval_sec) * 1000LL - elapsed_ms);

        println("[Main] 本轮耗时 {}ms，等待 {}ms 后进入下一轮",
                     elapsed_ms, sleep_ms);

        // 分段等待，保证信号能及时响应
        const auto wake_at = std::chrono::steady_clock::now()
                             + std::chrono::milliseconds(sleep_ms);
        while (!g_stop.load(std::memory_order_acquire)
               && std::chrono::steady_clock::now() < wake_at)
        {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
        }
    }

    // ============================================================
    // 优雅退出
    // ============================================================
    println("\n[Main] 正在关闭 ZeroMQ Socket...");
    publisher->close();
    println("[Main] WaterNet C++ 引擎已安全退出");
    return 0;
}
