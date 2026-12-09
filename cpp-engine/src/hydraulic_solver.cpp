/**
 * @file    hydraulic_solver.cpp
 * @brief   管网水力平差模块 —— 实现
 *
 * 算法核心：Hardy-Cross 环路修正法
 *   迭代公式：ΔQ = -ΣhL / (n·Σ|hL/Q|)
 *   其中 n=2（Darcy-Weisbach），hL = 管段水头损失，Q = 管段流量
 *
 * 物理常量：
 *   ρ（水密度）= 1000 kg/m³
 *   g（重力加速度）= 9.81 m/s²
 *   ν（水运动粘度，20°C）= 1.004e-6 m²/s
 *
 * @see hydraulic_solver.h
 */
#include "hydraulic_solver.h"

#include <algorithm>
#include <cmath>
#include <format>
#include <numbers>
#include <numeric>
#include "wn_print.h"
#include <ranges>
#include <stdexcept>
#include <unordered_map>

namespace waternet::hydraulic {

// ============================================================
// 物理常量
// ============================================================

namespace {

constexpr double GRAVITY        = 9.81;     ///< m/s²
constexpr double KINEMATIC_VISC = 1.004e-6; ///< m²/s（20°C 淡水）
constexpr double RHO            = 1000.0;   ///< kg/m³
constexpr double PA_PER_MPA     = 1.0e6;    ///< Pa/MPa
constexpr double M3S_TO_M3H     = 3600.0;   ///< 单位换算

} // anonymous namespace

// ============================================================
// Swamee-Jain 显式近似求 Darcy 摩擦因数
// ============================================================

double friction_factor(double reynolds, double roughness, double diameter_m) {
    // 层流区（Re < 2300）：f = 64/Re
    if (reynolds < 2300.0) {
        return 64.0 / std::max(reynolds, 1.0);
    }

    const double rel_rough = roughness / diameter_m;  // 相对粗糙度 ε/D

    // Swamee-Jain 显式公式（过渡区 + 完全湍流区）
    // f = 0.25 / [log10(ε/(3.7D) + 5.74/Re^0.9)]²
    const double term1 = rel_rough / 3.7;
    const double term2 = 5.74 / std::pow(reynolds, 0.9);
    const double denom = std::log10(term1 + term2);
    return 0.25 / (denom * denom);
}

// ============================================================
// 单管段 Darcy-Weisbach 水头损失
// ============================================================

double head_loss(const Pipe& pipe) {
    if (std::abs(pipe.flow_m3s) < 1e-12) return 0.0;

    const double area     = std::numbers::pi * (pipe.diameter_m * pipe.diameter_m) / 4.0;
    const double velocity = pipe.flow_m3s / area;             // m/s（带符号）
    const double re       = std::abs(velocity) * pipe.diameter_m / KINEMATIC_VISC;
    const double f        = friction_factor(re, pipe.roughness, pipe.diameter_m);

    // h_f = f * (L/D) * V²/(2g)，符号与流向一致
    const double hf_magnitude = f * (pipe.length_m / pipe.diameter_m)
                               * (velocity * velocity) / (2.0 * GRAVITY);

    // 用 std::copysign 保证符号与流量方向一致
    return std::copysign(hf_magnitude, pipe.flow_m3s);
}

// ============================================================
// Hardy-Cross 迭代平差
// ============================================================

BalancedResult hardy_cross(Network net, double tol, int max_iter) {
    // 建立管段 ID → 索引的快速查找表
    std::unordered_map<std::string, std::size_t> pipe_idx;
    pipe_idx.reserve(net.pipes.size());
    for (std::size_t i = 0; i < net.pipes.size(); ++i) {
        pipe_idx[net.pipes[i].id] = i;
    }

    double max_correction = 0.0;
    int    iter           = 0;

    for (; iter < max_iter; ++iter) {
        max_correction = 0.0;

        for (const auto& loop : net.loops) {
            double sum_hL    = 0.0;  // Σ hL（带符号）
            double sum_denom = 0.0;  // Σ |hL/Q|（用于修正量分母）

            for (const auto& pid : loop) {
                auto it = pipe_idx.find(pid);
                if (it == pipe_idx.end()) {
                    throw std::runtime_error(std::format(
                        "[HydraulicSolver] 环路中未知管段 ID: {}", pid));
                }
                Pipe& p  = net.pipes[it->second];
                double h = head_loss(p);
                sum_hL += h;
                // 分母项：n=2 对应 Darcy-Weisbach，|hL/Q| = |2h/Q|
                if (std::abs(p.flow_m3s) > 1e-12) {
                    sum_denom += 2.0 * std::abs(h / p.flow_m3s);
                }
            }

            if (sum_denom < 1e-12) continue;  // 该环路流量近似零，跳过

            const double delta_q = -sum_hL / sum_denom;
            max_correction = std::max(max_correction, std::abs(delta_q));

            // 将修正量叠加到环路内所有管段
            for (const auto& pid : loop) {
                net.pipes[pipe_idx[pid]].flow_m3s += delta_q;
            }
        }

        if (max_correction < tol) {
            ++iter;  // 计入最后一次迭代
            break;
        }
    }

    const bool converged = (max_correction < tol);
    if (!converged) {
        println("[HydraulicSolver] WARN 未收敛: iter={} max_correction={:.6f} m³/s",
                     iter, max_correction);
    } else {
        println("[HydraulicSolver] INFO 收敛完成: iter={} max_correction={:.6e} m³/s",
                     iter, max_correction);
    }

    // --- 节点水头计算（基于平差后流量与管段水头损失） ---
    // 以第一个水源节点作为基准水头（默认 30 m）
    std::unordered_map<std::string, double> node_head;
    for (const auto& n : net.nodes) {
        if (n.is_reservoir) {
            node_head[n.id] = n.head_m;
        }
    }

    // 若无预设水头节点，设定第一个节点水头为 30 m
    if (node_head.empty() && !net.nodes.empty()) {
        node_head[net.nodes[0].id] = 30.0;
    }

    // 逐管段传播水头（BFS 风格，仅做近似；精确求解需构造线性方程组）
    bool changed = true;
    for (int sweep = 0; sweep < static_cast<int>(net.pipes.size()) && changed; ++sweep) {
        changed = false;
        for (const auto& p : net.pipes) {
            double hf = head_loss(p);
            if (node_head.contains(p.node_start) && !node_head.contains(p.node_end)) {
                node_head[p.node_end] = node_head[p.node_start] - hf;
                changed = true;
            } else if (node_head.contains(p.node_end) && !node_head.contains(p.node_start)) {
                node_head[p.node_start] = node_head[p.node_end] + hf;
                changed = true;
            }
        }
    }

    // 将水头写回节点列表
    std::vector<Node> result_nodes = net.nodes;
    for (auto& nd : result_nodes) {
        if (auto it = node_head.find(nd.id); it != node_head.end()) {
            nd.head_m = it->second;
        }
    }

    return BalancedResult{
        .balanced_pipes  = std::move(net.pipes),
        .balanced_nodes  = std::move(result_nodes),
        .iterations      = iter,
        .max_correction  = max_correction,
        .converged       = converged,
    };
}

// ============================================================
// 平差结果 → ZeroMQ 推送摘要
// ============================================================

std::vector<FlowPressSummary> to_flow_press_summary(const BalancedResult& result,
                                                     const std::vector<Node>& nodes) {
    // 构造节点水头查找表
    std::unordered_map<std::string, double> head_map;
    head_map.reserve(nodes.size());
    for (const auto& nd : result.balanced_nodes) {
        head_map[nd.id] = nd.head_m;
    }

    // 按起始节点汇总管段流量（一个节点可能连接多条管段）
    std::unordered_map<std::string, std::vector<double>> node_flows;
    for (const auto& p : result.balanced_pipes) {
        const double flow_m3h = p.flow_m3s * M3S_TO_M3H;  // 转换为 m³/h
        node_flows[p.node_start].push_back(flow_m3h);
        node_flows[p.node_end].push_back(-flow_m3h);       // 流入取反
    }

    std::vector<FlowPressSummary> summaries;
    summaries.reserve(nodes.size());

    for (const auto& nd : nodes) {
        if (nd.is_reservoir) continue;  // 水源节点不推送

        const double head_m = head_map.count(nd.id) ? head_map.at(nd.id) : 0.0;
        // 水头（m）→ 压力（MPa）：P = ρ·g·h / 1e6
        const double press_mpa = RHO * GRAVITY * head_m / PA_PER_MPA;

        // 汇总该节点相关管段流量
        double avg_flow = 0.0, max_flow = 0.0;
        if (node_flows.count(nd.id)) {
            const auto& flows = node_flows.at(nd.id);
            avg_flow = std::accumulate(flows.begin(), flows.end(), 0.0)
                       / static_cast<double>(flows.size());
            max_flow = *std::ranges::max_element(flows);
        }
        avg_flow = std::abs(avg_flow);
        max_flow = std::abs(max_flow);

        // 压力以节点水头为准（单节点只有一个压力值，min=max=avg）
        const double press_clamped = std::clamp(press_mpa, 0.0, 1.6);

        summaries.push_back(FlowPressSummary{
            .device_id  = nd.id,
            .avg_flow   = avg_flow,
            .max_flow   = max_flow,
            .avg_press  = press_clamped,
            .min_press  = press_clamped,
            .max_press  = press_clamped,
        });
    }

    return summaries;
}

// ============================================================
// 演示用三环管网（单机场景 fallback）
// ============================================================

Network build_demo_network() {
    // 三个 DMA 分区各一个环路，每环 4 条管段，共 1 个水源节点 + 6 个用水节点
    std::vector<Node> nodes = {
        {"SRC-01", -0.050, 35.0, true},   // 水源节点（固定水头 35 m）
        {"DC01-IN",  0.008, 0.0, false},
        {"DC01-PA",  0.006, 0.0, false},
        {"DC02-IN",  0.007, 0.0, false},
        {"DC02-PA",  0.005, 0.0, false},
        {"DC03-IN",  0.009, 0.0, false},
        {"DC03-PA",  0.015, 0.0, false},
    };

    // 管段：length_m / diameter_m / roughness / 初始流量假设（m³/s）
    std::vector<Pipe> pipes = {
        {"P-S-1",  "SRC-01",  "DC01-IN", 500.0, 0.20, 0.00026,  0.020},
        {"P-1-2",  "DC01-IN", "DC01-PA", 300.0, 0.15, 0.00026,  0.010},
        {"P-2-3",  "DC01-PA", "DC02-IN", 400.0, 0.15, 0.00026,  0.008},
        {"P-3-4",  "DC02-IN", "DC02-PA", 350.0, 0.12, 0.00026,  0.007},
        {"P-4-5",  "DC02-PA", "DC03-IN", 450.0, 0.12, 0.00026,  0.012},
        {"P-5-6",  "DC03-IN", "DC03-PA", 280.0, 0.10, 0.00026,  0.009},
        {"P-6-1",  "DC03-PA", "DC01-IN", 600.0, 0.20, 0.00026, -0.005},
        {"P-2-4",  "DC01-PA", "DC02-PA", 320.0, 0.10, 0.00026,  0.003},
        {"P-4-6",  "DC02-PA", "DC03-PA", 380.0, 0.10, 0.00026,  0.004},
    };

    // 三个环路（管段 ID 顺时针排列）
    std::vector<std::vector<std::string>> loops = {
        {"P-1-2", "P-2-3", "P-2-4"},   // 环路 A（DC01-DC02）
        {"P-3-4", "P-4-5", "P-4-6"},   // 环路 B（DC02-DC03）
        {"P-5-6", "P-6-1", "P-2-4"},   // 环路 C（DC03-DC01）
    };

    return Network{
        .nodes = std::move(nodes),
        .pipes = std::move(pipes),
        .loops = std::move(loops),
    };
}

} // namespace waternet::hydraulic
