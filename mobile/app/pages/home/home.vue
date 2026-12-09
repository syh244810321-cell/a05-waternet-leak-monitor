<template>
  <view class="page">
    <!-- 状态栏占位 -->
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <!-- 连接异常提示条。
         后端没取到数据时**必须显式说出来** —— 否则 KPI 停在上一次旧值或 0、
         告警列表显示绿色的「当前无告警」，全都会被读成"系统一切正常"。 -->
    <view v-if="connErr" class="conn-err" hover-class="press" :hover-stay-time="60" @click="onConnErrTap">
      <text class="ce-ic fas fa-exclamation-triangle"></text>
      <text class="ce-t">{{ connErr }}</text>
    </view>

    <!-- 头部 -->
    <view class="head">
      <view class="head-l">
        <text class="hi">{{ head.greeting }}，<text class="hi-name">{{ head.name }}</text></text>
        <text class="sub">{{ head.roleName }}<text v-if="head.roleName && head.dateText"> · </text>{{ head.dateText }}</text>
      </view>
      <view class="head-r">
        <view class="icon-btn" hover-class="press" :hover-stay-time="60" @click="onBell">
          <text class="fas fa-bell"></text>
          <view v-if="kpi.alarmTotal > 0" class="dot"></view>
        </view>
        <view class="avatar" hover-class="press" :hover-stay-time="60" @click="goMe">{{ avatarChar }}</view>
      </view>
    </view>

    <!-- 数字孪生大屏横幅 -->
    <view class="hero" hover-class="press" :hover-stay-time="60" @click="onScreen">
      <view class="hero-t">
        <text class="hero-title">数字孪生大屏</text>
        <text class="hero-sub">{{ heroSub }}</text>
      </view>
      <text class="hero-go fas fa-arrow-right"></text>
    </view>

    <!-- KPI 卡片（数据来自后端统计接口） -->
    <view class="kpis">
      <view class="kpi" hover-class="press" :hover-stay-time="60" @click="goDevice">
        <text class="kpi-l">在线设备</text>
        <text class="kpi-v" :class="devCls">{{ devText }}</text>
        <text class="kpi-d">{{ kpi.devDesc }}</text>
      </view>
      <view class="kpi" hover-class="press" :hover-stay-time="60" @click="goAlarm">
        <text class="kpi-l">实时告警</text>
        <text class="kpi-v" :class="alarmCls">{{ kpi.alarmTotal === null ? '—' : kpi.alarmTotal }}</text>
        <text class="kpi-d">{{ kpi.alarmDesc }}</text>
      </view>
      <view class="kpi" hover-class="press" :hover-stay-time="60" @click="goOrderPending">
        <!-- 同一张卡片两种口径：调度看全局、工人只看指派给自己的（数据权限所致），
             标签必须跟着变，否则工人看到 0 会以为系统坏了 -->
        <text class="kpi-l">{{ isDispatcher ? '待处理工单' : '我的待办' }}</text>
        <text class="kpi-v" :class="pendingCls">{{ kpi.pending === null ? '—' : kpi.pending }}</text>
        <text class="kpi-d">{{ kpi.orderDesc }}</text>
      </view>
      <view class="kpi" hover-class="press" :hover-stay-time="60" @click="goDataLeak">
        <text class="kpi-l">产销差率</text>
        <text class="kpi-v">{{ kpi.balanceRate != null ? kpi.balanceRate.toFixed(1) + '%' : '—' }}</text>
        <text class="kpi-d">{{ kpi.balDesc }}</text>
      </view>
    </view>

    <!-- 实时流量压力 · 概览卡（数据来自 /api/iot/timeseries） -->
    <view class="sec-t">
      <text>实时流量压力</text>
      <text class="more" @click="goChart">全部设备</text>
    </view>
    <view class="mini" hover-class="press" :hover-stay-time="60" @click="goChart">
      <view class="mini-h">
        <text class="mini-t">{{ mini.name }}</text>
        <view class="live"><view class="live-d"></view><text class="live-t">实时</text></view>
      </view>
      <view class="mini-vals">
        <view class="mv">
          <view class="mv-k"><view class="mv-d" style="background:#185FA5"></view><text>流量</text></view>
          <text v-if="mini.flow !== null" class="mv-v num">{{ mini.flow }}<text class="mv-u"> m³/h</text></text>
          <text v-else class="mv-na">无流量数据</text>
        </view>
        <view class="mv">
          <view class="mv-k"><view class="mv-d" style="background:#16A34A"></view><text>压力</text></view>
          <text v-if="mini.press !== null" class="mv-v num">{{ mini.press }}<text class="mv-u"> MPa</text></text>
          <text v-else class="mv-na">—</text>
        </view>
      </view>
      <view class="spark"><canvas type="2d" id="sparkCanvas" canvas-id="sparkCanvas" class="spark-cv"></canvas></view>
      <view class="mini-f">
        <text>{{ mini.timeText }}</text>
        <view class="mini-more">
          <text>查看完整曲线</text>
          <text class="fas fa-chevron-right mini-arrow"></text>
        </view>
      </view>
    </view>

    <!-- DMA 分区状态（/api/dma/list + /api/gis/overview 组合） -->
    <view class="sec-t">
      <text>DMA 分区状态</text>
      <text class="more" @click="goDataLeak">全部</text>
    </view>
    <scroll-view class="zones" scroll-x="true" show-scrollbar="false">
      <view class="zone" v-for="z in zones" :key="z.code" hover-class="press" @click="goGis">
        <text class="zone-name">{{ z.name }}</text>
        <text class="zone-code">{{ z.code }}</text>
        <text class="zone-st">{{ z.desc }}</text>
        <view class="zone-row">
          <view class="zone-cell"><text class="zone-k">设备</text><text class="zone-val">{{ z.devices }}</text></view>
          <view class="zone-cell"><text class="zone-k">告警</text><text class="zone-val" :style="{ color: z.alarmColor }">{{ z.alarms }}</text></view>
          <view class="zone-cell"><text class="zone-k">产销差</text><text class="zone-val" :style="{ color: z.rateColor }">{{ z.rate }}</text></view>
        </view>
      </view>
      <view v-if="!zones.length" class="zone-empty" :class="{ 'err-txt': ovState === 'err' }">{{ zoneEmptyText }}</view>
    </scroll-view>

    <!-- 实时告警（/api/gis/overview 漏点 + 设备异常） -->
    <view class="sec-t">
      <text>实时告警</text>
      <text class="more" @click="goAlarm">查看全部</text>
    </view>
    <view class="alarm" v-for="a in alarms" :key="a.id" hover-class="press" :hover-stay-time="60" @click="onAlarmTap(a)">
      <view class="alarm-ico" :class="a.type"><text class="fas" :class="a.icon"></text></view>
      <view class="alarm-m">
        <text class="alarm-title">{{ a.title }}</text>
        <text class="alarm-desc">{{ a.desc }}</text>
      </view>
      <text class="alarm-t">{{ a.time }}</text>
    </view>
    <!-- ⚠️ 取数失败时**绝不能**显示绿色的「当前无实时告警」——那是假的安全感 -->
    <view v-if="!alarms.length" class="alarm-empty" :class="{ 'err-txt': ovState === 'err' }">
      <text class="fas alarm-empty-ic" :class="ovState === 'err' ? 'fa-plug' : 'fa-check-circle'"></text>
      <text>{{ alarmEmptyText }}</text>
    </view>

    <!-- 快捷入口 -->
    <view class="sec-t"><text>快捷入口</text></view>
    <view class="grid4">
      <view class="quick" v-for="q in quicks" :key="q.name" hover-class="press" :hover-stay-time="60" @click="q.fn">
        <text class="quick-ic fas" :class="q.icon"></text>
        <text class="quick-n">{{ q.name }}</text>
      </view>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 30) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted, getCurrentInstance } from 'vue'
import { onShow, onHide, onReady } from '@dcloudio/uni-app'
import {
  fetchChartDevices, fetchTimeseries,
  fetchDeviceStats, fetchOrderStats, fetchDmaZones, fetchGisOverview, apiBase,
} from '@/common/api.js'
import { loadMe as loadAuth, has } from '@/common/auth.js'
import { hasFlowMeter, kindOf, suffixOf } from '@/common/device-kind.js'

/**
 * 调度视角判定（持 `api:order:assign`）。
 * 用于把「待处理工单」这类**全局口径**的标签，在工人视角改成「我的待办」——
 * 工人受数据权限约束只统计自己的单，标签不跟着变会造成"明明有单却显示 0"的错觉。
 */
const isDispatcher = computed(() => has('api:order:assign'))

// 必须在 setup 同步阶段拿实例（异步回调里 getCurrentInstance() 会是 null）
const inst = getCurrentInstance()

const sbHeight = ref(0)
const safeBottom = ref(0)

/* ══════════════ 头部 ══════════════ */
const head = reactive({ name: '用户', roleName: '', greeting: '你好', dateText: '' })
const avatarChar = computed(() => (head.name || 'U').slice(0, 1).toUpperCase())

/* ══════════════ KPI（后端真实统计）══════════════ */
const kpi = reactive({
  devOnline: 0, devTotal: 0, devDesc: '加载中…',
  alarmTotal: 0, leakN: 0, abnormalN: 0, alarmDesc: '加载中…',
  pending: 0, orderTotal: 0, orderDesc: '加载中…',
  balanceRate: null, overLimit: 0, balDesc: '加载中…',
})

const heroSub = ref('全管网三维态势 · 爆管应急推演')
const zones = ref([])
const alarms = ref([])

/**
 * 连接 / 取数状态 —— 用来**显式**暴露"没取到数据"，而不是拿旧值或 0 充数。
 *   connErr : '' = 正常；非空 = 顶部红色提示条的文案
 *   ovState : 'loading' | 'ok' | 'err'，决定空列表提示是"加载中 / 确实没有 / 没取到"
 */
const connErr = ref('')
const ovState = ref('loading')

/* KPI 显示值：取数失败时为 null → 渲染成「—」。
   绝不能退化成 0 —— 「0/0 台」会被读成"系统里一台设备都没有"。 */
const devText = computed(() => (kpi.devTotal === null ? '—' : kpi.devOnline + '/' + kpi.devTotal))
const devCls = computed(() => (kpi.devTotal === null ? '' : 'ok'))
const alarmCls = computed(() => (kpi.alarmTotal === null ? '' : (kpi.alarmTotal > 0 ? 'err' : 'ok')))
const pendingCls = computed(() => (kpi.pending === null ? '' : (kpi.pending > 0 ? 'warn' : 'ok')))
const zoneEmptyText = computed(() => (ovState.value === 'err' ? '分区数据未取到'
  : ovState.value === 'loading' ? '分区数据加载中…' : '暂无分区数据'))
const alarmEmptyText = computed(() => (ovState.value === 'err' ? '告警数据未取到'
  : ovState.value === 'loading' ? '告警加载中…' : '当前无实时告警'))

/* ══════════════ 实时流量压力 · 概览卡 ══════════════ */
const mini = reactive({ name: '加载中…', flow: null, press: null, timeText: '近 10 分钟' })
let miniDevId = ''
let sparkPoints = []            // 压力序列，用于迷你趋势线
let sparkCtx = null, spark2d = true, spW = 0, spH = 0
let miniTimer = null

/** 取一台设备（优先详情页选过的、其次第一台流量计）的近 10 分钟数据 */
async function loadMini(reloadDevices = false) {
  try {
    if (reloadDevices || !miniDevId) {
      const list = (await fetchChartDevices()) || []
      const remembered = uni.getStorageSync('chartDeviceId')
      // 判定走公共模块：压力计是 PA~PE 五台，不能用「排除 PA/PB」的半截白名单
      const pick = list.find((d) => d.deviceId === remembered) || list.find(hasFlowMeter) || list[0]
      miniDevId = pick ? pick.deviceId : 'DC01-IN'
      mini.name = pick ? (pick.deviceName || pick.deviceId) : '鄞州-进水表'
    }
    const res = await fetchTimeseries(miniDevId, 10)
    const pts = (res && res.points) || []
    const flows = pts.map((p) => p.flowValue).filter((v) => v !== null && v !== undefined)
    const presses = pts.map((p) => p.pressValue).filter((v) => v !== null && v !== undefined)

    mini.flow = flows.length ? flows[flows.length - 1].toFixed(1) : null
    mini.press = presses.length ? presses[presses.length - 1].toFixed(3) : null

    const last = pts[pts.length - 1]
    mini.timeText = last && last.collectTime
      ? '近 10 分钟 · ' + String(last.collectTime).slice(11, 16) + ' 更新'
      : '近 10 分钟'

    sparkPoints = presses
    drawSpark()
  } catch (e) {
    mini.timeText = '数据加载失败 · ' + (e.message || '网络异常')
  }
}

function initSpark(retry = 0) {
  const query = uni.createSelectorQuery().in(inst ? inst.proxy : undefined)
  query.select('#sparkCanvas').fields({ node: true, size: true }).exec((res) => {
    const item = res && res[0]
    const node = item && item.node

    // ── 路径 1：Canvas 2D
    if (node && typeof node.getContext === 'function') {
      const dpr = (uni.getSystemInfoSync && uni.getSystemInfoSync().pixelRatio) || 2
      spW = item.width || 260
      spH = item.height || 44
      node.width = Math.round(spW * dpr)
      node.height = Math.round(spH * dpr)
      const ctx = node.getContext('2d')
      ctx.scale(dpr, dpr)
      sparkCtx = ctx
      spark2d = true
      drawSpark()
      return
    }

    // ── 路径 2：降级到通用 CanvasContext
    if (!sparkCtx) {
      spW = (item && item.width) || 260
      spH = (item && item.height) || 44
      try {
        const ctx = uni.createCanvasContext('sparkCanvas', inst ? inst.proxy : undefined)
        if (ctx) { sparkCtx = ctx; spark2d = false; drawSpark(); return }
      } catch (e) { /* ignore */ }
    }

    if (retry < 6) setTimeout(() => initSpark(retry + 1), 200)
  })
}

/** 旧版 CanvasContext 需要显式提交；2D 模式无需 */
function commitSpark() {
  if (!spark2d && sparkCtx && typeof sparkCtx.draw === 'function') sparkCtx.draw()
}

/** 迷你趋势线：只画压力（与详情页默认口径一致），点密所以用直线段即可 */
function drawSpark() {
  const ctx = sparkCtx
  if (!ctx || !spW || !spH || sparkPoints.length < 2) return

  ctx.clearRect(0, 0, spW, spH)
  const vals = sparkPoints
  const lo = Math.min(...vals) * 0.9
  const hi = Math.max(...vals)
  const span = (hi - lo) || 0.1
  const pad = 3
  const Y = (v) => pad + (1 - (v - lo) / span) * (spH - pad * 2)
  const step = spW / (vals.length - 1)

  // 面积
  ctx.beginPath()
  ctx.moveTo(0, Y(vals[0]))
  for (let i = 1; i < vals.length; i++) ctx.lineTo(i * step, Y(vals[i]))
  ctx.lineTo(spW, spH)
  ctx.lineTo(0, spH)
  ctx.closePath()
  const grad = ctx.createLinearGradient(0, 0, 0, spH)
  grad.addColorStop(0, 'rgba(22,163,74,0.22)')
  grad.addColorStop(1, 'rgba(22,163,74,0)')
  ctx.fillStyle = grad
  ctx.fill()

  // 折线
  ctx.beginPath()
  ctx.moveTo(0, Y(vals[0]))
  for (let i = 1; i < vals.length; i++) ctx.lineTo(i * step, Y(vals[i]))
  ctx.strokeStyle = '#16A34A'
  ctx.lineWidth = 2
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  ctx.stroke()

  // 末点高亮
  const lx = spW - 3
  const ly = Y(vals[vals.length - 1])
  ctx.beginPath(); ctx.arc(lx, ly, 3.4, 0, Math.PI * 2)
  ctx.fillStyle = '#16A34A'; ctx.fill()
  ctx.lineWidth = 1.6; ctx.strokeStyle = '#fff'; ctx.stroke()

  commitSpark()
}

function startMiniPoll() {
  if (miniTimer) return
  miniTimer = setInterval(() => loadMini(false), 10000)
}
function stopMiniPoll() {
  if (miniTimer) { clearInterval(miniTimer); miniTimer = null }
}

/* ══════════════ 首页概览数据（后端真实）══════════════ */
function greetingOf(h) {
  if (h < 6) return '凌晨好'
  if (h < 12) return '早上好'
  if (h < 14) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
}
function dateTextOf(d) {
  const w = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][d.getDay()]
  return (d.getMonth() + 1) + '月' + d.getDate() + '日 ' + w
}
function relTime(t) {
  if (!t) return ''
  const ms = Date.parse(String(t).replace(' ', 'T'))
  if (isNaN(ms)) return ''
  const diff = Date.now() - ms
  if (diff < 0) return '刚刚'
  if (diff < 60000) return '刚刚'
  if (diff < 3600000) return Math.floor(diff / 60000) + '分钟前'
  if (diff < 86400000) return Math.floor(diff / 3600000) + '小时前'
  return Math.floor(diff / 86400000) + '天前'
}
/**
 * 设备归类（分区卡的「进水 1 · 末梢 2 · 压力 5」那行）。
 * 走公共模块判定，避免和后端 device_type 口径不一致。
 */
function typeName(dev) {
  switch (kindOf(dev)) {
    case 'flow': return suffixOf(dev.deviceId) === 'IN' ? '进水' : '末梢'
    case 'press': return '压力'
    case 'noise': return '噪声'
    case 'valve': return '阀门'
    default: return '其它'
  }
}
const TYPE_ORDER = ['进水', '末梢', '压力', '噪声', '阀门', '其它']
function typeSummary(devs) {
  if (!devs.length) return '暂无设备'
  const c = {}
  devs.forEach((d) => { const n = typeName(d); c[n] = (c[n] || 0) + 1 })
  return TYPE_ORDER.filter((k) => c[k]).map((k) => k + ' ' + c[k]).join(' · ')
}

async function loadOverview() {
  // 权限单例：顺带刷新（登录/切前台后权限可能变化），失败保留上次结果
  const me = await loadAuth().catch(() => null)

  // 各接口独立容错：任一失败不影响其余模块渲染 —— 但**每一处失败都要被记下来并显示**。
  // （旧写法 `.catch(() => null)` 把错误静默吞掉，结果 KPI 停在初值 0、
  //   告警区给出绿色的「当前无实时告警」，看着一切正常，其实根本没连上后端。）
  const failed = []
  const [devStat, orderStat, zoneList, ov] = await Promise.all([
    fetchDeviceStats().catch(() => { failed.push('设备统计'); return null }),
    fetchOrderStats().catch(() => { failed.push('工单统计'); return null }),
    fetchDmaZones().catch(() => { failed.push('DMA 分区'); return [] }),
    fetchGisOverview().catch(() => { failed.push('管网一张图'); return null }),
  ])

  // 顶部连接异常提示条：只要有接口没取到就亮，全成功自动消失
  connErr.value = failed.length ? ('后端数据未取到：' + failed.join(' / ')) : ''
  ovState.value = ov ? 'ok' : 'err'

  // ── 头部
  const cached = uni.getStorageSync('user') || {}
  head.name = (me && me.username) || cached.username || cached.userName || '用户'
  head.roleName = (me && me.roleName) || cached.roleName || ''
  const now = new Date()
  head.greeting = greetingOf(now.getHours())
  head.dateText = dateTextOf(now)

  // ── KPI：设备
  if (devStat) {
    kpi.devTotal = devStat.total || 0
    kpi.devOnline = devStat.online || 0
    kpi.devDesc = (devStat.offline || 0) === 0 ? '全部正常' : (devStat.offline + ' 台离线')
  } else {
    // 置 null（渲染成「—」）：不保留旧值、也不置 0，避免被读成"没有设备"
    kpi.devTotal = null
    kpi.devOnline = null
    kpi.devDesc = '数据未取到'
  }

  // ── KPI：工单
  if (orderStat) {
    kpi.orderTotal = orderStat.total || 0
    kpi.pending = orderStat.pending || 0
    kpi.orderDesc = kpi.pending > 0 ? '需尽快指派' : '暂无待处理'
  } else {
    kpi.orderTotal = null
    kpi.pending = null
    kpi.orderDesc = '数据未取到'
  }

  // ── GIS 聚合：告警 / 分区 / 产销差
  if (ov) {
    const devs = ov.deviceReadings || []
    const leaks = ov.leakPoints || []
    // 产销差优先用近 5 分钟实时口径（与 Web 热力图/明细表同源），
    // 采集停止或无完整窗口时回退当日汇总，避免首页与网页数字对不上。
    const recentBals = (ov.recentBalance && ov.recentBalance.records) || []
    const hasLiveBals = recentBals.some((b) => b.balanceRate != null)
    const bals = hasLiveBals ? recentBals : (ov.balanceRecords || [])

    // 实时告警列表 = 噪声异常指示 + 异常设备
    const list = []
    leaks.forEach((l) => {
      list.push({
        id: l.leakId,
        type: 'err',
        icon: 'fa-tint',
        title: (l.zoneName || '') + ' ' + (l.pipeSegment || '管段') + ' 泄漏预警',
        desc: '置信度 ' + Math.round((l.confidence || 0) * 100) + '% · 峰值噪声 ' + (l.peakNoiseDb != null ? l.peakNoiseDb : '—') + ' dB',
        time: relTime(l.locatedAt),
      })
    })
    const abn = devs.filter((d) => d.isAbnormal)
    abn.forEach((d) => {
      list.push({
        id: 'dev-' + d.deviceId,
        type: 'warn',
        icon: 'fa-chart-line',
        title: (d.deviceName || d.deviceId) + ' ' + (d.abnormalType && d.abnormalType !== 'NONE' ? d.abnormalType : '读数异常'),
        desc: '压力 ' + (d.avgPress != null ? Number(d.avgPress).toFixed(3) : '—') + ' MPa · 流量 ' + (d.avgFlow != null ? Number(d.avgFlow).toFixed(1) : '—') + ' m³/h',
        time: relTime(d.collectTime),
      })
    })
    alarms.value = list
    kpi.leakN = leaks.length
    kpi.abnormalN = abn.length
    kpi.alarmTotal = list.length
    kpi.alarmDesc = leaks.length + ' 泄漏 · ' + abn.length + ' 预警'

    // 产销差率（进水量加权口径），副值为超标分区数
    kpi.overLimit = bals.filter((b) => b.isOverLimit).length
    let si = 0, sa = 0
    bals.forEach((b) => {
      if (b.totalInflow != null && Number(b.totalInflow) > 0) {
        si += Number(b.totalInflow)
        sa += Number(b.balanceAmount || 0)
      }
    })
    if (si > 0) kpi.balanceRate = (sa / si) * 100
    else if (bals.length && bals[0].balanceRate != null) kpi.balanceRate = Number(bals[0].balanceRate)
    else kpi.balanceRate = null
    kpi.balDesc = (hasLiveBals ? '实时 · ' : '汇总 · ') +
      (kpi.overLimit > 0 ? (kpi.overLimit + ' 个分区超标') : '各分区正常')

    // DMA 分���卡片
    zones.value = (zoneList || []).map((z) => {
      const zd = devs.filter((d) => d.zoneId === z.zoneId)
      const zn = leaks.filter((l) => l.zoneId === z.zoneId).length
      const zb = bals.find((b) => b.zoneId === z.zoneId)
      return {
        code: z.zoneCode || '',
        name: (z.zoneName || '').replace(/DMA$/, ''),
        desc: typeSummary(zd),
        devices: zd.length,
        alarms: zn,
        alarmColor: zn > 0 ? '#D64545' : '#1E9E6A',
        rate: zb && zb.balanceRate != null ? Number(zb.balanceRate).toFixed(1) + '%' : '—',
        rateColor: zb && zb.isOverLimit ? '#D64545' : '#1E9E6A',
      }
    })

    // hero 副标题：真实管网概览
    heroSub.value = '管网 ' + (ov.pipeSegments || []).length + ' 段 · 设备 ' + devs.length + ' 台 · 漏点 ' + leaks.length + ' 处 · 点击进入'
  } else {
    // 管网聚合失败：告警 / 分区 / 产销差全部置空并标明「未取到」。
    // 绝不让空列表配上绿色对勾冒充"一切正常"——这是演示时最危险的一种假象。
    alarms.value = []
    zones.value = []
    kpi.alarmTotal = null
    kpi.alarmDesc = '数据未取到'
    kpi.leakN = null
    kpi.abnormalN = null
    kpi.balanceRate = null
    kpi.overLimit = null
    kpi.balDesc = '数据未取到'
    heroSub.value = '管网概览未取到 · 点击进入'
  }
}

function goChart() {
  uni.navigateTo({ url: '/pages/chart/chart' })
}

onMounted(async () => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }
  await loadMini(true)
})

onReady(() => {
  initSpark()
})

onShow(() => {
  // 每次进入首页刷新概览数据（KPI / 分区 / 告警）
  loadOverview()
  // 首次 onShow 早于 onMounted，此时还没设备 id，交给 onMounted 首载
  if (miniDevId) loadMini(false)
  startMiniPoll()
})

onHide(() => stopMiniPoll())
onUnmounted(() => stopMiniPoll())

const quicks = [
  { name: '管网GIS', icon: 'fa-map-marked-alt', fn: () => uni.switchTab({ url: '/pages/gis/gis' }) },
  { name: '抢修工单', icon: 'fa-clipboard-list', fn: () => uni.switchTab({ url: '/pages/order/order' }) },
  { name: '漏损统计', icon: 'fa-chart-bar', fn: () => { uni.setStorageSync('dataSub', 'leak'); uni.switchTab({ url: '/pages/data/data' }) } },
  { name: '压力调度', icon: 'fa-cogs', fn: () => { uni.setStorageSync('dataSub', 'pressure'); uni.switchTab({ url: '/pages/data/data' }) } },
]

function onBell() {
  if (kpi.alarmTotal > 0) uni.showToast({ title: kpi.alarmTotal + ' 条实时告警', icon: 'none' })
  else uni.showToast({ title: '当前无告警', icon: 'none' })
}
function onScreen() { uni.switchTab({ url: '/pages/gis/gis' }) }
function goMe() { uni.switchTab({ url: '/pages/me/me' }) }
function goGis() { uni.switchTab({ url: '/pages/gis/gis' }) }
function goDevice() { uni.navigateTo({ url: '/pages/device/device' }) }
function goAlarm() { uni.navigateTo({ url: '/pages/alarm/alarm' }) }
function goOrderPending() { uni.setStorageSync('orderFilter', 'pending'); uni.switchTab({ url: '/pages/order/order' }) }
function goDataLeak() { uni.setStorageSync('dataSub', 'leak'); uni.switchTab({ url: '/pages/data/data' }) }
function onAlarmTap(a) { uni.showToast({ title: a.title, icon: 'none' }) }

/**
 * 顶部连接异常条的点击动作。
 * 连不上后端最常见的原因是「校园网 DHCP 换了 IP」，而改地址的入口在**登录页底部**——
 * 也不能只把这个入口放在「我的 → 关于系统」里（连不上时那个页面未必进得去）。
 */
function onConnErrTap() {
  uni.showModal({
    title: '后端数据未取到',
    content: '常见原因：\n① 电脑上的后端没启动\n② 手机与电脑不在同一个 WiFi\n③ 校园网 IP 变了，需要改「服务器地址」\n\n当前地址：' + apiBase(),
    confirmText: '去改地址',
    cancelText: '知道了',
    success: (r) => { if (r.confirm) uni.navigateTo({ url: '/pages/login/login' }) },
  })
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .6; }

/* 连接异常提示条：后端数据没取到时出现，全成功即消失 */
.conn-err { display: flex; align-items: flex-start; gap: 12rpx; margin: 8rpx 0 20rpx; padding: 18rpx 22rpx; border-radius: 20rpx; background: #FDECEA; border: 1rpx solid #F3C3BD; }
.ce-ic { font-size: 30rpx; color: #D93025; margin-top: 3rpx; }
.ce-t { flex: 1; font-size: 24rpx; line-height: 1.55; color: #B3261E; font-weight: 700; }

/* 「未取到」态：压掉空态原本的绿色/灰色，改成告警红 —— 避免被读成"没问题" */
.alarm-empty.err-txt { color: #D93025; }
.zone-empty.err-txt { color: #D93025; font-weight: 700; }

/* 头部 */
.head { display: flex; align-items: flex-start; justify-content: space-between; padding: 16rpx 4rpx 28rpx; }
.hi { font-size: 44rpx; font-weight: 800; letter-spacing: .5rpx; color: $ink; display: block; }
.hi-name { color: $brand-primary; }
.sub { font-size: 24rpx; color: $ink-3; margin-top: 8rpx; display: block; }
.head-r { display: flex; gap: 18rpx; align-items: center; }
.icon-btn { width: 80rpx; height: 80rpx; border-radius: 26rpx; background: $surface; display: flex; align-items: center; justify-content: center; position: relative; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.06); font-size: 34rpx; color: $ink-2; }
.icon-btn .dot { position: absolute; top: 14rpx; right: 16rpx; width: 14rpx; height: 14rpx; border-radius: 50%; background: #D64545; border: 3rpx solid $surface; }
.avatar { width: 80rpx; height: 80rpx; border-radius: 26rpx; background: $brand-primary; color: #fff; display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: 32rpx; }

/* 大屏横幅 */
.hero { background: linear-gradient(135deg, #C9441F, #A83617); border-radius: 32rpx; padding: 36rpx 40rpx; color: #fff; display: flex; align-items: center; justify-content: space-between; box-shadow: 0 20rpx 44rpx -12rpx rgba(201,68,31,.4); }
.hero-title { font-size: 36rpx; font-weight: 800; display: block; letter-spacing: .5rpx; }
.hero-sub { font-size: 23rpx; opacity: .88; display: block; margin-top: 8rpx; }
.hero-go { width: 70rpx; height: 70rpx; border-radius: 22rpx; background: rgba(255,255,255,.2); display: flex; align-items: center; justify-content: center; font-size: 30rpx; }

/* KPI */
.kpis { display: grid; grid-template-columns: 1fr 1fr; gap: 20rpx; margin: 26rpx 0; }
.kpi { background: $surface; border-radius: 28rpx; padding: 28rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); }
.kpi-l { font-size: 24rpx; color: $ink-3; display: block; }
.kpi-v { font-size: 48rpx; font-weight: 800; margin-top: 10rpx; display: block; color: $ink; }
.kpi-v.ok { color: #1E9E6A; } .kpi-v.warn { color: #E6A23C; } .kpi-v.err { color: #D64545; }
.kpi-d { font-size: 22rpx; color: $ink-3; margin-top: 6rpx; display: block; }

/* 实时流量压力 · 概览卡 */
.mini { background: $surface; border-radius: 28rpx; padding: 26rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); position: relative; overflow: hidden; }
.mini::after { content: ''; position: absolute; left: 0; top: 0; bottom: 0; width: 6rpx; background: $brand-primary; }
.mini-h { display: flex; align-items: center; justify-content: space-between; margin-bottom: 20rpx; }
.mini-t { font-size: 26rpx; font-weight: 800; color: $ink; }
.live { display: flex; align-items: center; gap: 8rpx; background: #E8F5EF; padding: 4rpx 14rpx; border-radius: 30rpx; }
.live-d { width: 10rpx; height: 10rpx; border-radius: 50%; background: #1E9E6A; }
.live-t { font-size: 19rpx; font-weight: 700; color: #1E9E6A; }

.mini-vals { display: flex; gap: 16rpx; margin-bottom: 18rpx; }
.mv { flex: 1; background: #FAF7F2; border-radius: 20rpx; padding: 18rpx 20rpx; }
.mv-k { display: flex; align-items: center; gap: 8rpx; font-size: 20rpx; color: $ink-3; }
.mv-d { width: 12rpx; height: 12rpx; border-radius: 4rpx; }
.mv-v { font-size: 38rpx; font-weight: 800; color: $ink; display: block; margin-top: 8rpx; line-height: 1.1; }
.mv-u { font-size: 19rpx; font-weight: 700; color: $ink-3; }
.mv-na { font-size: 22rpx; font-weight: 700; color: $ink-3; display: block; margin-top: 12rpx; }

.spark { height: 88rpx; margin-bottom: 16rpx; }
.spark-cv { width: 100%; height: 88rpx; display: block; }

.mini-f { display: flex; align-items: center; justify-content: space-between; font-size: 19rpx; color: $ink-3; }
.mini-more { display: flex; align-items: center; gap: 6rpx; color: $brand-primary; font-weight: 700; }
.mini-arrow { font-size: 18rpx; }
.num { font-variant-numeric: tabular-nums; }

/* 区块标题 */
.sec-t { display: flex; align-items: center; justify-content: space-between; margin: 32rpx 4rpx 20rpx; }
.sec-t text:first-child { font-size: 30rpx; font-weight: 800; color: $ink; }
.more { font-size: 24rpx; color: $brand-primary; font-weight: 600; }

/* 分区 */
.zones { white-space: nowrap; width: 100%; }
.zone { display: inline-block; width: 44%; margin-right: 20rpx; background: $surface; border-radius: 28rpx; padding: 28rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); vertical-align: top; }
.zone-name { font-size: 28rpx; font-weight: 800; color: $ink; }
.zone-code { font-size: 20rpx; color: $ink-3; margin-left: 10rpx; }
.zone-st { font-size: 21rpx; color: $ink-3; margin-top: 6rpx; display: block; white-space: normal; }
.zone-row { display: flex; gap: 20rpx; margin-top: 22rpx; }
.zone-cell { flex: 1; }
.zone-k { font-size: 20rpx; color: $ink-3; display: block; }
.zone-val { font-size: 32rpx; font-weight: 800; margin-top: 4rpx; display: block; color: $ink; }
.zone-empty { display: inline-block; color: $ink-3; font-size: 24rpx; padding: 40rpx 10rpx; }

/* 告警 */
.alarm { display: flex; gap: 22rpx; align-items: center; padding: 26rpx; background: $surface; border-radius: 24rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 18rpx; }
.alarm-ico { width: 78rpx; height: 78rpx; border-radius: 24rpx; display: flex; align-items: center; justify-content: center; font-size: 32rpx; flex-shrink: 0; }
.alarm-ico.err { background: #FBEAEA; color: #D64545; }
.alarm-ico.warn { background: #FBF1E2; color: #E6A23C; }
.alarm-ico.off { background: #EFEAE3; color: #B0A99F; }
.alarm-m { flex: 1; min-width: 0; }
.alarm-title { font-size: 27rpx; font-weight: 700; color: $ink; display: block; }
.alarm-desc { font-size: 22rpx; color: $ink-3; margin-top: 6rpx; display: block; }
.alarm-t { font-size: 22rpx; color: $ink-3; flex-shrink: 0; }
.alarm-empty { display: flex; align-items: center; justify-content: center; gap: 14rpx; padding: 48rpx 0; color: #1E9E6A; font-size: 25rpx; background: $surface; border-radius: 24rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); }
.alarm-empty-ic { font-size: 32rpx; }

/* 快捷入口 */
.grid4 { display: flex; flex-wrap: wrap; gap: 18rpx; }
.quick { width: calc(25% - 14rpx); background: $surface; border-radius: 24rpx; padding: 26rpx 8rpx; text-align: center; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); }
.quick-ic { font-size: 38rpx; color: $brand-primary; display: block; }
.quick-n { font-size: 22rpx; color: $ink-2; margin-top: 14rpx; display: block; font-weight: 600; }
.bottom-safe { width: 100%; }
</style>
