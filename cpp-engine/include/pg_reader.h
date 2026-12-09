/**
 * @file    pg_reader.h
 * @brief   PostgreSQL 数据读取模块 —— 接口声明
 *
 * 使用 libpqxx（C++ 官方 PostgreSQL 客户端库）从以下表中读取数据：
 *   - device_noise_data    → 噪声降噪输入
 *   - device_flow_press    → 流量压力实测值（供平差校验）
 *   - pipe_device          → 设备属性（zone_id / device_type）
 *   - pipe_topology        → 管网拓扑（节点、管段）
 *
 * 连接串格式（与 application-dev.yml 中的 PostgreSQL 配置一致）：
 *   "host=localhost port=5432 dbname=postgres user=postgres password=CHANGE_ME_LOCALLY"
 *
 * @note  所有读取函数使用只读事务（pqxx::read_transaction），不修改数据。
 *        查询均限制时间范围为最近 N 分钟（默认 10 分钟），避免全表扫描。
 *
 * @author  WaterNet C++ Engine
 * @version 1.0
 */
#pragma once

#include "noise_denoiser.h"
#include "hydraulic_solver.h"

#include <optional>
#include <string>
#include <unordered_map>
#include <vector>

namespace waternet::pg {

// ============================================================
// 数据结构
// ============================================================

/**
 * @brief  设备基本属性（从 pipe_device 查询）
 */
struct DeviceMeta {
    std::string device_id;    ///< UUID
    int         zone_id;      ///< 所属 DMA 分区
    short       device_type;  ///< 设备类型 1~4
    short       device_use;   ///< 设备用途 0/1/2
    std::string device_name;  ///< 显示名称
};

/**
 * @brief  单设备在统计窗口内的流量/压力聚合（来自 device_flow_press）
 */
struct FlowPressAgg {
    std::string device_id;
    double      avg_flow   = 0.0;   ///< m³/h
    double      max_flow   = 0.0;   ///< m³/h
    double      avg_press  = 0.0;   ///< MPa
    double      min_press  = 0.0;   ///< MPa
    double      max_press  = 0.0;   ///< MPa
};

// ============================================================
// 公开接口
// ============================================================

/**
 * @brief  测试 PostgreSQL 连接是否可用
 * @param  conn_str  PostgreSQL 连接字符串
 * @return true = 连接成功
 */
[[nodiscard]]
bool test_connection(const std::string& conn_str);

/**
 * @brief  查询最近 N 分钟的噪声采样数据
 *
 * SQL：SELECT device_id, noise_freq, noise_db
 *        FROM device_noise_data
 *       WHERE collect_time >= NOW() - INTERVAL 'N minutes'
 *         AND noise_db IS NOT NULL
 *       ORDER BY device_id, collect_time
 *
 * @param  conn_str  PostgreSQL 连接字符串
 * @param  minutes   时间范围（分钟），默认 10
 * @return 原始噪声记录列表（按设备、时间升序）
 */
[[nodiscard]]
std::vector<noise::NoiseRecord> fetch_noise_records(const std::string& conn_str,
                                                     int minutes = 10);

/**
 * @brief  查询设备元信息（zone_id / device_type）
 *
 * SQL：SELECT device_id, zone_id, device_type, device_name
 *        FROM pipe_device
 *       WHERE deleted = false
 *
 * @param  conn_str  PostgreSQL 连接字符串
 * @return 设备元信息列表
 */
[[nodiscard]]
std::vector<DeviceMeta> fetch_device_meta(const std::string& conn_str);

/**
 * @brief  从 pipe_topology + device_flow_press 构造管网拓扑
 *
 * 管段几何、管径来自 pipe_topology；节点需水量与初始管段流量来自
 * device_flow_press 最近实测值（无读数时使用极小默认值）。
 *
 * @param  conn_str            PostgreSQL 连接字符串
 * @param  flow_window_minutes  流量/压力查询窗口（分钟）
 * @return 管网拓扑，或 nullopt（数据库无拓扑数据）
 */
[[nodiscard]]
std::optional<hydraulic::Network> fetch_network(const std::string& conn_str,
                                                  int flow_window_minutes = 10);

/**
 * @brief  聚合统计窗口内各设备流量/压力（供 ZMQ FLOW_AGG 推送）
 *
 * SQL：按 device_id 对 device_flow_press 做 AVG/MAX/MIN 聚合。
 *
 * @param  conn_str  PostgreSQL 连接字符串
 * @param  minutes   统计窗口（分钟），通常与 AGG_INTERVAL_SEC 对齐
 * @return 每设备一条聚合记录；无数据时返回空列表
 */
[[nodiscard]]
std::vector<FlowPressAgg> fetch_flow_press_agg(const std::string& conn_str,
                                                int minutes);

/**
 * @brief  将数据库聚合结果转换为 ZeroMQ 推送摘要
 */
[[nodiscard]]
std::vector<hydraulic::FlowPressSummary> to_flow_press_summaries(
    const std::vector<FlowPressAgg>& aggs);

/**
 * @brief  将 DeviceMeta 列表转换为快速查找 Map
 *
 * @param  metas  设备元信息列表
 * @return {zone_id_map, device_type_map}（按 device_id 索引）
 */
[[nodiscard]]
std::pair<std::unordered_map<std::string, int>,
          std::unordered_map<std::string, short>>
build_device_maps(const std::vector<DeviceMeta>& metas);

} // namespace waternet::pg
