/**
 * @file    hydraulic_solver.h
 * @brief   管网水力平差模块 —— 接口声明
 *
 * 实现基于哈代-克罗斯（Hardy-Cross）迭代法的环状管网水力平差：
 *   - 支持多环路串联管网
 *   - 摩阻损失采用 Darcy-Weisbach 公式（结合 Colebrook-White 方程求摩擦因数）
 *   - 迭代收敛判定：环路流量修正量绝对值之和 < ε（默认 1e-4 m³/s）
 *   - 最大迭代次数限制（默认 200 次）防止发散
 *
 * 平差结果可直接作为 EPANET 初始边界条件，也可经 ZeroMQ 推送 Java 后端。
 *
 * @note  本模块为纯数值计算，无 I/O 副作用，线程安全。
 *
 * @author  WaterNet C++ Engine
 * @version 1.0
 */
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace waternet::hydraulic {

// ============================================================
// 数据结构
// ============================================================

/**
 * @brief 管段定义（拓扑 + 物理参数）
 *
 * 对应 pipe_topology 表中一条边，以及 pipe_device 表中的管径/糙率字段。
 */
struct Pipe {
    std::string id;          ///< 管段 ID（可复用 pipe_topology 主键）
    std::string node_start;  ///< 起始节点 device_id
    std::string node_end;    ///< 终止节点 device_id
    double      length_m;    ///< 管长（m）
    double      diameter_m;  ///< 管内径（m），典型值 0.05~1.0
    double      roughness;   ///< Colebrook 绝对粗糙度（m），铸铁管 ≈ 0.00026
    double      flow_m3s;    ///< 初始流量假设（m³/s），正值=正向，负值=反向
};

/**
 * @brief 节点定义（需水量）
 */
struct Node {
    std::string id;           ///< 节点 device_id
    double      demand_m3s;   ///< 需水量（m³/s），水源节点为负（供水）
    double      head_m;       ///< 水头（m），平差后填充；固定水头节点须预设
    bool        is_reservoir; ///< true = 固定水头水源节点（不参与平差迭代）
};

/**
 * @brief 管网拓扑（节点集 + 管段集 + 环路定义）
 *
 * 环路由外部按顺时针方向给出管段 ID 序列；逆时针管段流量取负号。
 * 实际项目中可从 pipe_topology 表解析生成。
 */
struct Network {
    std::vector<Node>                       nodes;
    std::vector<Pipe>                       pipes;
    std::vector<std::vector<std::string>>   loops;   ///< 每个环路包含的管段 ID（有序，顺时针）
};

/**
 * @brief 水力平差结果
 */
struct BalancedResult {
    std::vector<Pipe> balanced_pipes;   ///< 平差后各管段流量（m³/s）
    std::vector<Node> balanced_nodes;   ///< 平差后各节点水头（m）
    int               iterations;       ///< 实际迭代次数
    double            max_correction;   ///< 最终最大修正量（m³/s）
    bool              converged;        ///< 是否收敛
};

/**
 * @brief 用于 ZeroMQ 推送的聚合结果（摘要）
 */
struct FlowPressSummary {
    std::string device_id;    ///< 对应 pipe_device.device_id
    double      avg_flow;     ///< 平差后平均流量（m³/h，转换自 m³/s）
    double      max_flow;     ///< 最大流量（m³/h）
    double      avg_press;    ///< 平均压头折算压力（MPa）
    double      min_press;    ///< 最小压力（MPa）
    double      max_press;    ///< 最大压力（MPa）
};

// ============================================================
// 公开接口
// ============================================================

/**
 * @brief  使用 Colebrook-White 隐式方程（Swamee-Jain 显式近似）求 Darcy 摩擦因数
 *
 * Swamee-Jain 公式：f = 0.25 / [log10(ε/(3.7D) + 5.74/Re^0.9)]²
 * 相对误差 < 3%（Re ∈ [5000, 1e8]，ε/D ∈ [1e-6, 1e-2]）。
 *
 * @param  reynolds    雷诺数
 * @param  roughness   绝对粗糙度（m）
 * @param  diameter_m  管内径（m）
 * @return Darcy-Weisbach 摩擦因数
 */
[[nodiscard]]
double friction_factor(double reynolds, double roughness, double diameter_m);

/**
 * @brief  计算单管段沿程水头损失（Darcy-Weisbach，m）
 *
 * h_f = f * (L/D) * (V²/2g)
 *
 * @param  pipe  管段参数
 * @return 水头损失（m），符号与流向一致（正=顺流损失）
 */
[[nodiscard]]
double head_loss(const Pipe& pipe);

/**
 * @brief  Hardy-Cross 迭代法进行水力平差
 *
 * @param  net      管网拓扑（含初始流量假设）
 * @param  tol      收敛容差（m³/s），默认 1e-4
 * @param  max_iter 最大迭代次数，默认 200
 * @return 平差结果；若超过最大迭代次数则 converged=false
 */
[[nodiscard]]
BalancedResult hardy_cross(Network net,
                           double  tol      = 1e-4,
                           int     max_iter = 200);

/**
 * @brief  将平差结果转换为 ZeroMQ 推送摘要（按节点设备汇总）
 *
 * 水头（m）→ 压力（MPa）转换：P = ρ·g·h / 1e6，ρ=1000 kg/m³，g=9.81 m/s²
 *
 * @param  result  hardy_cross 输出
 * @param  nodes   节点列表（用于水头→压力转换）
 * @return 每节点对应一条 FlowPressSummary
 */
[[nodiscard]]
std::vector<FlowPressSummary> to_flow_press_summary(const BalancedResult& result,
                                                     const std::vector<Node>& nodes);

/**
 * @brief  构造演示用三环管网（供单机演示场景使用）
 *
 * 当无法从 PostgreSQL 获取真实拓扑时，使用此方法生成固定结构的仿真管网，
 * 保证系统在数据缺失时仍能完整运行。
 *
 * @return 预配置的三环管网（3 个 DMA 分区，各 6 条管段）
 */
[[nodiscard]]
Network build_demo_network();

} // namespace waternet::hydraulic
