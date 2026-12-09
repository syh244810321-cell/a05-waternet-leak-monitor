<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <view class="head">
      <view>
        <text class="hi">数据<text class="hi-name">中心</text></text>
        <text class="sub">漏损统计 · 压力调度</text>
      </view>
      <view class="icon-btn" hover-class="press" :hover-stay-time="60" @click="onRefresh">
        <text class="fas fa-sync-alt" :class="{ spin: loading }"></text>
      </view>
    </view>

    <!-- 子 Tab -->
    <view class="seg">
      <view class="seg-item" :class="{ on: sub === 'leak' }" @click="setSub('leak')"><text>漏损统计</text></view>
      <view class="seg-item" :class="{ on: sub === 'pressure' }" @click="setSub('pressure')"><text>压力调度</text></view>
    </view>

    <!-- ══════════ 漏损统计 ══════════ -->
    <view v-if="sub === 'leak'">
      <view class="stats">
        <view class="stat">
          <text class="stat-n">{{ balance ? balance.totalZones : '—' }}</text>
          <text class="stat-l">分区总数</text>
        </view>
        <view class="stat">
          <text class="stat-n c-err">{{ balance ? balance.overLimitCount : '—' }}</text>
          <text class="stat-l">产销差超标</text>
        </view>
        <view class="stat">
          <text class="stat-n c-warn">{{ cfg && cfg.balanceRateThreshold != null ? cfg.balanceRateThreshold + '%' : '—' }}</text>
          <text class="stat-l">超标阈值</text>
        </view>
      </view>

      <view v-if="balErr" class="hint"><text class="hint-t">{{ balErr }}</text></view>
      <view v-else-if="!ranked.length" class="hint">
        <text class="hint-t">{{ loading ? '正在加载产销差统计…' : '暂无产销差数据' }}</text>
      </view>

      <text class="bar-cap" v-if="ranked.length">
        {{ balanceLive ? '实时口径 · 近 5 分钟窗口 · ' : '统计周期汇总 · ' }}条形以 {{ barFullScale }}% 为满格 · 竖线 = 超标阈值 {{ cfg && cfg.balanceRateThreshold != null ? cfg.balanceRateThreshold + '%' : '—' }}
      </text>

      <view class="rank" v-for="(r, i) in ranked" :key="r.zoneId">
        <view class="rank-idx" :class="{ bad: r.isOverLimit }"><text>{{ i + 1 }}</text></view>
        <view class="m">
          <view class="rank-top">
            <text class="rank-zone">{{ r.zoneName }}</text>
            <text v-if="r.isOverLimit" class="tag-limit">超标</text>
            <text v-else-if="r.balanceRate == null" class="tag-none">无计量</text>
          </view>
          <view class="bar" v-if="r.balanceRate != null">
            <view class="fill" :style="{ width: barWidth(r), background: rateColor(r) }"></view>
            <view class="bar-mark" :style="{ left: thLeft }"></view>
          </view>
          <text class="rank-sub" v-if="r.balanceRate != null">
            漏损 {{ wan(r.balanceAmount) }} · 供水 {{ wan(r.totalInflow) }}
          </text>
          <text class="rank-sub" v-else>该分区无进水计量数据</text>
        </view>
        <text class="rank-rate" :style="{ color: rateColor(r) }">
          {{ r.balanceRate != null ? r.balanceRate.toFixed(2) + '%' : '—' }}
        </text>
      </view>
    </view>

    <!-- ══════════ 压力调度 ══════════ -->
    <view v-else>
      <view class="card">
        <text class="card-t">全局压力参数</text>
        <view class="card-row">
          <view class="cell"><text class="cell-k">压力上限</text><text class="cell-v">{{ fmt(pGlobal && pGlobal.globalUpper) }} MPa</text></view>
          <view class="cell"><text class="cell-k">压力下限</text><text class="cell-v">{{ fmt(pGlobal && pGlobal.globalLower) }} MPa</text></view>
          <view class="cell"><text class="cell-k">波动容忍</text><text class="cell-v">{{ fmt(pGlobal && pGlobal.fluctuateTol) }} MPa</text></view>
        </view>
      </view>

      <view class="sec-t">
        <text>分区压力启用</text>
        <text class="sec-hint" v-if="!canToggle">仅管理员可调整</text>
      </view>

      <view v-if="pressErr" class="hint"><text class="hint-t">{{ pressErr }}</text></view>
      <view v-else-if="!pZones.length" class="hint">
        <text class="hint-t">{{ loading ? '正在加载压力配置…' : '暂无分区压力配置' }}</text>
      </view>

      <view class="press-row" v-for="p in pZones" :key="p.zoneId">
        <view class="press-m">
          <text class="press-t">{{ p.zoneName }}</text>
          <text class="press-s">分区上限 {{ fmt(p.zoneUpper) }} · 下限 {{ fmt(p.zoneLower) }} MPa</text>
        </view>
        <view class="switch" :class="{ on: p.zoneStatus, locked: !canToggle }" @click="toggleZone(p)">
          <view class="switch-dot"></view>
        </view>
      </view>

      <!-- 阈值口径对照：防止把"调度目标区间"误当成"报警阈值" -->
      <view class="card">
        <text class="card-t">阈值口径对照</text>
        <view class="kv">
          <text class="kv-k">调度目标区间（本页配置）</text>
          <text class="kv-v">{{ fmt(pGlobal && pGlobal.globalLower) }} ~ {{ fmt(pGlobal && pGlobal.globalUpper) }} MPa</text>
        </view>
        <view class="kv">
          <text class="kv-k">引擎报警阈值（当前部署）</text>
          <text class="kv-v warn-t">{{ ENGINE_PRESS_LOW }} / {{ ENGINE_PRESS_HIGH }} MPa</text>
        </view>
        <text class="note-b">两者当前未联动：是否报警由 C++ 引擎的独立常量判定，改本页参数不会改变报警行为；分区开关仅表示该分区是否纳入调度管理。</text>
        <text class="note-b">分区区间（1.4~1.5 / 0.28~0.3）比全局更严，属调度目标，同样不参与报警判定。</text>
        <text class="note-b">引擎源码已按全局带边界对齐为 0.20 / 1.60（即“超出目标带才报警”），需重新编译 cpp-engine 后生效；重编译前仍按上表旧值判定。</text>
      </view>

      <view class="note-card">
        <text class="note-t">压力调度在做什么</text>
        <text class="note-b">在「不漏」和「不爆管」之间取平衡：压力过低会导致高层与末梢用户没水；压力过高会抬高爆管风险，并使漏损量上升（漏损量与压力近似正相关，压力降 10% 漏损量约可降 10%~15%）。按分区设定运行区间即为压力管理降漏损。</text>
        <text class="note-api">数据源 /api/pressure/global · /api/pressure/zone/list · 开关 PUT /api/pressure/status/{zoneId}</text>
      </view>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 30) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, computed } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import {
  fetchDmaBalance,
  fetchDmaRecent,
  fetchDmaStatConfig,
  fetchPressureGlobal,
  fetchPressureZones,
  setPressureZoneStatus,
  fetchMe,
} from '@/common/api.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
const sub = ref('leak')
const loading = ref(false)
const busy = ref(false)

/**
 * 已部署 C++ 引擎当前实际使用的报警阈值。
 * 源码（cpp-engine/include/zmq_publisher.h）已按全局配置对齐为 0.20 / 1.60，
 * 但需重新编译 cpp-engine 才生效；在重编译之前，引擎仍按下面的旧值判定。
 * 这里如实展示"当前生效值"，避免用户把页面上方的调度区间当成报警阈值。
 */
const ENGINE_PRESS_LOW = '＜0.15'
const ENGINE_PRESS_HIGH = '＞0.80'

const balance = ref(null)
const balanceLive = ref(false)
const cfg = ref(null)
const pGlobal = ref(null)
const pZones = ref([])
const canToggle = ref(false)
const balErr = ref('')
const pressErr = ref('')

/** 产销差排行：按产销差率降序；无计量数据(null)的排末尾 */
const ranked = computed(() => {
  const list = (balance.value && balance.value.records) || []
  return [...list].sort((a, b) => {
    const x = a.balanceRate == null ? -1 : a.balanceRate
    const y = b.balanceRate == null ? -1 : b.balanceRate
    return y - x
  })
})

onShow(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }

  // 首页快捷入口 → 预选子 Tab
  const s = uni.getStorageSync('dataSub')
  if (s) {
    sub.value = s
    uni.removeStorageSync('dataSub')
  }
  loadAll()
})

/**
 * 产销差数据源：优先近 5 分钟实时口径（与 Web 热力图/明细表同源），
 * 实时窗口无完整数据（采集停止/过期）时回退日统计，页面标签同步切换。
 */
async function loadBalance() {
  try {
    const live = await fetchDmaRecent()
    const rows = (live && live.records) || []
    if (rows.some(r => r.balanceRate != null)) {
      balanceLive.value = true
      balance.value = {
        totalZones: rows.length,
        overLimitCount: rows.filter(r => r.isOverLimit).length,
        records: rows,
      }
      return
    }
  } catch (e) { /* 实时接口不可用：回退统计周期，不阻断页面 */ }
  const daily = await fetchDmaBalance('DAY')
  balanceLive.value = false
  balance.value = daily
}

async function loadAll() {
  loading.value = true
  balErr.value = ''
  pressErr.value = ''

  const jobs = [
    loadBalance().catch(e => { balErr.value = e.message || '产销差统计加载失败' }),
    fetchDmaStatConfig()
      .then(d => { cfg.value = d })
      .catch(() => { /* 阈值仅用于提示，失败不阻断 */ }),
    fetchPressureGlobal()
      .then(d => { pGlobal.value = d })
      .catch(e => { pressErr.value = e.message || '压力配置加载失败' }),
    fetchPressureZones()
      .then(d => { pZones.value = (d && d.records) || [] })
      .catch(e => { pressErr.value = e.message || '分区压力配置加载失败' }),
    fetchMe()
      .then(m => { canToggle.value = !!(m && m.permissions && m.permissions.includes('api:pressure:status-update')) })
      .catch(() => { /* 未取到权限时按只读处理 */ }),
  ]
  await Promise.all(jobs)
  loading.value = false
}

/* ── 交互 ─────────────────────────────── */

function setSub(s) { sub.value = s }

async function onRefresh() {
  if (loading.value) return
  await loadAll()
  uni.showToast({ title: '已刷新', icon: 'none' })
}

async function toggleZone(p) {
  if (!canToggle.value) {
    uni.showToast({ title: '仅管理员可调整压力参数', icon: 'none' })
    return
  }
  if (busy.value) return
  const next = !p.zoneStatus
  busy.value = true
  try {
    const res = await setPressureZoneStatus(p.zoneId, next)
    p.zoneStatus = res && res.zoneStatus != null ? res.zoneStatus : next
    uni.showToast({ title: p.zoneName + (p.zoneStatus ? ' 已启用' : ' 已停用'), icon: 'none' })
  } catch (e) {
    uni.showToast({ title: e.message || '操作失败', icon: 'none' })
  } finally {
    busy.value = false
  }
}

/* ── 展示辅助 ─────────────────────────── */

function fmt(v) {
  if (v === null || v === undefined) return '—'
  const n = Number(v)
  return Number.isFinite(n) ? String(n) : '—'
}

/** 水量（m³）→ 万 m³ 保留一位 */
function wan(v) {
  if (v === null || v === undefined) return '—'
  const n = Number(v)
  return Number.isFinite(n) ? (n / 10000).toFixed(1) + ' 万 m³' : '—'
}

/** 条形满格基准（%）：取超标阈值的 2 倍，这样超标线正好落在条形中部，便于对比"超了多少" */
const barFullScale = computed(() => {
  const t = cfg.value && cfg.value.balanceRateThreshold != null ? Number(cfg.value.balanceRateThreshold) : 10
  return Math.max(t * 2, 1)
})

/** 超标阈值在条形上的位置（% of 条形宽度） */
const thLeft = computed(() => {
  const t = cfg.value && cfg.value.balanceRateThreshold != null ? Number(cfg.value.balanceRateThreshold) : 10
  return Math.min(100, (t / barFullScale.value) * 100).toFixed(1) + '%'
})

/** 条形宽度（相对满格基准），超出封顶 */
function barWidth(r) {
  if (r.balanceRate == null) return '0%'
  return Math.min(100, (r.balanceRate / barFullScale.value) * 100).toFixed(1) + '%'
}

/** 颜色：超标(后端判定)红 / 接近阈值(≥80%阈值)橙 / 其余绿；无计量灰 */
function rateColor(r) {
  if (r.balanceRate == null) return '#9A9186'
  if (r.isOverLimit) return '#D13B2B'
  const t = cfg.value && cfg.value.balanceRateThreshold != null ? Number(cfg.value.balanceRateThreshold) : 10
  return r.balanceRate > t * 0.8 ? '#E6A23C' : '#1E8E5A'
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.press { opacity: .6; }
.spin { animation: rot 1s linear infinite; }
@keyframes rot { to { transform: rotate(360deg); } }
.head { display: flex; align-items: flex-start; justify-content: space-between; padding: 16rpx 4rpx 28rpx; }
.hi { font-size: 44rpx; font-weight: 800; color: $ink; display: block; }
.hi-name { color: $brand-primary; }
.sub { font-size: 24rpx; color: $ink-3; margin-top: 8rpx; display: block; }
.icon-btn { width: 80rpx; height: 80rpx; border-radius: 26rpx; background: $surface; display: flex; align-items: center; justify-content: center; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.06); font-size: 32rpx; color: $ink-2; }

.seg { display: flex; background: $surface-2; border-radius: 24rpx; padding: 8rpx; margin: 4rpx 0 28rpx; }
.seg-item { flex: 1; text-align: center; padding: 16rpx 4rpx; border-radius: 18rpx; font-size: 24rpx; font-weight: 600; color: $ink-2; }
.seg-item.on { background: $surface; color: $brand-primary; box-shadow: 0 2rpx 12rpx rgba(42,36,29,.08); }

/* 摘要条 */
.stats { display: flex; gap: 18rpx; margin-bottom: 24rpx; }
.stat { flex: 1; background: $surface; border-radius: 26rpx; padding: 22rpx 20rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); }
.stat-n { font-size: 40rpx; font-weight: 800; color: $ink; display: block; line-height: 1.15; }
.stat-l { font-size: 21rpx; color: $ink-3; margin-top: 6rpx; display: block; }
.c-err { color: #D13B2B; }
.c-warn { color: #E6A23C; }

/* 排行 */
.rank { display: flex; gap: 20rpx; align-items: flex-start; padding: 24rpx; background: $surface; border-radius: 24rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 16rpx; }
.rank-idx { width: 52rpx; height: 52rpx; border-radius: 16rpx; background: $surface-2; display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: 25rpx; color: $ink-2; flex-shrink: 0; }
.rank-idx.bad { background: #D13B2B; color: #fff; }
.bar-cap { font-size: 20rpx; color: $ink-3; display: block; margin: 0 4rpx 14rpx; line-height: 1.5; }
.m { flex: 1; min-width: 0; }
.rank-top { display: flex; align-items: center; gap: 12rpx; }
.rank-zone { font-size: 27rpx; font-weight: 700; color: $ink; }
.tag-limit { font-size: 19rpx; font-weight: 700; color: #D13B2B; background: $error-soft; padding: 2rpx 12rpx; border-radius: 8rpx; }
.tag-none { font-size: 19rpx; font-weight: 700; color: $ink-3; background: $surface-2; padding: 2rpx 12rpx; border-radius: 8rpx; }
.bar { position: relative; height: 10rpx; background: $surface-2; border-radius: 5rpx; margin-top: 14rpx; overflow: hidden; }
.fill { height: 100%; border-radius: 5rpx; }
.bar-mark { position: absolute; top: 0; bottom: 0; width: 2rpx; background: rgba(42,36,29,.55); }
.rank-sub { font-size: 20rpx; color: $ink-3; margin-top: 12rpx; display: block; }
.rank-rate { font-size: 30rpx; font-weight: 800; flex-shrink: 0; font-variant-numeric: tabular-nums; }

/* 压力 */
.card { background: $surface; border-radius: 28rpx; padding: 28rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 24rpx; }
.card-t { font-size: 28rpx; font-weight: 800; color: $ink; }
.card-row { display: flex; gap: 18rpx; margin-top: 22rpx; }
.cell { flex: 1; background: #FAF6EF; border: 1rpx solid $border; border-radius: 22rpx; padding: 20rpx 18rpx; }
.cell-k { font-size: 20rpx; color: $ink-3; display: block; }
.cell-v { font-size: 28rpx; font-weight: 800; color: $ink; margin-top: 4rpx; display: block; }
.kv { display: flex; align-items: baseline; justify-content: space-between; padding: 14rpx 0; border-bottom: 1rpx dashed $border; }
.kv:last-of-type { border-bottom: none; }
.kv-k { font-size: 24rpx; color: $ink-3; }
.kv-v { font-size: 26rpx; font-weight: 800; color: $ink; font-variant-numeric: tabular-nums; }
.warn-t { color: #D13B2B; }

.sec-t { display: flex; align-items: baseline; justify-content: space-between; margin: 28rpx 4rpx 20rpx; }
.sec-t text { font-size: 28rpx; font-weight: 800; color: $ink; }
.sec-hint { font-size: 21rpx !important; font-weight: 500 !important; color: $ink-3 !important; }

.press-row { display: flex; align-items: center; justify-content: space-between; padding: 26rpx; background: $surface; border-radius: 24rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 18rpx; }
.press-m { flex: 1; min-width: 0; }
.press-t { font-size: 27rpx; font-weight: 700; color: $ink; display: block; }
.press-s { font-size: 22rpx; color: $ink-3; margin-top: 6rpx; display: block; }
.switch { width: 92rpx; height: 54rpx; border-radius: 30rpx; background: #D8CFC2; position: relative; flex-shrink: 0; transition: .2s; }
.switch.on { background: $brand-primary; }
.switch.locked { opacity: .5; }
.switch-dot { position: absolute; top: 6rpx; left: 6rpx; width: 42rpx; height: 42rpx; border-radius: 50%; background: #fff; transition: .2s; box-shadow: 0 2rpx 6rpx rgba(0,0,0,.2); }
.switch.on .switch-dot { left: 44rpx; }

/* 说明卡 */
.note-card { background: $surface-2; border-radius: 24rpx; padding: 24rpx; margin-top: 8rpx; }
.note-t { font-size: 24rpx; font-weight: 800; color: $ink-2; display: block; margin-bottom: 10rpx; }
.note-b { font-size: 21rpx; color: $ink-3; line-height: 1.65; display: block; margin-bottom: 8rpx; }
.note-api { font-size: 19rpx; color: #9A9186; line-height: 1.5; display: block; margin-top: 6rpx; }

.hint { text-align: center; padding: 70rpx 0; }
.hint-t { font-size: 26rpx; color: $ink-3; }
.bottom-safe { width: 100%; }
</style>
