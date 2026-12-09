/**
 * @file    pg_reader.cpp
 * @brief   PostgreSQL 数据读取模块 —— 实现
 */
#include "pg_reader.h"

#include <cmath>
#include <format>
#include <optional>
#include <algorithm>
#include <unordered_map>
#include <unordered_set>
#include "wn_print.h"

#include <pqxx/pqxx>

namespace waternet::pg {

namespace {

constexpr double M3H_TO_M3S   = 1.0 / 3600.0;
constexpr double MPA_TO_HEADM = 1.0e6 / (1000.0 * 9.81);
constexpr double DEFAULT_RESERVOIR_HEAD_M = 35.0;
constexpr double DEFAULT_PIPE_LENGTH_M    = 100.0;
constexpr double DEFAULT_DEMAND_M3S       = 0.001;

struct LatestReading {
    double flow_m3h  = 0.0;
    double press_mpa = 0.0;
    bool   has_flow  = false;
    bool   has_press = false;
    short  device_use = 0;
};

double roughness_from_material(const std::string& material) {
    if (material == "PVC" || material == "PE") {
        return 0.00015;
    }
    if (material == "STEEL") {
        return 0.00045;
    }
    return 0.00026;
}

std::unordered_map<std::string, LatestReading>
fetch_latest_readings(pqxx::read_transaction& txn, int minutes) {
    std::unordered_map<std::string, LatestReading> out;

    const auto rows = txn.exec_params(
        R"(
        WITH recent AS (
            SELECT device_id,
                   flow_value,
                   press_value,
                   collect_time,
                   ROW_NUMBER() OVER (
                       PARTITION BY device_id ORDER BY collect_time DESC
                   ) AS rn
              FROM device_flow_press
             WHERE collect_time >= NOW() - ($1 || ' minutes')::INTERVAL
        )
        SELECT r.device_id,
               r.flow_value,
               r.press_value,
               COALESCE(pd.device_use, 0) AS device_use
          FROM recent r
          LEFT JOIN pipe_device pd ON pd.device_id = r.device_id
         WHERE r.rn = 1
        )",
        minutes);

    for (const auto& row : rows) {
        LatestReading rd;
        rd.device_use = static_cast<short>(row[3].as<int>());
        if (!row[1].is_null()) {
            rd.flow_m3h  = row[1].as<double>();
            rd.has_flow  = true;
        }
        if (!row[2].is_null()) {
            rd.press_mpa = row[2].as<double>();
            rd.has_press = true;
        }
        out.emplace(row[0].as<std::string>(), rd);
    }
    return out;
}

struct DeviceAttr {
    int   zone_id     = 1;
    short device_use  = 0;
    short device_type = 1;
};

std::unordered_map<std::string, DeviceAttr>
fetch_device_attrs(pqxx::read_transaction& txn,
                   const std::unordered_set<std::string>& node_ids) {
    std::unordered_map<std::string, DeviceAttr> out;
    if (node_ids.empty()) {
        return out;
    }

    std::string id_list;
    for (const auto& id : node_ids) {
        if (!id_list.empty()) {
            id_list += ',';
        }
        id_list += txn.quote(id);
    }

    const auto rows = txn.exec(
        "SELECT device_id, COALESCE(zone_id, 1), "
        "COALESCE(device_use, 0), COALESCE(device_type, 1) "
        "FROM pipe_device WHERE device_id IN (" + id_list + ")");

    for (const auto& row : rows) {
        out.emplace(row[0].as<std::string>(), DeviceAttr{
            .zone_id     = row[1].as<int>(),
            .device_use  = static_cast<short>(row[2].as<int>()),
            .device_type = static_cast<short>(row[3].as<int>()),
        });
    }
    return out;
}

double node_demand_m3s(const LatestReading* rd, const DeviceAttr* attr) {
    if (rd != nullptr && rd->device_use == 1) {
        return 0.0;
    }
    if (attr != nullptr && attr->device_use == 1) {
        return 0.0;
    }
    if (rd != nullptr && rd->has_flow) {
        return std::max(rd->flow_m3h * M3H_TO_M3S, 0.0);
    }
    if (attr != nullptr && attr->device_use == 2) {
        return DEFAULT_DEMAND_M3S;
    }
    return 0.0;
}

/**
 * pipe_topology 种子会跳过 SRC-* 虚拟节点，EPANET 要求至少一个 Reservoir。
 * 为每个分区进水表（device_use=1）自动补充 SRC-{zoneId} 水源及进水管。
 */
void ensure_reservoir_feeders(
    hydraulic::Network& net,
    const std::unordered_map<std::string, DeviceAttr>& attrs,
    const std::unordered_map<std::string, LatestReading>& readings)
{
    std::unordered_set<std::string> node_ids;
    for (const auto& n : net.nodes) {
        node_ids.insert(n.id);
    }

    for (const auto& [device_id, attr] : attrs) {
        if (attr.device_use != 1) {
            continue;
        }

        const std::string src_id = std::format("SRC-{}", attr.zone_id);

        bool fed = false;
        for (const auto& p : net.pipes) {
            if (p.node_end == device_id
                && (p.node_start == src_id || p.node_start.starts_with("SRC-"))) {
                fed = true;
                break;
            }
        }
        if (fed) {
            continue;
        }

        if (!node_ids.contains(src_id)) {
            net.nodes.push_back(hydraulic::Node{
                .id           = src_id,
                .demand_m3s   = 0.0,
                .head_m       = DEFAULT_RESERVOIR_HEAD_M,
                .is_reservoir = true,
            });
            node_ids.insert(src_id);
            println("[PgReader] INFO 补充虚拟水源节点: {}", src_id);
        }

        double flow_m3s = DEFAULT_DEMAND_M3S;
        if (const auto it = readings.find(device_id); it != readings.end()
            && it->second.has_flow) {
            flow_m3s = std::max(it->second.flow_m3h * M3H_TO_M3S, 1e-6);
        }

        net.pipes.push_back(hydraulic::Pipe{
            .id          = std::format("FEED-Z{}", attr.zone_id),
            .node_start  = src_id,
            .node_end    = device_id,
            .length_m    = 500.0,
            .diameter_m  = 0.30,
            .roughness   = 0.00026,
            .flow_m3s    = flow_m3s,
        });
        println("[PgReader] INFO 补充进水管: {} -> {}", src_id, device_id);
    }
}

} // anonymous namespace

// ============================================================
// 连接测试
// ============================================================

bool test_connection(const std::string& conn_str) {
    try {
        pqxx::connection conn(conn_str);
        const bool ok = conn.is_open();
        if (ok) {
            println("[PgReader] INFO 数据库连接成功: {}", conn.dbname());
        }
        return ok;
    } catch (const pqxx::broken_connection& ex) {
        println("[PgReader] WARN 数据库连接失败: {}", ex.what());
        return false;
    } catch (const std::exception& ex) {
        println("[PgReader] ERROR 连接异常: {}", ex.what());
        return false;
    }
}

// ============================================================
// 查询噪声采样数据
// ============================================================

std::vector<noise::NoiseRecord> fetch_noise_records(const std::string& conn_str,
                                                     int minutes) {
    std::vector<noise::NoiseRecord> records;

    try {
        pqxx::connection conn(conn_str);
        pqxx::read_transaction txn(conn);

        const auto rows = txn.exec_params(
            R"(
            SELECT device_id,
                   COALESCE(noise_freq, 100.0) AS noise_freq,
                   noise_db
              FROM device_noise_data
             WHERE collect_time >= NOW() - ($1 || ' minutes')::INTERVAL
               AND noise_db IS NOT NULL
             ORDER BY device_id, collect_time
            )",
            minutes);

        records.reserve(rows.size());
        for (const auto& row : rows) {
            records.push_back(noise::NoiseRecord{
                .device_id  = row[0].as<std::string>(),
                .noise_freq = row[1].as<double>(),
                .noise_db   = row[2].as<double>(),
            });
        }

        println("[PgReader] INFO 查询噪声记录: {} 条（最近 {} 分钟）",
                     records.size(), minutes);
    } catch (const pqxx::broken_connection& ex) {
        println("[PgReader] WARN 数据库断连，返回空噪声记录: {}", ex.what());
    } catch (const pqxx::sql_error& ex) {
        println("[PgReader] ERROR SQL 错误 [{}]: {}", ex.sqlstate(), ex.what());
    }

    return records;
}

// ============================================================
// 查询设备元信息
// ============================================================

std::vector<DeviceMeta> fetch_device_meta(const std::string& conn_str) {
    std::vector<DeviceMeta> metas;

    try {
        pqxx::connection conn(conn_str);
        pqxx::read_transaction txn(conn);

        const auto rows = txn.exec(
            R"(
            SELECT device_id,
                   COALESCE(zone_id, 1)              AS zone_id,
                   COALESCE(device_type, 1)          AS device_type,
                   COALESCE(device_use, 0)           AS device_use,
                   COALESCE(NULLIF(device_name, ''), device_id) AS device_name
              FROM pipe_device
             WHERE is_delete = false
             ORDER BY device_id
            )");

        metas.reserve(rows.size());
        for (const auto& row : rows) {
            metas.push_back(DeviceMeta{
                .device_id   = row[0].as<std::string>(),
                .zone_id     = row[1].as<int>(),
                .device_type = static_cast<short>(row[2].as<int>()),
                .device_use  = static_cast<short>(row[3].as<int>()),
                .device_name = row[4].as<std::string>(),
            });
        }

        println("[PgReader] INFO 查询设备元信息: {} 台", metas.size());
    } catch (const pqxx::broken_connection& ex) {
        println("[PgReader] WARN 数据库断连，返回空设备列表: {}", ex.what());
    } catch (const pqxx::sql_error& ex) {
        println("[PgReader] ERROR SQL 错误 [{}]: {}", ex.sqlstate(), ex.what());
    }

    return metas;
}

// ============================================================
// 流量/压力窗口聚合
// ============================================================

std::vector<FlowPressAgg> fetch_flow_press_agg(const std::string& conn_str,
                                                int minutes) {
    std::vector<FlowPressAgg> aggs;

    try {
        pqxx::connection conn(conn_str);
        pqxx::read_transaction txn(conn);

        const auto rows = txn.exec_params(
            R"(
            SELECT device_id,
                   COALESCE(AVG(flow_value),  0) AS avg_flow,
                   COALESCE(MAX(flow_value),  0) AS max_flow,
                   COALESCE(AVG(press_value), 0) AS avg_press,
                   COALESCE(MIN(press_value), 0) AS min_press,
                   COALESCE(MAX(press_value), 0) AS max_press
              FROM device_flow_press
             WHERE collect_time >= NOW() - ($1 || ' minutes')::INTERVAL
             GROUP BY device_id
            HAVING COUNT(*) > 0
             ORDER BY device_id
            )",
            minutes);

        aggs.reserve(rows.size());
        for (const auto& row : rows) {
            aggs.push_back(FlowPressAgg{
                .device_id = row[0].as<std::string>(),
                .avg_flow  = row[1].as<double>(),
                .max_flow  = row[2].as<double>(),
                .avg_press = row[3].as<double>(),
                .min_press = row[4].as<double>(),
                .max_press = row[5].as<double>(),
            });
        }

        println("[PgReader] INFO 流量/压力聚合: {} 台设备（最近 {} 分钟）",
                     aggs.size(), minutes);
    } catch (const pqxx::broken_connection& ex) {
        println("[PgReader] WARN 数据库断连，返回空聚合: {}", ex.what());
    } catch (const pqxx::sql_error& ex) {
        println("[PgReader] ERROR SQL 错误 [{}]: {}", ex.sqlstate(), ex.what());
    }

    return aggs;
}

std::vector<hydraulic::FlowPressSummary> to_flow_press_summaries(
    const std::vector<FlowPressAgg>& aggs)
{
    std::vector<hydraulic::FlowPressSummary> summaries;
    summaries.reserve(aggs.size());

    for (const auto& a : aggs) {
        const bool has_flow  = a.avg_flow > 0.0 || a.max_flow > 0.0;
        const bool has_press = a.avg_press > 0.0 || a.max_press > 0.0;
        if (!has_flow && !has_press) {
            continue;
        }
        summaries.push_back(hydraulic::FlowPressSummary{
            .device_id  = a.device_id,
            .avg_flow   = a.avg_flow,
            .max_flow   = a.max_flow,
            .avg_press  = a.avg_press,
            .min_press  = a.min_press,
            .max_press  = a.max_press,
        });
    }
    return summaries;
}

// ============================================================
// 从 pipe_topology 构造管网拓扑（实测值驱动）
// ============================================================

std::optional<hydraulic::Network> fetch_network(const std::string& conn_str,
                                                  int flow_window_minutes) {
    try {
        pqxx::connection conn(conn_str);
        pqxx::read_transaction txn(conn);

        const auto readings = fetch_latest_readings(txn, flow_window_minutes);

        const auto pipe_rows = txn.exec(
            R"(
            SELECT pt.pipe_no,
                   pt.node_start,
                   pt.node_end,
                   COALESCE(
                       ST_Length(pt.pipe_geom::geography),
                       100.0
                   )                                              AS length_m,
                   COALESCE(pt.pipe_diameter / 1000.0, 0.15)     AS diameter_m,
                   COALESCE(pt.pipe_material, 'DEMO')            AS pipe_material
              FROM pipe_topology pt
             WHERE pt.node_start IS NOT NULL
               AND pt.node_end   IS NOT NULL
             ORDER BY pt.pipe_id
            )");

        if (pipe_rows.empty()) {
            println("[PgReader] INFO pipe_topology 为空，无法构建管网");
            return std::nullopt;
        }

        std::unordered_set<std::string> node_ids;
        hydraulic::Network net;

        net.pipes.reserve(pipe_rows.size());
        for (const auto& row : pipe_rows) {
            const std::string pipe_id   = row[0].as<std::string>();
            const std::string node_start = row[1].as<std::string>();
            const std::string node_end   = row[2].as<std::string>();
            const double length_m  = row[3].as<double>();
            const double diam_m    = row[4].as<double>();
            const std::string mat  = row[5].as<std::string>();

            node_ids.insert(node_start);
            node_ids.insert(node_end);

            double flow_m3s = DEFAULT_DEMAND_M3S;
            const auto rs = readings.find(node_start);
            const auto re = readings.find(node_end);
            if (rs != readings.end() && rs->second.has_flow
                && re != readings.end() && re->second.has_flow) {
                flow_m3s = (rs->second.flow_m3h + re->second.flow_m3h)
                           * 0.5 * M3H_TO_M3S;
            } else if (rs != readings.end() && rs->second.has_flow) {
                flow_m3s = rs->second.flow_m3h * M3H_TO_M3S;
            } else if (re != readings.end() && re->second.has_flow) {
                flow_m3s = re->second.flow_m3h * M3H_TO_M3S;
            }

            net.pipes.push_back(hydraulic::Pipe{
                .id          = pipe_id,
                .node_start  = node_start,
                .node_end    = node_end,
                .length_m    = std::max(length_m, 1.0),
                .diameter_m  = std::max(diam_m, 0.05),
                .roughness   = roughness_from_material(mat),
                .flow_m3s    = std::max(flow_m3s, 1e-6),
            });
        }

        net.nodes.reserve(node_ids.size());
        const auto device_attrs = fetch_device_attrs(txn, node_ids);

        for (const auto& nid : node_ids) {
            const bool is_src = nid.starts_with("SRC");

            const LatestReading* rd = nullptr;
            if (const auto it = readings.find(nid); it != readings.end()) {
                rd = &it->second;
            }
            const DeviceAttr* attr = nullptr;
            if (const auto it = device_attrs.find(nid); it != device_attrs.end()) {
                attr = &it->second;
            }

            double demand_m3s = node_demand_m3s(rd, attr);
            double head_m     = 0.0;
            bool   is_reservoir = is_src;

            if (rd != nullptr && rd->has_press) {
                head_m = rd->press_mpa * MPA_TO_HEADM;
            }

            if (is_src) {
                is_reservoir = true;
                if (head_m < 1.0) {
                    head_m = DEFAULT_RESERVOIR_HEAD_M;
                }
                demand_m3s = 0.0;
            }

            net.nodes.push_back(hydraulic::Node{
                .id           = nid,
                .demand_m3s   = demand_m3s,
                .head_m       = head_m,
                .is_reservoir = is_reservoir,
            });
        }

        ensure_reservoir_feeders(net, device_attrs, readings);

        const int reservoir_count = static_cast<int>(std::count_if(
            net.nodes.begin(), net.nodes.end(),
            [](const hydraulic::Node& n) { return n.is_reservoir; }));

        println("[PgReader] INFO 从数据库加载管网: {} 管段, {} 节点（水源 {} 个，实测读数 {} 台）",
                     net.pipes.size(), net.nodes.size(), reservoir_count, readings.size());
        return net;

    } catch (const pqxx::broken_connection& ex) {
        println("[PgReader] WARN 数据库断连，无法加载管网拓扑: {}", ex.what());
        return std::nullopt;
    } catch (const pqxx::sql_error& ex) {
        println("[PgReader] ERROR SQL 错误 [{}]: {}", ex.sqlstate(), ex.what());
        return std::nullopt;
    }
}

// ============================================================
// DeviceMeta → 快速查找 Map
// ============================================================

std::pair<std::unordered_map<std::string, int>,
          std::unordered_map<std::string, short>>
build_device_maps(const std::vector<DeviceMeta>& metas) {
    std::unordered_map<std::string, int>   zone_map;
    std::unordered_map<std::string, short> type_map;
    zone_map.reserve(metas.size());
    type_map.reserve(metas.size());

    for (const auto& m : metas) {
        zone_map[m.device_id] = m.zone_id;
        type_map[m.device_id] = m.device_type;
    }
    return {std::move(zone_map), std::move(type_map)};
}

} // namespace waternet::pg
