<template>
  <view class="page">
    <view class="substat">
      <text class="sub-n">{{ items.length }}</text>
      <text class="sub-t">条实时告警 · {{ leakCount }} 漏点 · {{ devCount }} 设备异常</text>
    </view>
    <text class="sub-time" v-if="collectTime">数据采集时间 {{ fmtTime(collectTime) }}</text>

    <view class="seg">
      <view class="seg-item" v-for="s in segs" :key="s.key" :class="{ on: filter === s.key }" @click="setFilter(s.key)">
        <text>{{ s.label }}</text>
      </view>
    </view>

    <view class="alarm" v-for="a in filtered" :key="a.id" hover-class="press" :hover-stay-time="60" @click="onAlarm(a)">
      <view class="alarm-p" :style="{ background: bg(a.type), color: fg(a.type) }">
        <text class="fas" :class="icon(a.type)"></text>
      </view>
      <view class="alarm-m">
        <text class="alarm-title">{{ a.title }}</text>
        <text class="alarm-desc">{{ a.desc }}</text>
      </view>
      <view class="alarm-r">
        <text class="alarm-level" :style="{ color: fg(a.type) }">{{ a.level }}</text>
      </view>
    </view>

    <view v-if="loading && !items.length" class="empty">
      <text class="empty-t">正在加载告警…</text>
    </view>
    <view v-else-if="!filtered.length" class="empty">
      <text class="empty-ic fas fa-inbox"></text>
      <text class="empty-t">{{ emptyText }}</text>
      <text class="empty-s">告警来自噪声异常指示与设备数据异常，与首页同源</text>
    </view>
  </view>
</template>

<script setup>
import { ref, computed } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { fetchGisOverview } from '@/common/api.js'

const segs = [
  { key: 'all', label: '全部' },
  { key: 'leak', label: '漏点' },
  { key: 'warn', label: '设备异常' },
]
const filter = ref('all')
const loading = ref(false)
const items = ref([])
const collectTime = ref('')

const leakCount = computed(() => items.value.filter(i => i.type === 'leak').length)
const devCount = computed(() => items.value.filter(i => i.type === 'warn').length)
const filtered = computed(() =>
  filter.value === 'all' ? items.value : items.value.filter(i => i.type === filter.value)
)
const emptyText = computed(() =>
  filter.value === 'leak' ? '当前没有噪声异常'
    : filter.value === 'warn' ? '当前没有设备数据异常'
      : '当前没有告警'
)

/**
 * 告警来源两处（与首页 KPI、管网页同一数据源 /api/gis/overview）：
 *  ① 噪声异常指示 leakPoints → 异常类（后端未做时延估计，非精定位）
 *  ② 设备读数 isAbnormal → 设备异常类
 * 注意：本系统没有独立的"告警"实体表，此处是把这两类实时结果聚合展示。
 */
onShow(() => { load() })

async function load() {
  loading.value = true
  try {
    const d = await fetchGisOverview()

    const leaks = (d.leakPoints || []).map((l, i) => ({
      id: 'leak-' + i,
      type: 'leak',
      level: l.confidence >= 0.9 ? '严重' : l.confidence >= 0.75 ? '警告' : '提示',
      title: (l.zoneName || '未知分区') + ' · ' + (l.pipeSegment || '漏点'),
      desc: '异常指示置信度 ' + Math.round((l.confidence || 0) * 100) + '% · 不确定度半径 '
        + (l.errorRadiusM != null ? l.errorRadiusM : '—') + ' m',
    }))

    const abn = (d.deviceReadings || []).filter(x => x.isAbnormal).map((x, i) => ({
      id: 'dev-' + i,
      type: 'warn',
      level: x.abnormalType === 'FLOW_PRESS' ? '严重' : '警告',
      title: (x.deviceName || x.deviceId) + ' 数据异常',
      desc: typeText(x.abnormalType) + ' · 流量 ' + num(x.avgFlow) + ' m³/h · 压力 ' + num(x.avgPress) + ' MPa',
    }))

    items.value = [...leaks, ...abn]
    collectTime.value = (d.deviceReadings && d.deviceReadings[0] && d.deviceReadings[0].collectTime) || ''
  } catch (e) {
    uni.showToast({ title: e.message || '告警加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

/* ── 展示辅助 ───────────────────────────── */

/** 与 C++ 引擎的 abnormalType 值域对齐 */
function typeText(t) {
  if (t === 'PRESS_LOW') return '压力偏低'
  if (t === 'PRESS_HIGH') return '压力偏高'
  if (t === 'FLOW_SPIKE') return '流量尖峰'
  if (t === 'FLOW_PRESS') return '流量与压力同时异常'
  return '数据异常'
}
function num(v) {
  const n = Number(v)
  return Number.isFinite(n) ? n.toFixed(2) : '—'
}
/** ISO 时间 → "09-16 22:38" */
function fmtTime(t) {
  if (!t) return '—'
  const s = String(t).replace('T', ' ')
  return s.length >= 16 ? s.slice(5, 16) : s
}
function fg(t) { return t === 'leak' ? '#D64545' : '#E6A23C' }
function bg(t) { return t === 'leak' ? '#FBEAEA' : '#FBF1E2' }
function icon(t) { return t === 'leak' ? 'fa-tint' : 'fa-exclamation-triangle' }

function setFilter(k) { filter.value = k }
function onAlarm(a) { uni.showToast({ title: a.title, icon: 'none' }) }
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 24rpx 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.press { opacity: .6; }
.substat { display: flex; align-items: baseline; gap: 10rpx; padding: 8rpx 4rpx 4rpx; }
.sub-n { font-size: 40rpx; font-weight: 800; color: #D64545; }
.sub-t { font-size: 25rpx; color: $ink-2; font-weight: 600; }
.sub-time { font-size: 21rpx; color: $ink-3; padding: 0 4rpx 22rpx; display: block; }
.seg { display: flex; background: $surface-2; border-radius: 24rpx; padding: 8rpx; margin: 4rpx 0 28rpx; }
.seg-item { flex: 1; text-align: center; padding: 16rpx 4rpx; border-radius: 18rpx; font-size: 24rpx; font-weight: 600; color: $ink-2; }
.seg-item.on { background: $surface; color: $brand-primary; box-shadow: 0 2rpx 12rpx rgba(42,36,29,.08); }

.alarm { display: flex; gap: 22rpx; align-items: center; padding: 26rpx; background: $surface; border-radius: 24rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 18rpx; }
.alarm-p { width: 88rpx; height: 88rpx; border-radius: 24rpx; display: flex; align-items: center; justify-content: center; font-size: 34rpx; flex-shrink: 0; }
.alarm-m { flex: 1; min-width: 0; }
.alarm-title { font-size: 27rpx; font-weight: 700; color: $ink; display: block; }
.alarm-desc { font-size: 22rpx; color: $ink-3; margin-top: 6rpx; display: block; line-height: 1.5; }
.alarm-r { text-align: right; flex-shrink: 0; }
.alarm-level { font-size: 23rpx; font-weight: 700; display: block; }

.empty { text-align: center; padding: 100rpx 0; }
.empty-ic { font-size: 80rpx; color: $ink-3; }
.empty-t { font-size: 26rpx; color: $ink-3; margin-top: 20rpx; display: block; }
.empty-s { font-size: 21rpx; color: $ink-3; margin-top: 12rpx; display: block; }
</style>
