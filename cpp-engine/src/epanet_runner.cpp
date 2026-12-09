/**
 * @file    epanet_runner.cpp
 * @brief   EPANET 水力模型调用模块 —— 实现
 *
 * 设计原则：
 *   - EPANET Toolkit 为可选依赖（通过 CMake 的 SWN_USE_EPANET 宏控制）
 *   - 未启用宏时，所有 EPANET 调用被编译期剔除，退化为纯 Hardy-Cross 模式
 *   - 启用宏时，PIMPL 隐藏 epanet2.h 的 C 接口，仅在 .cpp 中可见
 *
 * EPANET 错误码处理：返回值 > 0 为警告，> 100 为错误，EN_checkapi 可获取描述。
 *
 * @see epanet_runner.h
 */
#include "epanet_runner.h"
#include "hydraulic_solver.h"

#include <cmath>
#include <format>
#include <fstream>
#include <numbers>
#include <numeric>
#include "wn_print.h"
#include <stdexcept>
#include <unordered_map>

// 仅当项目集成了 EPANET Toolkit 时才包含其头文件
// 使用 epanet2_2.h（新版 EN_Project 句柄 API），而非旧版全局状态 epanet2.h
#ifdef SWN_USE_EPANET
#  include "epanet2_2.h"
#endif

namespace waternet::epanet {

// ============================================================
// PIMPL 实现体（隐藏 EPANET C 接口类型）
// ============================================================

struct EpanetProject::Impl {
#ifdef SWN_USE_EPANET
    EN_Project handle = nullptr;
#endif
    bool opened = false;
};

// ============================================================
// EpanetProject RAII 实现
// ============================================================

EpanetProject::EpanetProject() : impl_(new Impl{}) {
#ifdef SWN_USE_EPANET
    const int err = EN_createproject(&impl_->handle);
    if (err > 100) {
        delete impl_;
        impl_ = nullptr;
        throw std::runtime_error(std::format(
            "[EpanetRunner] EN_createproject 失败，错误码: {}", err));
    }
    println("[EpanetRunner] INFO EPANET 项目句柄创建成功");
#else
    println("[EpanetRunner] INFO EPANET Toolkit 未启用，将使用 Hardy-Cross Fallback");
#endif
}

EpanetProject::~EpanetProject() {
    close();
    delete impl_;
}

EpanetProject::EpanetProject(EpanetProject&& other) noexcept
    : impl_(other.impl_) {
    other.impl_ = nullptr;
}

EpanetProject& EpanetProject::operator=(EpanetProject&& other) noexcept {
    if (this != &other) {
        close();
        delete impl_;
        impl_       = other.impl_;
        other.impl_ = nullptr;
    }
    return *this;
}

void EpanetProject::open(const EpanetConfig& cfg) {
    if (!impl_) {
        throw std::runtime_error("[EpanetRunner] 句柄无效");
    }

#ifdef SWN_USE_EPANET
    if (impl_->opened) {
        close();
    }
    const std::string inp = cfg.inp_file.string();
    const std::string rpt = cfg.rpt_file.string();
    const std::string out = cfg.out_file.string();

    const int err = EN_open(impl_->handle,
                            inp.c_str(), rpt.c_str(), out.c_str());
    if (err > 100) {
        throw std::runtime_error(std::format(
            "[EpanetRunner] EN_open 失败，错误码: {}，文件: {}", err, inp));
    }

    // 设置仿真时长和水力时步
    EN_settimeparam(impl_->handle, EN_DURATION,  cfg.duration_sec);
    EN_settimeparam(impl_->handle, EN_HYDSTEP,   cfg.hyd_step_sec);

    impl_->opened = true;
    println("[EpanetRunner] INFO 已加载: {}", inp);
#else
    // 无 EPANET 库时记录警告，调用方会走 Fallback 分支
    println("[EpanetRunner] WARN EPANET 未启用，open() 为空操作");
#endif
}

#ifdef SWN_USE_EPANET
namespace {

std::string epanet_error_text(int errcode) {
    char buf[256] = {};
    EN_geterror(errcode, buf, static_cast<int>(sizeof(buf)));
    return std::string(buf);
}

} // anonymous namespace
#endif

SimulationResult EpanetProject::run_hydraulics() {
    SimulationResult result;
    result.from_epanet = false;

#ifdef SWN_USE_EPANET
    if (!impl_ || !impl_->opened) {
        result.message = "EPANET 项目未打开";
        return result;
    }

    // EPANET 2.2 要求：EN_openH → EN_initH → EN_runH → EN_nextH → EN_closeH
    int err = EN_openH(impl_->handle);
    if (err > 100) {
        result.message = std::format("EN_openH 失败，错误码 {}: {}",
                                     err, epanet_error_text(err));
        return result;
    }

    err = EN_initH(impl_->handle, EN_SAVE);
    if (err > 100) {
        result.message = std::format("EN_initH 失败，错误码 {}: {}",
                                     err, epanet_error_text(err));
        return result;
    }

    // 步进仿真直到结束，提取最后时刻结果
    long t  = 0;
    long dt = 0;
    do {
        err = EN_runH(impl_->handle, &t);
        if (err > 100) {
            result.message = std::format("EN_runH 失败，错误码: {}", err);
            return result;
        }
        err = EN_nextH(impl_->handle, &dt);
    } while (dt > 0);

    EN_closeH(impl_->handle);

    // 提取节点结果
    int node_count = 0;
    EN_getcount(impl_->handle, EN_NODECOUNT, &node_count);
    result.nodes.reserve(static_cast<std::size_t>(node_count));

    for (int i = 1; i <= node_count; ++i) {
        char id[EN_MAXID + 1] = {};
        EN_getnodeid(impl_->handle, i, id);

        double pressure = 0.0, head = 0.0, demand = 0.0;
        EN_getnodevalue(impl_->handle, i, EN_PRESSURE, &pressure);
        EN_getnodevalue(impl_->handle, i, EN_HEAD,     &head);
        EN_getnodevalue(impl_->handle, i, EN_DEMAND,   &demand);

        result.nodes.push_back(NodeResult{
            .node_id  = id,
            .pressure = pressure,
            .head     = head,
            .demand   = demand / 3600.0,  // LPS → m³/s
        });
    }

    // 提取管段结果
    int link_count = 0;
    EN_getcount(impl_->handle, EN_LINKCOUNT, &link_count);
    result.links.reserve(static_cast<std::size_t>(link_count));

    for (int i = 1; i <= link_count; ++i) {
        char id[EN_MAXID + 1] = {};
        EN_getlinkid(impl_->handle, i, id);

        int start_node = 0;
        int end_node   = 0;
        EN_getlinknodes(impl_->handle, i, &start_node, &end_node);

        char start_id[EN_MAXID + 1] = {};
        char end_id[EN_MAXID + 1]   = {};
        EN_getnodeid(impl_->handle, start_node, start_id);
        EN_getnodeid(impl_->handle, end_node, end_id);

        double flow = 0.0, velocity = 0.0, headloss = 0.0;
        EN_getlinkvalue(impl_->handle, i, EN_FLOW,     &flow);
        EN_getlinkvalue(impl_->handle, i, EN_VELOCITY, &velocity);
        EN_getlinkvalue(impl_->handle, i, EN_HEADLOSS, &headloss);

        result.links.push_back(LinkResult{
            .link_id    = id,
            .node_start = start_id,
            .node_end   = end_id,
            .flow       = flow / 3600.0,  // m³/h → m³/s
            .velocity   = velocity,
            .headloss   = headloss,
        });
    }

    result.from_epanet = true;
    result.message     = std::format("EPANET 仿真完成，节点={} 管段={}", node_count, link_count);
    println("[EpanetRunner] INFO {}", result.message);

#else
    result.message = "EPANET Toolkit 未启用（SWN_USE_EPANET 未定义）";
#endif

    return result;
}

void EpanetProject::close() noexcept {
    if (!impl_) return;
#ifdef SWN_USE_EPANET
    if (impl_->opened && impl_->handle) {
        EN_close(impl_->handle);
        impl_->opened = false;
    }
    if (impl_->handle) {
        EN_deleteproject(impl_->handle);
        impl_->handle = nullptr;
    }
#endif
}

bool EpanetProject::is_open() const noexcept {
    return impl_ && impl_->opened;
}

// ============================================================
// Hardy-Cross 结果 → SimulationResult（Fallback 转换）
// ============================================================

namespace {

SimulationResult from_hardy_cross(const hydraulic::BalancedResult& balanced,
                                   const hydraulic::Network&         net) {
    [[maybe_unused]] constexpr double RHO     = 1000.0;
    [[maybe_unused]] constexpr double GRAV    = 9.81;
    [[maybe_unused]] constexpr double M3S2M3H = 3600.0;

    SimulationResult result;
    result.from_epanet = false;
    result.message     = std::format("Hardy-Cross Fallback: iter={} converged={}",
                                     balanced.iterations, balanced.converged);

    result.nodes.reserve(balanced.balanced_nodes.size());
    for (const auto& nd : balanced.balanced_nodes) {
        // 水头（m）→ 压力（m H₂O = kPa/9.81），EPANET 默认压力单位为 m
        result.nodes.push_back(NodeResult{
            .node_id  = nd.id,
            .pressure = nd.head_m,          // 以 m 为单位，与 EPANET 一致
            .head     = nd.head_m,
            .demand   = nd.demand_m3s,
        });
    }

    result.links.reserve(balanced.balanced_pipes.size());
    for (const auto& p : balanced.balanced_pipes) {
        const double area     = std::numbers::pi * p.diameter_m * p.diameter_m / 4.0;
        const double velocity = (area > 1e-9) ? (p.flow_m3s / area) : 0.0;
        result.links.push_back(LinkResult{
            .link_id    = p.id,
            .node_start = p.node_start,
            .node_end   = p.node_end,
            .flow       = p.flow_m3s,
            .velocity   = velocity,
            .headloss   = hydraulic::head_loss(p),
        });
    }

    return result;
}

} // anonymous namespace

// ============================================================
// 自动化仿真入口（含 Fallback）
// ============================================================

SimulationResult run_simulation(const EpanetConfig&       cfg,
                                 const hydraulic::Network& network) {
    auto balanced = hydraulic::hardy_cross(network);

    if (!cfg.inp_file.empty() && !network.nodes.empty()) {
        try {
            write_inp_from_network(cfg.inp_file, network);

            EpanetProject proj;
            proj.open(cfg);
            auto result = proj.run_hydraulics();
            if (result.from_epanet) {
                return result;
            }
            println("[EpanetRunner] WARN EPANET 未产出有效结果: {}，切换 Fallback",
                         result.message);
        } catch (const std::exception& ex) {
            println("[EpanetRunner] WARN EPANET 异常: {}，切换 Hardy-Cross Fallback",
                         ex.what());
        }
    }

    return from_hardy_cross(balanced, network);
}

// ============================================================
// SimulationResult → FlowPressSummary
// ============================================================

std::vector<hydraulic::FlowPressSummary> extract_summary(const SimulationResult& result) {
    constexpr double METER_TO_MPA = 1000.0 * 9.81 / 1.0e6;
    constexpr double M3S_TO_M3H   = 3600.0;

    std::unordered_map<std::string, std::vector<double>> node_flows;
    for (const auto& lk : result.links) {
        if (lk.node_start.empty() || lk.node_end.empty()) {
            continue;
        }
        const double q_m3h = std::abs(lk.flow) * M3S_TO_M3H;
        node_flows[lk.node_start].push_back(q_m3h);
        node_flows[lk.node_end].push_back(-q_m3h);
    }

    std::vector<hydraulic::FlowPressSummary> summaries;
    summaries.reserve(result.nodes.size());

    for (const auto& nd : result.nodes) {
        if (nd.node_id.starts_with("SRC")) {
            continue;
        }

        double avg_flow_m3h = 0.0;
        double max_flow_m3h = 0.0;
        if (node_flows.count(nd.node_id)) {
            const auto& flows = node_flows.at(nd.node_id);
            for (double f : flows) {
                avg_flow_m3h += std::abs(f);
                max_flow_m3h  = std::max(max_flow_m3h, std::abs(f));
            }
            avg_flow_m3h /= static_cast<double>(flows.size());
        }

        const double press_mpa = std::clamp(nd.pressure * METER_TO_MPA, 0.0, 1.6);

        summaries.push_back(hydraulic::FlowPressSummary{
            .device_id  = nd.node_id,
            .avg_flow   = avg_flow_m3h,
            .max_flow   = max_flow_m3h,
            .avg_press  = press_mpa,
            .min_press  = press_mpa,
            .max_press  = press_mpa,
        });
    }

    return summaries;
}

// ============================================================
// 根据 Network 动态生成 EPANET .inp
// ============================================================

void write_inp_from_network(const std::filesystem::path& path,
                            const hydraulic::Network&      net) {
    if (path.has_parent_path()) {
        std::filesystem::create_directories(path.parent_path());
    }

    std::ofstream f(path);
    if (!f.is_open()) {
        throw std::runtime_error(std::format(
            "[EpanetRunner] 无法创建 .inp 文件: {}", path.string()));
    }

    f << "[TITLE]\n";
    f << "WaterNet Network from PostgreSQL\n";
    f << "Auto-generated at runtime\n\n";

    f << "[JUNCTIONS]\n";
    f << ";ID              Elev    Demand\n";
    for (const auto& nd : net.nodes) {
        if (nd.is_reservoir) {
            continue;
        }
        const double demand_cmh = std::max(0.0, nd.demand_m3s * 3600.0);
        const double elev_m     = std::max(0.0, nd.head_m * 0.1);
        f << std::format(" {:<16} {:6.1f} {:8.2f}\n", nd.id, elev_m, demand_cmh);
    }

    f << "\n[RESERVOIRS]\n";
    f << ";ID              Head\n";
    for (const auto& nd : net.nodes) {
        if (!nd.is_reservoir) {
            continue;
        }
        f << std::format(" {:<16} {:6.1f}\n", nd.id, nd.head_m);
    }

    f << "\n[PIPES]\n";
    f << ";ID         Node1     Node2       Length  Diameter  Roughness\n";
    for (const auto& p : net.pipes) {
        f << std::format(
            " {:<11}{:<10}{:<12}{:8.1f}{:10.0f}{:10.2f}\n",
            p.id,
            p.node_start,
            p.node_end,
            p.length_m,
            p.diameter_m * 1000.0,
            p.roughness * 1000.0);
    }

    f << R"(
[TIMES]
 Duration           1:00
 Hydraulic Timestep 0:05
 Pattern Timestep   1:00
 Start ClockTime    0:00 AM

[OPTIONS]
 Units            CMH
 Headloss         D-W
 Specific Gravity 1.0
 Viscosity        1.0
 Trials           200
 Accuracy         0.001

[REPORT]
 Status           Yes
 Summary          Yes
 Page             55

[END]
)";

    f.close();
    println("[EpanetRunner] INFO 已从数据库拓扑生成 .inp: {} (nodes={} pipes={})",
                 path.string(), net.nodes.size(), net.pipes.size());
}

} // namespace waternet::epanet
