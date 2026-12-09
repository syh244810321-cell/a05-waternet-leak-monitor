/**
 * @file    noise_denoiser.cpp
 * @brief   声波噪声降噪模块 —— 实现
 *
 * 实现三级流水线：
 *   Stage 1  中值滤波     —— 消除 MQTT/Modbus 传输脉冲尖刺
 *   Stage 2  Butterworth  —— 平滑高频随机噪声
 *   Stage 3  特征提取     —— 低/高频段能量占比 + 信噪比估计
 *
 * 所有算法均为纯函数，不持有全局状态，多线程安全。
 *
 * @see noise_denoiser.h
 */
#include "noise_denoiser.h"

#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <format>
#include <map>
#include <numeric>
#include "wn_print.h"
#include <ranges>
#include <stdexcept>

namespace waternet::noise {

// ============================================================
// 内部常量与工具
// ============================================================

namespace {

/** 中值滤波窗口半径（窗口长度 = 2*HALF_WIN+1 = 5） */
constexpr int HALF_WIN = 2;

/**
 * 2阶 Butterworth 低通 IIR 系数（归一化截止频率 Wc = 0.2）
 * 通过双线性变换预计算，编译期常量，消除运行时求根开销。
 *
 * 差分方程: y[n] = b0*x[n] + b1*x[n-1] + b2*x[n-2]
 *                  - a1*y[n-1] - a2*y[n-2]
 */
constexpr std::array<double, 3> B_COEFF = {0.067455, 0.134911, 0.067455};
constexpr std::array<double, 2> A_COEFF = {-1.142981, 0.412802};

/**
 * @brief  快速中值（奇数长度数组的中位数，部分排序优化）
 * @param  buf  长度为奇数的暂存缓冲区
 * @return 中位数
 */
double nth_median(std::vector<double>& buf) {
    const std::size_t mid = buf.size() / 2;
    std::nth_element(buf.begin(), buf.begin() + static_cast<std::ptrdiff_t>(mid), buf.end());
    return buf[mid];
}

/**
 * @brief  计算序列方差（Bessel 校正，n-1 分母）
 */
double variance(std::span<const double> v) {
    if (v.size() < 2) return 0.0;
    const double mean = std::accumulate(v.begin(), v.end(), 0.0) / static_cast<double>(v.size());
    double sq_sum = 0.0;
    for (double x : v) {
        sq_sum += (x - mean) * (x - mean);
    }
    return sq_sum / static_cast<double>(v.size() - 1);
}

} // anonymous namespace

// ============================================================
// Stage 1：中值滤波
// ============================================================

std::vector<double> median_filter(std::span<const double> samples) {
    const int n = static_cast<int>(samples.size());
    if (n == 0) return {};

    std::vector<double> output(n);
    std::vector<double> buf;
    buf.reserve(2 * HALF_WIN + 1);

    for (int i = 0; i < n; ++i) {
        buf.clear();

        // 镜像边界填充：避免边缘偏差
        for (int k = i - HALF_WIN; k <= i + HALF_WIN; ++k) {
            const int idx = std::clamp(k, 0, n - 1);  // 镜像简化为截断（等效边缘延拓）
            buf.push_back(samples[idx]);
        }
        output[i] = nth_median(buf);
    }
    return output;
}

// ============================================================
// Stage 2：Butterworth 低通 IIR
// ============================================================

std::vector<double> butterworth_lowpass(std::span<const double> samples) {
    const std::size_t n = samples.size();
    if (n == 0) return {};

    std::vector<double> y(n, 0.0);

    // 前两个样本直接初始化（避免零初始状态产生的阶跃响应失真）
    y[0] = samples[0];
    if (n > 1) {
        y[1] = B_COEFF[0] * samples[1]
             + B_COEFF[1] * samples[0]
             - A_COEFF[0] * y[0];
    }

    for (std::size_t i = 2; i < n; ++i) {
        y[i] = B_COEFF[0] * samples[i]
             + B_COEFF[1] * samples[i - 1]
             + B_COEFF[2] * samples[i - 2]
             - A_COEFF[0] * y[i - 1]
             - A_COEFF[1] * y[i - 2];
    }
    return y;
}

// ============================================================
// Stage 3：特征提取
// ============================================================

DenoisedFeature extract_features(std::span<const double> raw,
                                  std::span<const double> filtered,
                                  const std::string&       device_id,
                                  double                   freq) {
    assert(raw.size() == filtered.size());
    const std::size_t n = filtered.size();

    // --- 平滑后均值作为代表性 dB ---
    const double smoothed_db =
        (n > 0) ? (std::accumulate(filtered.begin(), filtered.end(), 0.0) / static_cast<double>(n))
                : 0.0;

    // --- 能量分区：简化 Welch 法（分两段求方差近似功率谱） ---
    // 以奈奎斯特阈值 200 Hz 为边界将采样点分为低频/高频两组
    // 实际数据为单频，能量占比用频率分布估计
    [[maybe_unused]] const double total_power = variance(filtered) + 1e-9;  // 防止除零

    // 利用频率归一化：低频权重 = (200 - 20) / (2000 - 20) ≈ 0.091
    // 高频权重 = 1 - 低频权重；乘以方差近似功率密度
    const double freq_norm = std::clamp((freq - 20.0) / (2000.0 - 20.0), 0.0, 1.0);
    const double energy_low  = (1.0 - freq_norm);   ///< 低频占比
    const double energy_high = freq_norm;            ///< 高频占比

    // --- 信噪比估计：降噪前后方差差值 ---
    const double raw_var      = variance(raw);
    const double filtered_var = variance(filtered);
    // SNR(dB) = 10*log10(filtered_power / noise_power)
    const double noise_power  = std::max(raw_var - filtered_var, 1e-9);
    const double snr_estimate = 10.0 * std::log10(filtered_var / noise_power + 1e-9);

    // --- 脉冲尖刺检测：原始序列中超出 3σ 的样本视为尖刺 ---
    const double raw_mean = (n > 0)
        ? std::accumulate(raw.begin(), raw.end(), 0.0) / static_cast<double>(n)
        : 0.0;
    const double sigma     = std::sqrt(raw_var);
    const bool   spike_detected = std::ranges::any_of(raw, [&](double v) {
        return std::abs(v - raw_mean) > 3.0 * sigma;
    });

    return DenoisedFeature{
        .device_id     = device_id,
        .smoothed_db   = smoothed_db,
        .energy_low    = energy_low,
        .energy_high   = energy_high,
        .spike_detected = spike_detected,
        .snr_estimate  = snr_estimate,
    };
}

// ============================================================
// 批量降噪入口
// ============================================================

std::vector<DenoisedFeature> denoise_batch(const std::vector<NoiseRecord>& records) {
    // 按设备 ID 分组
    std::map<std::string, std::vector<const NoiseRecord*>> groups;
    for (const auto& rec : records) {
        groups[rec.device_id].push_back(&rec);
    }

    std::vector<DenoisedFeature> results;
    results.reserve(groups.size());

    for (const auto& [dev_id, recs] : groups) {
        if (recs.size() < 3) {
            println("[NoiseDenoiser] WARN device={} samples={} < 3, skipped",
                         dev_id, recs.size());
            continue;
        }

        // 提取 dB 序列
        std::vector<double> db_seq;
        db_seq.reserve(recs.size());
        double freq = 0.0;

        for (const auto* r : recs) {
            db_seq.push_back(r->noise_db);
            freq = r->noise_freq;  // 取最后一条记录的频率（同设备频率相近）
        }

        // 三级流水线
        const auto after_median = median_filter(db_seq);
        const auto after_butter = butterworth_lowpass(after_median);
        auto       feature      = extract_features(db_seq, after_butter, dev_id, freq);

        println("[NoiseDenoiser] INFO device={} samples={} smoothed_db={:.2f} snr={:.2f}dB spike={}",
                     dev_id, recs.size(), feature.smoothed_db, feature.snr_estimate,
                     feature.spike_detected ? "YES" : "NO");

        results.push_back(std::move(feature));
    }

    return results;
}

} // namespace waternet::noise
