<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <view class="nav">
      <view class="nav-btn" hover-class="press" :hover-stay-time="60" @click="back"><text class="fas fa-chevron-left"></text></view>
      <text class="nav-title">关于系统</text>
      <view class="nav-btn"></view>
    </view>

    <view class="brand">
      <view class="logo" aria-hidden="true">
        <view class="bar b1"></view>
        <view class="bar b2"></view>
        <view class="bar b3"></view>
      </view>
      <text class="app-name">智慧供水管网管理系统</text>
      <text class="app-sub">智慧供水管网管理系统</text>
      <text class="app-ver">移动端 · v1.0.0</text>
    </view>

    <view class="card">
      <text class="cap">运行信息</text>
      <view class="row">
        <text class="k">版本号</text>
        <text class="v">v1.0.0 (build 100)</text>
      </view>
      <view class="row">
        <text class="k">后端地址</text>
        <view class="v-wrap">
          <text class="v mono">{{ baseUrl }}</text>
          <text class="copy" hover-class="press" :hover-stay-time="50" @click="copy"><text class="fas fa-copy"></text></text>
        </view>
      </view>
      <view class="row">
        <text class="k">数据来源</text>
        <text class="v">/api/gis/overview · /api/iot/*</text>
      </view>
      <view class="row">
        <text class="k">数据库</text>
        <text class="v">PostgreSQL · 与 Web 端同一库</text>
      </view>
      <view class="row last">
        <text class="k">运行环境</text>
        <text class="v">{{ platform }}</text>
      </view>
    </view>

    <text class="tip">后端地址若需调整，请到「登录页 → 服务器地址」修改并测试连接（退出登录即可回到登录页）。</text>

    <view class="card">
      <text class="cap">功能模块</text>
      <view class="feat"><text class="fi fas fa-map-marked-alt"></text><text class="ft">管网一张图 · 实时点线叠加</text></view>
      <view class="feat"><text class="fi fas fa-chart-line"></text><text class="ft">实时流量压力时序曲线</text></view>
      <view class="feat"><text class="fi fas fa-tint"></text><text class="ft">DMA 分区漏损与产销差分析</text></view>
      <view class="feat"><text class="fi fas fa-tools"></text><text class="ft">抢修工单与应急调度</text></view>
      <view class="feat last"><text class="fi fas fa-user-shield"></text><text class="ft">用户 / 角色 / 日志 系统管理</text></view>
    </view>

    <view class="foot">
      <text class="foot-1">《智慧供水管网管理系统》</text>
      <text class="foot-2">移动端 · v1.0.0</text>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 24) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { apiBase } from '@/common/api.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
// 当前生效地址（可能来自登录页的运行时设置，非打包默认值）
const baseUrl = ref(apiBase())
const platform = ref('—')

onMounted(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
    platform.value = (info.platform || 'app') + ' · ' + (info.system || '')
  } catch (e) { /* ignore */ }
  baseUrl.value = apiBase()
})

function back() { uni.navigateBack() }

function copy() {
  uni.setClipboardData({
    data: baseUrl.value,
    success: () => uni.showToast({ title: '后端地址已复制', icon: 'none' }),
  })
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .6; }
.nav { display: flex; align-items: center; justify-content: space-between; padding: 16rpx 0 8rpx; }
.nav-btn { width: 64rpx; height: 64rpx; display: flex; align-items: center; justify-content: center; border-radius: 20rpx; color: $ink; font-size: 32rpx; }
.nav-title { font-size: 34rpx; font-weight: 800; color: $ink; }

.brand { text-align: center; padding: 32rpx 0 44rpx; }
.logo { width: 116rpx; height: 116rpx; border-radius: 34rpx; background: linear-gradient(145deg, #E4572E, #C13B17); box-shadow: 0 20rpx 48rpx -16rpx rgba(201,68,31,.55); display: flex; align-items: flex-end; justify-content: center; padding: 26rpx 22rpx; gap: 10rpx; margin: 0 auto 28rpx; }
.logo .bar { width: 14rpx; background: #fff; border-radius: 5rpx; }
.logo .b1 { height: 26rpx; }
.logo .b2 { height: 46rpx; }
.logo .b3 { height: 66rpx; }
.app-name { display: block; font-size: 38rpx; font-weight: 800; color: $ink; }
.app-sub { display: block; font-size: 24rpx; color: $ink-2; margin-top: 4rpx; }
.app-ver { display: block; margin-top: 10rpx; font-size: 24rpx; color: $ink-3; }

.card { background: $surface; border-radius: 28rpx; padding: 28rpx 30rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 22rpx; }
.cap { display: block; font-size: 22rpx; font-weight: 700; color: $ink-3; margin-bottom: 12rpx; }
.row { display: flex; align-items: center; justify-content: space-between; padding: 22rpx 0; border-bottom: 1rpx solid $border; gap: 20rpx; }
.row.last { border-bottom: none; }
.k { font-size: 26rpx; color: $ink-2; flex: none; }
.v-wrap { display: flex; align-items: center; gap: 14rpx; min-width: 0; }
.v { font-size: 25rpx; color: $ink; font-weight: 600; text-align: right; word-break: break-all; }
.mono { font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace; font-size: 23rpx; color: $brand-primary-deep; }
.copy { color: $brand-primary; font-size: 28rpx; padding: 6rpx; }

.feat { display: flex; align-items: center; gap: 20rpx; padding: 20rpx 0; border-bottom: 1rpx solid $border; }
.feat.last { border-bottom: none; }
.fi { width: 56rpx; height: 56rpx; border-radius: 16rpx; background: $brand-primary-soft; color: $brand-primary; display: flex; align-items: center; justify-content: center; font-size: 26rpx; flex: none; }
.ft { font-size: 26rpx; color: $ink; font-weight: 600; }

.foot { text-align: center; padding: 20rpx 10rpx 10rpx; }
.foot-1 { display: block; font-size: 23rpx; color: $ink-2; line-height: 1.6; }
.foot-2 { display: block; margin-top: 8rpx; font-size: 22rpx; color: $ink-3; }
.tip { display: block; font-size: 22rpx; color: $ink-3; line-height: 1.6; padding: 4rpx 6rpx 16rpx; }
.bottom-safe { width: 100%; }
</style>
