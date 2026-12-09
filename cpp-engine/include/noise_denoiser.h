/**
 * @file    noise_denoiser.h
 * @brief   声波噪声降噪模块 —— 接口声明
 *
 * 对 device_noise_data 表中的原始声波采样序列进行预处理：
 *   1. 中值滤波（Median Filter）：消除脉冲尖刺噪声
 *   2. Butterworth 低通滤波（IIR，2阶）：平滑随机高频噪声
 *   3. 能量谱特征提取：计算频段能量比，用于后续管网泄漏判断
 *
 * 算法均使用纯 C++20 标准库实现，无需 FFTW 等外部 DSP 库。
 * 所有函数无副作用（纯函数），线程安全。
 *
 * @author  WaterNet C++ Engine
 * @version 1.0
 */
#pragma once

#include <vector>
#include <span>
#include <cstdint>
#include <string>

namespace waternet::noise {

// ============================================================
// 数据结构
// ============================================================

/**
 * @brief 单条噪声采样记录（与 device_noise_data 表字段对应）
 */
struct NoiseRecord {
    std::string device_id;   ///< 设备 UUID（36字符）
    double      noise_freq;  ///< 采样主频 Hz（20~2000）
    double      noise_db;    ///< 声压级 dB
};

/**
 * @brief 降噪后的特征结果，传递给 EPANET 模型与 ZeroMQ 推送
 */
struct DenoisedFeature {
    std::string device_id;       ///< 设备 UUID
    double      smoothed_db;     ///< 平滑后 dB（Butterworth 输出）
    double      energy_low;      ///< 低频段（20~200 Hz）能量占比 [0,1]
    double      energy_high;     ///< 高频段（200~2000 Hz）能量占比 [0,1]
    bool        spike_detected;  ///< 是否检测到脉冲尖刺（中值滤波异常点）
    double      snr_estimate;    ///< 信噪比估计（dB）
};

// ============================================================
// 公开接口
// ============================================================

/**
 * @brief  对一组原始噪声序列应用中值滤波
 *
 * 滑动窗口长度固定为 5（奇数），边界以镜像填充。
 * 时间复杂度 O(n·k·log k)，空间复杂度 O(k)。
 *
 * @param  samples  原始 dB 序列（至少 1 个元素）
 * @return 与输入等长的中值滤波输出序列
 */
[[nodiscard]]
std::vector<double> median_filter(std::span<const double> samples);

/**
 * @brief  2阶 Butterworth 低通 IIR 滤波
 *
 * 截止频率固定为奈奎斯特频率的 20%（适配 1 Hz 采样时为 0.2 Hz 等效）。
 * 系数由双线性变换离线计算，内嵌为编译期常量，避免运行期求根。
 *
 * @param  samples  经中值滤波后的序列
 * @return 平滑后的 dB 序列
 */
[[nodiscard]]
std::vector<double> butterworth_lowpass(std::span<const double> samples);

/**
 * @brief  从降噪序列中提取能量谱特征
 *
 * 使用 Welch 法近似估计功率谱密度（无 FFT，基于分段方差）。
 * 返回低/高频段能量占比及信噪比估计。
 *
 * @param  raw      原始序列（用于估计噪底）
 * @param  filtered 降噪后序列
 * @param  freq     对应设备主频 Hz
 * @return 特征结构体
 */
[[nodiscard]]
DenoisedFeature extract_features(std::span<const double> raw,
                                  std::span<const double> filtered,
                                  const std::string& device_id,
                                  double freq);

/**
 * @brief  批量降噪入口：对多设备记录一次性完成滤波+特征提取
 *
 * 内部按设备分组，每组独立执行滤波流水线。
 * 若某设备数据量不足（< 3 个采样点），跳过并记录警告。
 *
 * @param  records  从 PostgreSQL 查询的原始噪声记录
 * @return 每设备一条特征结果
 */
[[nodiscard]]
std::vector<DenoisedFeature> denoise_batch(const std::vector<NoiseRecord>& records);

} // namespace waternet::noise
