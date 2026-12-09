<template>
  <view class="page">
    <!-- 数据来源条：这份读数「有没有连上后端、多新」的唯一可信判据。
         连不上时它变红并写明原因，页面**不会**退化成一份看着像真的假数据。 -->
    <view class="srcbar" :class="srcState">
      <view class="src-dot"></view>
      <text class="src-t">{{ srcText }}</text>
    </view>

    <view class="substat">共 {{ filtered.length }} 台 · {{ onlineCount }} 在线</view>

    <view class="seg">
      <view class="seg-item" v-for="z in zoneSegs" :key="z.key" :class="{ on: zone === z.key }" @click="setZone(z.key)"><text>{{ z.label }}</text></view>
    </view>

    <view class="dev" v-for="d in filtered" :key="d.id" hover-class="press" :hover-stay-time="60" @click="onDev(d)">
      <view class="dev-p" :class="d.type">
        <text class="fas" :class="devIcon(d.type)"></text>
      </view>
      <view class="dev-m">
        <text class="dev-id">{{ d.id }} · {{ d.typeName }}</text>
        <text class="dev-info">{{ d.zoneName }} · <text :style="{ color: d.ok ? '#1E9E6A' : '#B0A99F' }">{{ d.ok ? '在线' : '离线' }}</text></text>
      </view>
      <view class="dev-r">
        <text class="dev-v" :style="{ color: d.ok ? '#2A241D' : '#B0A99F' }">{{ devVal(d) }}</text>
        <text class="dev-u">{{ d.unit }}</text>
      </view>
    </view>

    <!-- 三种状态如实呈现：加载中 / 失败（可重试）/ 该分区为空 -->
    <view v-if="loading" class="empty">
      <text class="empty-ic fas fa-sync-alt"></text>
      <text class="empty-t">正在读取后端设备数据…</text>
    </view>
    <view v-else-if="loadError" class="empty">
      <text class="empty-ic fas fa-plug errc"></text>
      <text class="empty-t errc">{{ loadError }}</text>
      <view class="retry" hover-class="press" @click="load(true)"><text>重试</text></view>
    </view>
    <view v-else-if="filtered.length === 0" class="empty">
      <text class="empty-ic fas fa-inbox"></text>
      <text class="empty-t">该分区暂无设备</text>
    </view>
  </view>
</template>

<script setup>
import { ref, computed } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { fetchGisOverview, fetchDmaZones, apiBase } from '@/common/api.js'
/**
 * 设备类型字典 / 分类判定统一在 `common/device-kind.js`。
 *
 * ⚠️ `/api/gis/overview` 的 `deviceReadings` **只给数字 deviceType，不给名称**，
 *    所以名称在前端映射。取值与后端 DeviceType 枚举、以及 `/api/device/list`
 *    返回的 `deviceTypeName` 完全一致：1=压力计 2=噪声记录仪 3=电动阀门 4=电磁流量计。
 */
import { DEV_TYPE } from '@/common/device-kind.js'

const ALL_ZONE = 0

const zone = ref(ALL_ZONE)
const zoneSegs = ref([{ key: ALL_ZONE, label: '全部' }])
const devices = ref([])
const loading = ref(false)
const loadError = ref('')

// 顶部来源条：'' = 连接中，'ok' = 实时，'err' = 连不上
const srcState = ref('')
const srcText = ref('正在连接后端…')

const filtered = computed(() =>
  zone.value === ALL_ZONE ? devices.value : devices.value.filter((d) => d.zoneId === zone.value))
const onlineCount = computed(() => filtered.value.filter((d) => d.ok).length)

/** '2026-09-29T17:35:28' → '17:35:28'；异常格式原样兜底 */
function fmtClock(t) {
  const s = String(t || '').replace('T', ' ')
  const m = s.match(/(\d{2}:\d{2}:\d{2})/)
  return m ? m[1] : s.slice(5, 16)
}

/**
 * 拉真实数据。
 *
 * 两个请求并行、**任一处失败即整体判失败**（不走"哪块有就渲染哪块"的降级）——
 * 因为这里是一个「设备台账」页，半份数据比没有数据更容易误导：
 * 分区表拿不到就没法筛，读数拿不到就没有值可显示。
 */
async function load(manual) {
  if (loading.value) return
  loading.value = true
  if (manual) loadError.value = ''
  srcState.value = ''
  srcText.value = '正在连接后端…'

  try {
    const [zones, ov] = await Promise.all([fetchDmaZones(), fetchGisOverview()])

    // 分区筛选：标签用接口给的 zoneName，去掉 'DMA' 后缀（鄞州DMA → 鄞州）
    const zoneLabels = {}
    const segs = [{ key: ALL_ZONE, label: '全部' }]
    ;(zones || []).forEach((z) => {
      const short = String(z.zoneName || '').replace(/DMA$/, '') || String(z.zoneCode || z.zoneId)
      zoneLabels[z.zoneId] = short
      segs.push({ key: z.zoneId, label: short })
    })
    zoneSegs.value = segs

    const rows = (ov && ov.deviceReadings) || []
    devices.value = rows.map((d) => {
      const t = DEV_TYPE[d.deviceType] || { name: '其它设备', kind: 'other', unit: '', field: null }
      return {
        id: d.deviceId,
        name: d.deviceName || d.deviceId,
        zoneId: d.zoneId,
        zoneName: zoneLabels[d.zoneId] || '',
        type: t.kind,
        typeName: t.name,
        unit: t.unit,
        val: t.field ? d[t.field] : null,
        // stale=true 表示这份读数已经陈旧（设备可能掉线），不是"当前值"
        ok: !d.stale,
      }
    })

    const ct = (rows[0] && rows[0].collectTime) || ''
    srcState.value = 'ok'
    srcText.value = '实时 · ' + apiBase().replace(/^https?:\/\//, '')
      + (ct ? ' · 采集 ' + fmtClock(ct) : '')
      + ' · 共 ' + devices.value.length + ' 台'
    loadError.value = ''
  } catch (e) {
    // 失败就把列表清空 —— 宁可空白 + 明确报错，也不留上一次的旧值冒充当前值
    devices.value = []
    zoneSegs.value = [{ key: ALL_ZONE, label: '全部' }]
    zone.value = ALL_ZONE
    srcState.value = 'err'
    srcText.value = '未连上后端 · 无数据'
    loadError.value = String((e && e.message) || e || '设备数据读取失败')
  } finally {
    loading.value = false
  }
}

onShow(() => { load(false) })

function devIcon(t) {
  if (t === 'press') return 'fa-tachometer-alt'
  if (t === 'noise') return 'fa-broadcast-tower'
  if (t === 'valve') return 'fa-toggle-on'
  return 'fa-water'
}
function devVal(d) {
  if (d.val === null || d.val === undefined) return '-'
  // 压力三位小数（0.419 MPa），流量两位（334.18 m³/h），噪声一位（66.2 dB）
  if (d.type === 'press') return Number(d.val).toFixed(3)
  if (d.type === 'flow') return Number(d.val).toFixed(2)
  return Number(d.val).toFixed(1)
}
function setZone(z) { zone.value = z }
function onDev(d) {
  uni.showToast({ title: d.id + ' · ' + d.name, icon: 'none' })
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 24rpx 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.press { opacity: .6; }

/* 数据来源条 —— 与 GIS 页顶部的连接条同一套语义：绿=实时，红=没连上 */
.srcbar { display: flex; align-items: center; gap: 12rpx; padding: 16rpx 20rpx; border-radius: 18rpx; background: $surface-2; margin-bottom: 16rpx; }
.src-dot { width: 14rpx; height: 14rpx; border-radius: 50%; background: $ink-3; flex-shrink: 0; }
.src-t { font-size: 22rpx; color: $ink-3; flex: 1; min-width: 0; }
.srcbar.ok { background: #E5F5EE; }
.srcbar.ok .src-dot { background: #1E9E6A; }
.srcbar.ok .src-t { color: #157A53; }
.srcbar.err { background: #FDECEA; }
.srcbar.err .src-dot { background: #D93025; }
.srcbar.err .src-t { color: #B3261E; font-weight: 600; }

.substat { font-size: 25rpx; color: $ink-3; font-weight: 600; padding: 8rpx 4rpx 24rpx; }
.seg { display: flex; background: $surface-2; border-radius: 24rpx; padding: 8rpx; margin: 4rpx 0 28rpx; }
.seg-item { flex: 1; text-align: center; padding: 16rpx 4rpx; border-radius: 18rpx; font-size: 24rpx; font-weight: 600; color: $ink-2; }
.seg-item.on { background: $surface; color: $brand-primary; box-shadow: 0 2rpx 12rpx rgba(42,36,29,.08); }

.dev { display: flex; gap: 22rpx; align-items: center; padding: 26rpx; background: $surface; border-radius: 24rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 18rpx; }
.dev-p { width: 88rpx; height: 88rpx; border-radius: 24rpx; display: flex; align-items: center; justify-content: center; font-size: 34rpx; flex-shrink: 0; }
.dev-p.flow { background: #E5F5EE; color: #1E9E6A; }
.dev-p.press { background: #E6F0FA; color: #1677ff; }
.dev-p.noise { background: #F2E8F7; color: #722ED1; }
.dev-p.valve { background: #FFF4E5; color: #D97706; }
.dev-p.other { background: $surface-2; color: $ink-3; }
.dev-m { flex: 1; min-width: 0; }
.dev-id { font-size: 28rpx; font-weight: 800; color: $ink; display: block; }
.dev-info { font-size: 22rpx; color: $ink-3; margin-top: 6rpx; display: block; }
.dev-r { text-align: right; flex-shrink: 0; }
.dev-v { font-size: 30rpx; font-weight: 800; display: block; }
.dev-u { font-size: 20rpx; color: $ink-3; margin-top: 4rpx; display: block; }

.empty { text-align: center; padding: 100rpx 0; }
.empty-ic { font-size: 80rpx; color: $ink-3; }
.empty-t { font-size: 26rpx; color: $ink-3; margin-top: 20rpx; display: block; line-height: 1.6; }
.errc { color: #D93025; }
.retry { display: inline-block; margin-top: 32rpx; padding: 18rpx 64rpx; border-radius: 44rpx; background: $brand-primary; }
.retry text { font-size: 26rpx; font-weight: 700; color: #fff; }
</style>
