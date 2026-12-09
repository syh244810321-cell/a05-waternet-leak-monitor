<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <view class="nav">
      <view class="nav-btn" hover-class="press" :hover-stay-time="60" @click="back"><text class="fas fa-chevron-left"></text></view>
      <text class="nav-title">登录日志</text>
      <view class="nav-btn" hover-class="press" :hover-stay-time="60" @click="load"><text class="fas fa-sync-alt" :class="{ spin: loading }"></text></view>
    </view>

    <view class="stat-row">
      <view class="stat"><text class="stat-n">{{ logs.length }}</text><text class="stat-t">最近记录</text></view>
      <view class="stat"><text class="stat-n ok">{{ okCount }}</text><text class="stat-t">成功</text></view>
      <view class="stat"><text class="stat-n err">{{ logs.length - okCount }}</text><text class="stat-t">失败</text></view>
    </view>

    <view v-if="loading" class="empty">加载中…</view>
    <view v-else-if="!logs.length" class="empty">暂无登录记录</view>

    <view v-else class="list">
      <view v-for="l in logs" :key="l.logId" class="log-card" :class="{ fail: l.success === false }">
        <view class="l-bar" :class="l.success === false ? 'bar-fail' : 'bar-ok'"></view>
        <view class="l-main">
          <view class="l-line1">
            <text class="l-user">{{ l.userName || ('用户#' + (l.userId ?? '?')) }}</text>
            <text class="l-badge" :class="l.success === false ? 'badge-fail' : 'badge-ok'">{{ l.success === false ? '失败' : '成功' }}</text>
          </view>
          <view class="l-line2">
            <text class="l-ip"><text class="fas fa-globe-asia l-ic"></text>{{ l.loginIp || '未知 IP' }}</text>
            <text class="l-time">{{ fmtTime(l.loginTime) }}</text>
          </view>
          <view v-if="l.success === false && l.failReason" class="l-reason">原因：{{ l.failReason }}</view>
        </view>
      </view>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 24) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { fetchLoginLogs } from '@/common/api.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
const loading = ref(false)
const logs = ref([])

const okCount = computed(() => logs.value.filter(l => l.success !== false).length)

onMounted(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }
  load()
})

function back() { uni.navigateBack() }

async function load() {
  if (loading.value) return
  loading.value = true
  try {
    const list = await fetchLoginLogs(50)
    logs.value = Array.isArray(list) ? list : []
  } catch (e) {
    uni.showToast({ title: e.message || '加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

function p2(n) { return String(n).padStart(2, '0') }
function fmtTime(t) {
  if (!t) return '—'
  if (Array.isArray(t)) {
    const [y, mo, d, h, mi, s] = t
    return `${y}-${p2(mo)}-${p2(d)} ${p2(h)}:${p2(mi)}:${p2(s || 0)}`
  }
  return String(t).replace('T', ' ').slice(0, 19)
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .6; }
.nav { display: flex; align-items: center; justify-content: space-between; padding: 16rpx 0 8rpx; }
.nav-btn { width: 64rpx; height: 64rpx; display: flex; align-items: center; justify-content: center; border-radius: 20rpx; color: $ink; font-size: 30rpx; }
.nav-title { font-size: 34rpx; font-weight: 800; color: $ink; }
.spin { animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.stat-row { display: flex; gap: 18rpx; margin: 8rpx 0 26rpx; }
.stat { flex: 1; background: $surface; border-radius: 24rpx; padding: 24rpx 0; text-align: center; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); }
.stat-n { display: block; font-size: 40rpx; font-weight: 800; color: $ink; }
.stat-n.ok { color: $success; }
.stat-n.err { color: $error; }
.stat-t { display: block; margin-top: 4rpx; font-size: 22rpx; color: $ink-3; }

.empty { text-align: center; color: $ink-3; font-size: 26rpx; padding: 120rpx 0; }

.list { display: flex; flex-direction: column; gap: 16rpx; }
.log-card { position: relative; display: flex; background: $surface; border-radius: 26rpx; padding: 24rpx 26rpx 24rpx 34rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); overflow: hidden; }
.l-bar { position: absolute; left: 0; top: 0; bottom: 0; width: 8rpx; }
.bar-ok { background: $success; }
.bar-fail { background: $error; }
.l-main { flex: 1; min-width: 0; }
.l-line1 { display: flex; align-items: center; gap: 14rpx; }
.l-user { font-size: 29rpx; font-weight: 700; color: $ink; }
.l-badge { font-size: 20rpx; padding: 3rpx 14rpx; border-radius: 12rpx; }
.badge-ok { color: $success; background: $success-soft; }
.badge-fail { color: $error; background: $error-soft; }
.l-line2 { display: flex; align-items: center; justify-content: space-between; margin-top: 12rpx; }
.l-ip { font-size: 24rpx; color: $ink-3; }
.l-ic { font-size: 22rpx; margin-right: 8rpx; }
.l-time { font-size: 23rpx; color: $ink-3; font-variant-numeric: tabular-nums; }
.l-reason { margin-top: 12rpx; font-size: 23rpx; color: $error; background: $error-soft; padding: 12rpx 18rpx; border-radius: 14rpx; }
.bottom-safe { width: 100%; }
</style>
