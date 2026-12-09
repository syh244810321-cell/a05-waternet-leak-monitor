/**
 * @file    epanet_runner.h
 * @brief   EPANET 水力模型调用模块 —— 接口声明
 *
 * 封装对 EPANET Toolkit（epanet2.h）的 C 接口调用，提供 C++20 风格的
 * RAII 包装器，实现：
 *   1. 动态加载 epanet2.dll / libepanet2.so（运行时可选，避免硬依赖）
 *   2. 读取 .inp 网络文件，执行全时段水力仿真
 *   3. 将仿真结果（节点压力、管段流量）提取为标准结构体
 *   4. 当 EPANET 库不可用时，回退到 Hardy-Cross 平差结果（Fallback 模式）
 *
 * @note  EPANET 2.2 Toolkit 头文件（epanet2.h）需放置于 epanet/ 子目录。
 *        本模块采用 RAII 管理 EN_Project 句柄，析构时自动调用 EN_close()。
 *
 * @author  WaterNet C++ Engine
 * @version 1.0
 */
#pragma once

#include "hydraulic_solver.h"

#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace waternet::epanet {

// ============================================================
// 数据结构
// ============================================================

/**
 * @brief EPANET 仿真配置
 */
struct EpanetConfig {
    std::filesystem::path inp_file;      ///< .inp 网络文件路径
    std::filesystem::path rpt_file;      ///< 报告文件路径（可为临时路径）
    std::filesystem::path out_file;      ///< 二进制输出文件路径（可为临时路径）
    int                   duration_sec;  ///< 仿真时长（秒），默认 3600（1小时）
    int                   hyd_step_sec;  ///< 水力时间步长（秒），默认 300（5分钟）
};

/**
 * @brief 单时刻节点仿真结果
 */
struct NodeResult {
    std::string node_id;    ///< EPANET 节点 ID（对应 device_id 前缀）
    double      pressure;   ///< 压力（m）
    double      head;       ///< 水头（m）
    double      demand;     ///< 需水量（m³/s）
};

/**
 * @brief 单时刻管段仿真结果
 */
struct LinkResult {
    std::string link_id;    ///< EPANET 管段 ID
    std::string node_start; ///< 起始节点 ID
    std::string node_end;   ///< 终止节点 ID
    double      flow;       ///< 流量（m³/s）
    double      velocity;   ///< 流速（m/s）
    double      headloss;   ///< 水头损失（m）
};

/**
 * @brief EPANET 全时段仿真结果（取最后一个水力时步的稳态值）
 */
struct SimulationResult {
    std::vector<NodeResult> nodes;
    std::vector<LinkResult> links;
    bool                    from_epanet;  ///< true=EPANET仿真, false=Hardy-Cross回退
    std::string             message;      ///< 状态信息或错误描述
};

// ============================================================
// RAII 包装器
// ============================================================

/**
 * @brief  EPANET Toolkit RAII 句柄包装
 *
 * 构造时调用 EN_createproject()，析构时调用 EN_deleteproject()。
 * 移动语义有效，禁止拷贝（句柄不可共享）。
 *
 * 当 EPANET 库未安装时，构造函数抛出 std::runtime_error，
 * 调用方应捕获并切换至 Hardy-Cross Fallback。
 */
class EpanetProject {
public:
    /**
     * @brief 构造 EPANET 项目句柄
     * @throws std::runtime_error 当 EN 初始化失败时
     */
    explicit EpanetProject();

    ~EpanetProject();

    // 禁止拷贝，允许移动
    EpanetProject(const EpanetProject&)            = delete;
    EpanetProject& operator=(const EpanetProject&) = delete;
    EpanetProject(EpanetProject&&)                 noexcept;
    EpanetProject& operator=(EpanetProject&&)      noexcept;

    /**
     * @brief 加载 .inp 文件
     * @throws std::runtime_error 当文件不存在或格式错误时
     */
    void open(const EpanetConfig& cfg);

    /**
     * @brief  执行完整水力仿真，返回最终时刻结果
     * @throws std::runtime_error 当 EN 计算出错时
     */
    [[nodiscard]]
    SimulationResult run_hydraulics();

    /**
     * @brief 关闭当前项目（析构时自动调用，可手动提前释放）
     */
    void close() noexcept;

    /** @return 项目句柄是否有效 */
    [[nodiscard]] bool is_open() const noexcept;

private:
    struct Impl;
    Impl* impl_ = nullptr;  ///< 指向 PIMPL 实现，隐藏 epanet2.h 头文件依赖
};

// ============================================================
// 公开接口
// ============================================================

/**
 * @brief  自动化 EPANET 仿真入口（含 Fallback 策略）
 *
 * 执行顺序：
 *   1. 尝试打开 .inp 文件并运行 EPANET 仿真
 *   2. 若 EPANET 不可用或文件缺失，回退到 Hardy-Cross 平差
 *   3. 将结果统一转换为 SimulationResult 格式
 *
 * @param  cfg      EPANET 配置（若 inp_file 为空，直接走 Fallback）
 * @param  network  Hardy-Cross 平差结果（Fallback 时使用）
 * @return 仿真结果，from_epanet 字段标识数据来源
 */
[[nodiscard]]
SimulationResult run_simulation(const EpanetConfig& cfg,
                                 const hydraulic::Network& network);

/**
 * @brief  从 SimulationResult 提取 ZeroMQ 推送摘要
 *
 * 将 EPANET NodeResult 的压力（m）转换为 MPa，
 * 并与 hydraulic::FlowPressSummary 格式对齐。
 *
 * @param  result  EPANET 或 Fallback 仿真结果
 * @return 每节点一条推送摘要
 */
[[nodiscard]]
std::vector<hydraulic::FlowPressSummary> extract_summary(const SimulationResult& result);

/**
 * @brief  根据数据库加载的 Network 动态生成 EPANET .inp 文件
 *
 * 节点需水量、水源水头、管段几何均来自 {@link hydraulic::Network}，
 * 不再写入硬编码演示管网。
 *
 * @param  path  目标文件路径
 * @param  net   从 PostgreSQL 构造的管网
 */
void write_inp_from_network(const std::filesystem::path& path,
                            const hydraulic::Network&  net);

} // namespace waternet::epanet
