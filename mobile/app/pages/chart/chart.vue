<template>
  <view class="page">
    <!-- ── 分区 Tab ── -->
    <view class="zonebar">
      <view
        class="zchip"
        :class="{ on: curZone === z.id }"
        v-for="z in ZONES"
        :key="z.id"
        @click="setZone(z.id)"
      >{{ z.name }}</view>
    </view>

    <!-- ── 设备 chips（横向滚动） ── -->
    <scroll-view class="devbar" scroll-x="true" show-scrollbar="false">
      <view
        class="dchip"
        :class="{ on: d.id === curDevId, 'press-only': !d.hasFlow }"
        v-for="d in zoneDevices"
        :key="d.id"
        @click="setDev(d.id)"
      >
        <view class="dchip-dot"></view>
        <text>{{ d.short }}</text>
      </view>
    </scroll-view>

    <!-- ── 主卡 ── -->
    <view class="bigcard">
      <view class="bc-head">
        <view class="bc-l">
          <text class="bc-name">{{ curDev.name }}</text>
          <text class="bc-id">{{ curDev.id }} · {{ curDev.meter }}</text>
        </view>
        <view class="badge" :class="{ p: !hasFlow }">{{ hasFlow ? '流量 + 压力' : '仅压力' }}</view>
      </view>

      <!-- 当前值 -->
      <view class="bignums">
        <view class="bn">
          <view class="bn-k"><view class="bn-d" style="background:#185FA5"></view><text>实时流量</text></view>
          <view v-if="lastFlow !== null" class="bn-v">
            <text class="num">{{ lastFlow.toFixed(1) }}</text><text class="bn-u"> m³/h</text>
          </view>
          <view v-else class="bn-na">不适用<text class="bn-nas">该设备不上报流量</text></view>
          <text v-if="lastFlow !== null && flowDelta !== null" class="bn-tr" :class="flowDelta >= 0 ? 'up' : 'down'">
            {{ (flowDelta >= 0 ? '↑ 较前一分钟 +' : '↓ 较前一分钟 ') + flowDelta.toFixed(1) + '%' }}
          </text>
        </view>

        <view class="bn">
          <view class="bn-k"><view class="bn-d" style="background:#16A34A"></view><text>实时压力</text></view>
          <view v-if="lastPress !== null" class="bn-v">
            <text class="num">{{ lastPress.toFixed(3) }}</text><text class="bn-u"> MPa</text>
          </view>
          <view v-else class="bn-na">—</view>
          <text v-if="lastPress !== null && pressDelta !== null" class="bn-tr" :class="pressDelta >= 0 ? 'up' : 'down'">
            {{ (pressDelta >= 0 ? '↑ 较前一分钟 +' : '↓ 较前一分钟 ') + pressDelta.toFixed(3) }}
          </text>
        </view>
      </view>

      <!-- 时间范围 -->
      <view class="segs">
        <view
          class="seg"
          :class="{ on: curRange === r.v }"
          v-for="r in RANGES"
          :key="r.v"
          @click="setRange(r.v)"
        >{{ r.label }}</view>
      </view>

      <!-- 图表 -->
      <view class="chartbox">
        <canvas
          type="2d"
          id="chartCanvas"
          canvas-id="chartCanvas"
          class="chartcv"
          @touchstart="onTouchStart"
          @touchmove="onTouchMove"
          @touchend="onTouchEnd"
          @touchcancel="onTouchEnd"
        ></canvas>

        <view v-if="tip.show" class="tip" :style="{ left: tip.x + 'px' }">
          <text class="tip-t">{{ tip.time }}</text>
          <view v-if="tip.flow !== null" class="tip-l">
            <view class="tip-d" style="background:#185FA5"></view><text>{{ tip.flow }} m³/h</text>
          </view>
          <view v-if="tip.press !== null" class="tip-l">
            <view class="tip-d" style="background:#16A34A"></view><text>{{ tip.press }} MPa</text>
          </view>
        </view>

        <view v-if="!loading && !points.length" class="empty">
          <text class="empty-t">暂无时序数据</text>
          <text class="empty-s">请确认 IoT 模拟器已启动{{ curDevId ? '（' + curDevId + '）' : '' }}</text>
        </view>
      </view>

      <!-- 图例 -->
      <view class="legend">
        <view v-if="hasFlow" class="lg" :class="{ off: hideFlow }" @click="toggleFlow">
          <view class="lg-l" style="background:#185FA5"></view><text>流量 (m³/h)</text>
        </view>
        <view v-if="hasPress" class="lg" :class="{ off: hidePress }" @click="togglePress">
          <view class="lg-l" style="background:#16A34A"></view><text>压力 (MPa)</text>
        </view>
      </view>
    </view>

    <!-- ── 压力计说明 ── -->
    <view v-if="!hasFlow && points.length" class="note">
      <text class="note-i">i</text>
      <view class="note-body">
        <text class="note-t">该设备是压力计，只测压力、不产生流量数据（这不是数据缺失）。图表已自动切换为单轴模式。</text>
        <text v-if="flowMates.length" class="note-t note-go">
          要看本分区流量，请点上方有蓝色圆点的：{{ flowMates.join('、') }}。
        </text>
      </view>
    </view>

    <!-- ── 统计 ── -->
    <view class="statrow">
      <view class="st"><text class="st-k">{{ hasFlow ? '流量峰值' : '压力峰值' }}</text><text class="st-v num">{{ stats.max }}</text></view>
      <view class="st"><text class="st-k">{{ hasFlow ? '流量谷值' : '压力谷值' }}</text><text class="st-v num">{{ stats.min }}</text></view>
      <view class="st"><text class="st-k">均值</text><text class="st-v num">{{ stats.avg }}</text></view>
      <view class="st"><text class="st-k">越限</text><text class="st-v num" :class="{ err: stats.over > 0 }">{{ stats.over }} 次</text></view>
    </view>

    <view class="foot-note">
      <text>每 10 秒自动刷新 · 数据源 {{ curDev.id || '—' }}</text>
    </view>
    <view class="bottom-safe"></view>
  </view>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted, nextTick, getCurrentInstance } from 'vue'
import { onShow, onHide, onReady } from '@dcloudio/uni-app'
import { fetchChartDevices, fetchTimeseries } from '../../common/api.js'
import { hasFlowMeter, meterNameOf } from '../../common/device-kind.js'

// 必须在 setup 同步阶段拿实例 —— 异步回调里 getCurrentInstance() 会返回 null
const inst = getCurrentInstance()

/* ══════════════ 常量 ══════════════ */
const ZONES = [
  { id: 1, name: '鄞州', code: 'DC01' },
  { id: 2, name: '海曙', code: 'XC02' },
  { id: 3, name: '奉化', code: 'NC03' },
]
const RANGES = [
  { v: 10, label: '10 分钟' },
  { v: 30, label: '30 分钟' },
  { v: 60, label: '1 小时' },
]
const POLL_MS = 10000

/* 图例/曲线配色 —— 与 Web 端 FlowPressureChart.vue 的 ECharts 配置保持一致 */
const C_FLOW = '#185FA5'
const C_PRESS = '#16A34A'
const C_GRID = '#EFE9DF'
const C_AXIS_TXT = '#A79C8C'

/* ══════════════ 状态 ══════════════ */
const devices = ref([])         // 全部可选设备（来自接口）
const curZone = ref(1)
const curDevId = ref('')
const curRange = ref(10)
const points = ref([])          // [{ collectTime, flowValue, pressValue }]
const loading = ref(false)
const hideFlow = ref(false)
const hidePress = ref(false)
const tip = reactive({ show: false, x: 0, time: '', flow: null, press: null })

let pollTimer = null
let reqSeq = 0                  // 请求序号，丢弃过期响应

/* ══════════════ 计算 ══════════════ */
const zoneDevices = computed(() => devices.value.filter((d) => d.zoneId === curZone.value))

/** 本分区里会上报流量的设备名（压力计页用来说明"流量去哪看"） */
const flowMates = computed(() => zoneDevices.value.filter((d) => d.hasFlow).map((d) => d.short))

const curDev = computed(() => devices.value.find((d) => d.id === curDevId.value) || {
  id: '', name: '加载中…', hasFlow: true, meter: '',
})

/** 是否含流量数据（压力计的 flowValue 全是 null） */
const hasFlow = computed(() => points.value.some((p) => p.flowValue !== null && p.flowValue !== undefined))
const hasPress = computed(() => points.value.some((p) => p.pressValue !== null && p.pressValue !== undefined))

const lastFlow = computed(() => {
  for (let i = points.value.length - 1; i >= 0; i--) {
    const v = points.value[i].flowValue
    if (v !== null && v !== undefined) return v
  }
  return null
})
const lastPress = computed(() => {
  for (let i = points.value.length - 1; i >= 0; i--) {
    const v = points.value[i].pressValue
    if (v !== null && v !== undefined) return v
  }
  return null
})
const flowDelta = computed(() => {
  const arr = points.value.map((p) => p.flowValue).filter((v) => v !== null && v !== undefined)
  if (arr.length < 2) return null
  const prev = arr[arr.length - 2]
  if (!prev) return null
  return ((arr[arr.length - 1] - prev) / prev) * 100
})
const pressDelta = computed(() => {
  const arr = points.value.map((p) => p.pressValue).filter((v) => v !== null && v !== undefined)
  if (arr.length < 2) return null
  return arr[arr.length - 1] - arr[arr.length - 2]
})

const stats = computed(() => {
  const useFlow = hasFlow.value && !hideFlow.value
  const arr = points.value
    .map((p) => (useFlow ? p.flowValue : p.pressValue))
    .filter((v) => v !== null && v !== undefined)
  if (!arr.length) return { max: '—', min: '—', avg: '—', over: 0 }
  const digits = useFlow ? 1 : 3
  const limit = useFlow ? 450 : 1.4
  return {
    max: Math.max(...arr).toFixed(digits),
    min: Math.min(...arr).toFixed(digits),
    avg: (arr.reduce((a, b) => a + b, 0) / arr.length).toFixed(digits),
    over: arr.filter((v) => v > limit).length,
  }
})

/* ══════════════ 数据加载 ══════════════ */
/**
 * 设备清单归一化。
 *
 * 后端 `/api/iot/chart-devices` 给的是 device_type ∈ {1,4} 两类设备：
 *   4 = 电磁流量计（IN / TA / TB）—— 流量 + 压力
 *   1 = 压力计（PA…PE 五台）     —— 只有压力
 * 类型判定统一走 `common/device-kind.js`，别在这里自己写后缀白名单。
 *
 * 注意 chip 上的 `hasFlow` 只用于**视觉区分**（点色 / 文案）；
 * 主卡显示什么，由时序数据本身决定（见下面的 hasFlow computed）。
 */
function normalizeDevices(list) {
  return (list || []).map((d) => ({
    id: d.deviceId,
    name: d.deviceName || d.deviceId,
    zoneId: d.zoneId,
    short: (d.deviceName || d.deviceId).split('-')[1] || d.deviceId,
    hasFlow: hasFlowMeter(d),
    meter: meterNameOf(d),
  }))
}

async function loadDevices() {
  try {
    const list = await fetchChartDevices()
    devices.value = normalizeDevices(list)
    if (!devices.value.length) return

    // 优先用上次看过的设备（同分区内），否则该分区第一台有流量的
    const remembered = uni.getStorageSync('chartDeviceId')
    const hit = devices.value.find((d) => d.id === remembered)
    if (hit) {
      curZone.value = hit.zoneId
      curDevId.value = hit.id
    } else {
      pickDefaultDevice()
    }
  } catch (e) {
    uni.showToast({ title: e.message || '设备列表加载失败', icon: 'none' })
    // 兜底：按后端已知的 15 台设备名构造（保证页面不至于空白）
    devices.value = normalizeDevices(
      ZONES.flatMap((z) =>
        [['IN', '进水表'], ['TA', '末梢表A'], ['TB', '末梢表B'], ['PA', '压力A'], ['PB', '压力B']]
          .map(([suf, cn]) => ({ deviceId: `${z.code}-${suf}`, deviceName: `${z.name}-${cn}`, zoneId: z.id })),
      ),
    )
    pickDefaultDevice()
  }
}

function pickDefaultDevice() {
  const list = devices.value.filter((d) => d.zoneId === curZone.value)
  const first = list.find((d) => d.hasFlow) || list[0]
  if (first) curDevId.value = first.id
}

async function loadPoints() {
  if (!curDevId.value) return
  const seq = ++reqSeq
  loading.value = true
  try {
    const res = await fetchTimeseries(curDevId.value, curRange.value)
    if (seq !== reqSeq) return           // 已有更新的请求，丢弃本次
    points.value = (res && res.points) || []
    await nextTick()
    drawChart()
  } catch (e) {
    if (seq === reqSeq) {
      points.value = []
      drawChart()
    }
  } finally {
    if (seq === reqSeq) loading.value = false
  }
}

/* ══════════════ 画布 ══════════════ */
let cctx = null        // canvas 上下文
let c2d = true         // true = Canvas 2D；false = 旧版 CanvasContext
let cW = 0, cH = 0     // 逻辑尺寸（CSS px）
let geom = null        // 最近一次绘制的几何信息，供触摸命中用

/**
 * 初始化画布。
 *
 * uni-app 的 canvas 在 App 端很挑：
 *   ① 模板必须同时写 type="2d" + id + canvas-id，少一个都拿不到真正的节点；
 *   ② 选择器必须 .in(组件实例)，否则查不到；
 *   ③ 即使都写了，部分环境仍可能拿不到 2d 上下文（表现为 getContext is not a function）。
 * 所以做双路径：优先 Canvas 2D（清晰、可控 dpr），失败则降级到通用 CanvasContext。
 */
function initCanvas(retry = 0) {
  const query = uni.createSelectorQuery().in(inst ? inst.proxy : undefined)
  query.select('#chartCanvas').fields({ node: true, size: true }).exec((res) => {
    const item = res && res[0]
    const node = item && item.node

    // ── 路径 1：Canvas 2D
    if (node && typeof node.getContext === 'function') {
      const dpr = (uni.getSystemInfoSync && uni.getSystemInfoSync().pixelRatio) || 2
      cW = item.width || 320
      cH = item.height || 210
      node.width = Math.round(cW * dpr)
      node.height = Math.round(cH * dpr)
      const ctx = node.getContext('2d')
      ctx.scale(dpr, dpr)
      cctx = ctx
      c2d = true
      drawChart()
      return
    }

    // ── 路径 2：降级到通用 CanvasContext（官方推荐的跨端方案）
    if (!cctx) {
      cW = (item && item.width) || 320
      cH = (item && item.height) || 210
      try {
        const ctx = uni.createCanvasContext('chartCanvas', inst ? inst.proxy : undefined)
        if (ctx) {
          cctx = ctx
          c2d = false
          drawChart()
          return
        }
      } catch (e) { /* 落空则继续重试 */ }
    }

    if (retry < 6) setTimeout(() => initCanvas(retry + 1), 200)
    else console.warn('[chart] 画布初始化失败：Canvas 2D 与 CanvasContext 均不可用')
  })
}

/** 旧版 CanvasContext 必须显式提交才渲染；2D 模式无需 */
function commit() {
  if (!c2d && cctx && typeof cctx.draw === 'function') cctx.draw()
}

function niceFlowMax(v) { return Math.max(50, Math.ceil(v / 50) * 50) }
function nicePressMax(v) { return Math.max(0.6, Math.ceil(v / 0.2) * 0.2) }

/** Catmull-Rom → 三次贝塞尔，得到平滑折线（与 Web 端 smooth 曲线观感一致） */
function strokeSmooth(ctx, pts) {
  if (pts.length < 2) return
  ctx.beginPath()
  ctx.moveTo(pts[0][0], pts[0][1])
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i]
    const p1 = pts[i]
    const p2 = pts[i + 1]
    const p3 = pts[i + 2] || p2
    const c1x = p1[0] + (p2[0] - p0[0]) / 6
    const c1y = p1[1] + (p2[1] - p0[1]) / 6
    const c2x = p2[0] - (p3[0] - p1[0]) / 6
    const c2y = p2[1] - (p3[1] - p1[1]) / 6
    ctx.bezierCurveTo(c1x, c1y, c2x, c2y, p2[0], p2[1])
  }
  ctx.stroke()
}

function drawChart() {
  const ctx = cctx
  if (!ctx || !cW || !cH) return
  ctx.clearRect(0, 0, cW, cH)
  if (!points.value.length) { geom = null; commit(); return }

  const single = !hasFlow.value
  const showFlow = hasFlow.value && !hideFlow.value
  const showPress = hasPress.value && !hidePress.value

  const PADT = 18, PADB = 24
  const PL = single ? 34 : 38
  const PR = single ? 12 : 38
  const iw = cW - PL - PR
  const ih = cH - PADT - PADB
  if (iw <= 10 || ih <= 10) return

  const n = points.value.length
  const flows = points.value.map((p) => p.flowValue).filter((v) => v !== null && v !== undefined)
  const presses = points.value.map((p) => p.pressValue).filter((v) => v !== null && v !== undefined)
  const fmax = flows.length ? niceFlowMax(Math.max(...flows)) : 500
  const pmax = presses.length ? nicePressMax(Math.max(...presses)) : 1.6

  const X = (i) => PL + (i / Math.max(1, n - 1)) * iw
  const YF = (v) => PADT + (1 - v / fmax) * ih
  const YP = (v) => PADT + (1 - v / pmax) * ih

  /* ── 网格 + 轴标签 ── */
  ctx.font = '10px sans-serif'
  ctx.textBaseline = 'middle'
  for (let g = 0; g <= 3; g++) {
    const y = PADT + (ih / 3) * g
    ctx.strokeStyle = C_GRID
    ctx.lineWidth = 1
    ctx.beginPath(); ctx.moveTo(PL, y); ctx.lineTo(cW - PR, y); ctx.stroke()

    ctx.fillStyle = C_AXIS_TXT
    ctx.textAlign = 'right'
    if (single) {
      ctx.fillText((pmax * (1 - g / 3)).toFixed(2), PL - 6, y)
    } else {
      ctx.fillText(String(Math.round(fmax * (1 - g / 3))), PL - 6, y)
      ctx.textAlign = 'left'
      ctx.fillText((pmax * (1 - g / 3)).toFixed(2), cW - PR + 6, y)
    }
  }
  // 轴名
  ctx.fillStyle = C_AXIS_TXT
  ctx.textAlign = 'right'
  ctx.fillText(single ? '压力' : '流量', PL - 6, PADT - 9)
  if (!single) {
    ctx.textAlign = 'left'
    ctx.fillText('压力', cW - PR + 6, PADT - 9)
  }

  /* ── 时间轴 ── */
  const raw0 = points.value[0].collectTime || ''
  const hm = raw0.length >= 16 ? raw0.slice(11, 16) : ''
  if (hm && hm.includes(':')) {
    const [h0, m0] = hm.split(':').map(Number)
    ctx.fillStyle = C_AXIS_TXT
    for (let g = 0; g <= 3; g++) {
      const total = h0 * 60 + m0 + curRange.value * (g / 3)
      const hh = String(Math.floor(total / 60) % 24).padStart(2, '0')
      const mi = String(Math.round(total % 60)).padStart(2, '0')
      ctx.textAlign = g === 0 ? 'left' : g === 3 ? 'right' : 'center'
      ctx.fillText(`${hh}:${mi}`, PL + (iw / 3) * g, cH - 12)
    }
  }

  /* ── 流量曲线（带面积） ── */
  if (showFlow) {
    const fpts = []
    for (let i = 0; i < n; i++) {
      const v = points.value[i].flowValue
      if (v !== null && v !== undefined) fpts.push([X(i), YF(v)])
    }
    if (fpts.length > 1) {
      const grad = ctx.createLinearGradient(0, PADT, 0, PADT + ih)
      grad.addColorStop(0, 'rgba(24,95,165,0.20)')
      grad.addColorStop(1, 'rgba(24,95,165,0)')
      ctx.save()
      ctx.beginPath()
      ctx.moveTo(fpts[0][0], fpts[0][1])
      for (let i = 0; i < fpts.length - 1; i++) {
        const p0 = fpts[i - 1] || fpts[i], p1 = fpts[i], p2 = fpts[i + 1], p3 = fpts[i + 2] || p2
        ctx.bezierCurveTo(
          p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6,
          p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6,
          p2[0], p2[1],
        )
      }
      ctx.lineTo(fpts[fpts.length - 1][0], PADT + ih)
      ctx.lineTo(fpts[0][0], PADT + ih)
      ctx.closePath()
      ctx.fillStyle = grad
      ctx.fill()
      ctx.restore()

      ctx.strokeStyle = C_FLOW
      ctx.lineWidth = 1.8
      ctx.lineJoin = 'round'
      ctx.lineCap = 'round'
      strokeSmooth(ctx, fpts)
    }
  }

  /* ── 压力曲线 ── */
  if (showPress) {
    const ppts = []
    for (let i = 0; i < n; i++) {
      const v = points.value[i].pressValue
      if (v !== null && v !== undefined) ppts.push([X(i), YP(v)])
    }
    if (ppts.length > 1) {
      ctx.strokeStyle = C_PRESS
      ctx.lineWidth = 1.8
      ctx.lineJoin = 'round'
      ctx.lineCap = 'round'
      strokeSmooth(ctx, ppts)
    }
  }

  geom = { PL, PR, iw, ih, PADT, n, X, YF, YP, single, showFlow, showPress, points: points.value.slice() }
  commit()
}

/* ══════════════ 拖动读数 ══════════════ */
let dragging = false

function pickAt(clientX) {
  const ctx = cctx
  if (!ctx || !geom) return
  const g = geom
  let i = Math.round(((clientX - g.PL) / g.iw) * Math.max(1, g.n - 1))
  i = Math.max(0, Math.min(g.n - 1, i))
  const x = g.X(i)
  const p = g.points[i]

  // 重绘底图 + 准星
  drawChart()
  ctx.save()
  ctx.strokeStyle = '#B9AE9C'
  ctx.lineWidth = 1
  ctx.setLineDash([3, 3])
  ctx.beginPath(); ctx.moveTo(x, g.PADT); ctx.lineTo(x, g.PADT + g.ih); ctx.stroke()
  ctx.setLineDash([])

  const fv = p.flowValue
  const pv = p.pressValue
  if (g.showFlow && fv !== null && fv !== undefined) {
    ctx.beginPath(); ctx.arc(x, g.YF(fv), 3.6, 0, Math.PI * 2)
    ctx.fillStyle = C_FLOW; ctx.fill()
    ctx.lineWidth = 1.6; ctx.strokeStyle = '#fff'; ctx.stroke()
  }
  if (g.showPress && pv !== null && pv !== undefined) {
    ctx.beginPath(); ctx.arc(x, g.YP(pv), 3.6, 0, Math.PI * 2)
    ctx.fillStyle = C_PRESS; ctx.fill()
    ctx.lineWidth = 1.6; ctx.strokeStyle = '#fff'; ctx.stroke()
  }
  ctx.restore()

  // 气泡
  const raw = p.collectTime || ''
  tip.time = raw.length >= 16 ? raw.slice(11, 16) : raw
  tip.flow = g.showFlow && fv !== null && fv !== undefined ? fv.toFixed(2) : null
  tip.press = g.showPress && pv !== null && pv !== undefined ? pv.toFixed(3) : null
  tip.x = Math.max(56, Math.min(cW - 56, x))
  tip.show = true
  commit()
}

function onTouchStart(e) {
  dragging = true
  const t = e.touches && e.touches[0]
  if (t) pickAt(t.x !== undefined ? t.x : t.clientX)
}
function onTouchMove(e) {
  if (!dragging) return
  const t = e.touches && e.touches[0]
  if (t) pickAt(t.x !== undefined ? t.x : t.clientX)
}
function onTouchEnd() {
  dragging = false
  tip.show = false
  drawChart()
}

/* ══════════════ 交互 ══════════════ */
function setZone(id) {
  if (curZone.value === id) return
  curZone.value = id
  pickDefaultDevice()
  onDeviceChanged()
}

function setDev(id) {
  if (curDevId.value === id) return
  curDevId.value = id
  onDeviceChanged()
}

function setRange(v) {
  if (curRange.value === v) return
  curRange.value = v
  loadPoints()
}

function toggleFlow() {
  hideFlow.value = !hideFlow.value
  drawChart()
}
function togglePress() {
  hidePress.value = !hidePress.value
  drawChart()
}

function onDeviceChanged() {
  hideFlow.value = false
  hidePress.value = false
  tip.show = false
  uni.setStorageSync('chartDeviceId', curDevId.value)
  points.value = []
  drawChart()
  loadPoints()
}

/* ══════════════ 轮询 ══════════════ */
function startPoll() {
  if (pollTimer) return
  pollTimer = setInterval(() => {
    if (!curDevId.value) return
    loadPoints()
  }, POLL_MS)
}
function stopPoll() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

/* ══════════════ 生命周期 ══════════════ */
onMounted(async () => {
  await loadDevices()
  await loadPoints()
})

// canvas 节点在首次渲染完成后才存在
onReady(() => {
  initCanvas()
  // 尺寸可能在导航栏/安全区稳定后变化，补一次
  setTimeout(() => { if (!cctx) initCanvas(); else drawChart() }, 260)
})

onShow(() => {
  startPoll()
  // 从其他页面回来时刷一次
  if (curDevId.value) loadPoints()
})

onHide(() => stopPoll())

onUnmounted(() => {
  stopPoll()
  cctx = null
})
</script>

<style lang="scss" scoped>
.page {
  min-height: 100vh;
  background: $bg;
  padding: 20rpx 28rpx 0;
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
}
.num { font-variant-numeric: tabular-nums; }

/* ── 分区 Tab ── */
.zonebar { display: flex; gap: 12rpx; padding: 4rpx 0 18rpx; }
.zchip {
  flex: 1; text-align: center; padding: 16rpx 0; border-radius: 20rpx;
  font-size: 25rpx; font-weight: 700; color: $ink-2; background: $surface;
  box-shadow: 0 2rpx 12rpx rgba(42, 36, 29, .05);
  &.on { background: $brand-primary; color: #fff; box-shadow: 0 10rpx 24rpx -10rpx rgba(201, 68, 31, .7); }
}

/* ── 设备 chips ── */
.devbar { white-space: nowrap; width: 100%; margin-bottom: 20rpx; }
.dchip {
  display: inline-flex; align-items: center; gap: 8rpx;
  padding: 12rpx 22rpx; margin-right: 12rpx; border-radius: 40rpx;
  font-size: 24rpx; font-weight: 600; color: $ink-2;
  background: $surface; border: 2rpx solid #E3D9CA;
  /* 点色即类型：蓝＝电磁流量计（含流量），绿＝压力计（仅压力）。
     与下方图例的 流量 #185FA5 / 压力 #16A34A 同色，扫一眼就能挑到有流量的表。 */
  &-dot { width: 12rpx; height: 12rpx; border-radius: 50%; background: #185FA5; }
  &.press-only .dchip-dot { background: #16A34A; }
  &.on { background: #FBEDE7; border-color: $brand-primary; color: #A83617; font-weight: 700; }
}

/* ── 主卡 ── */
.bigcard {
  background: $surface; border-radius: 30rpx; padding: 28rpx;
  box-shadow: 0 4rpx 26rpx rgba(42, 36, 29, .06); margin-bottom: 20rpx;
}
.bc-head { display: flex; align-items: flex-start; justify-content: space-between; margin-bottom: 24rpx; }
.bc-name { font-size: 30rpx; font-weight: 800; color: $ink; display: block; }
.bc-id { font-size: 21rpx; color: $ink-3; margin-top: 6rpx; display: block; }
.badge {
  font-size: 20rpx; font-weight: 700; padding: 6rpx 16rpx; border-radius: 30rpx;
  background: #E8F5EF; color: #1E9E6A; flex-shrink: 0;
  &.p { background: #E9F3EC; color: #16A34A; }
}

/* ── 大数字 ── */
.bignums { display: flex; gap: 16rpx; margin-bottom: 22rpx; }
.bn {
  flex: 1; background: #FAF7F2; border-radius: 22rpx; padding: 20rpx 18rpx;
  &-k { display: flex; align-items: center; gap: 8rpx; font-size: 21rpx; color: $ink-3; }
  &-d { width: 13rpx; height: 13rpx; border-radius: 4rpx; }
  &-v { font-size: 46rpx; font-weight: 800; color: $ink; line-height: 1; margin-top: 12rpx; }
  &-u { font-size: 20rpx; font-weight: 700; color: $ink-3; }
  &-na { font-size: 26rpx; font-weight: 700; color: $ink-3; margin-top: 14rpx; line-height: 1.1; }
  &-nas { font-size: 19rpx; font-weight: 600; color: $ink-3; display: block; margin-top: 4rpx; }
  &-tr { font-size: 19rpx; font-weight: 700; display: block; margin-top: 10rpx; color: $ink-3; }
}
.up { color: #D64545; }
.down { color: #1E9E6A; }

/* ── 时间范围 ── */
.segs { display: flex; gap: 8rpx; background: #EFE9DF; border-radius: 18rpx; padding: 6rpx; margin-bottom: 20rpx; }
.seg {
  flex: 1; text-align: center; padding: 12rpx 0; border-radius: 14rpx;
  font-size: 23rpx; font-weight: 700; color: $ink-3;
  &.on { background: $surface; color: $brand-primary; box-shadow: 0 2rpx 10rpx rgba(42, 36, 29, .1); }
}

/* ── 图表 ── */
.chartbox { position: relative; margin-bottom: 8rpx; }
.chartcv { width: 100%; height: 420rpx; display: block; }

.tip {
  position: absolute; top: 0; transform: translateX(-50%);
  background: rgba(43, 38, 32, .95); border-radius: 16rpx; padding: 12rpx 18rpx;
  pointer-events: none; z-index: 5;
  &-t { font-size: 19rpx; color: rgba(255, 255, 255, .7); font-weight: 600; display: block; margin-bottom: 6rpx; }
  &-l { display: flex; align-items: center; gap: 8rpx; font-size: 20rpx; color: #fff; font-weight: 700; line-height: 1.6; }
  &-d { width: 12rpx; height: 12rpx; border-radius: 4rpx; }
}

.empty {
  position: absolute; left: 0; right: 0; top: 0; bottom: 0;
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10rpx;
  &-t { font-size: 26rpx; font-weight: 700; color: $ink-2; }
  &-s { font-size: 21rpx; color: $ink-3; }
}

/* ── 图例 ── */
.legend { display: flex; gap: 30rpx; justify-content: center; padding-top: 12rpx; }
.lg {
  display: flex; align-items: center; gap: 10rpx;
  font-size: 22rpx; font-weight: 700; color: $ink-2;
  &-l { width: 24rpx; height: 6rpx; border-radius: 4rpx; }
  &.off { opacity: .34; }
}

/* ── 提示条 ── */
.note {
  display: flex; align-items: flex-start; gap: 14rpx;
  background: #FDF6EC; border: 2rpx solid #F2E1C6;
  border-radius: 22rpx; padding: 20rpx 22rpx; margin-bottom: 20rpx;
  &-i { font-size: 26rpx; font-weight: 800; color: #E6A23C; line-height: 1.2; flex-shrink: 0; }
  &-body { flex: 1; }
  &-t { display: block; font-size: 21rpx; color: #8A6D3B; line-height: 1.6; }
  &-go { margin-top: 8rpx; font-weight: 700; color: #A83617; }
}

/* ── 统计 ── */
.statrow { display: flex; gap: 14rpx; margin-bottom: 20rpx; }
.st {
  flex: 1; background: $surface; border-radius: 22rpx; padding: 20rpx 10rpx; text-align: center;
  box-shadow: 0 2rpx 14rpx rgba(42, 36, 29, .05);
  &-k { font-size: 19rpx; color: $ink-3; display: block; }
  &-v { font-size: 28rpx; font-weight: 800; color: $ink; display: block; margin-top: 8rpx; }
  &-v.err { color: #D64545; }
}

.foot-note { text-align: center; font-size: 19rpx; color: $ink-3; padding: 6rpx 0 10rpx; }
.bottom-safe { height: 40rpx; }
</style>
