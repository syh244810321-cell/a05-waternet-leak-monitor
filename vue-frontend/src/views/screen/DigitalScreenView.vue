<script setup lang="ts">
/**
 * 数字孪生大屏（独立全屏页，路由 /screen）。
 *
 * 设计原则：**只读消费现有 API，业务逻辑零改动。**
 *   实时遥测  → useDashboardWs()（WebSocket，失败自动降级 HTTP 轮询）
 *   设备/工单 → /api/device/statistics、/api/order/statistics
 *   管网一张图 → /api/gis/overview（管段、漏点、DMA 平衡）
 *   应急态势  → /api/emergency/active
 *
 * 三维场景（数据库管段 + 天地图 + 地面透明度）交给 PipeScene 组件，
 * 本页只负责把业务数据排进大屏版式。
 */
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import PipeScene from '@/components/screen/PipeScene.vue'
import { PIPE_NET_SCALE } from '@/utils/geo'
import { useDashboardWs } from '@/composables/useDashboardWs'
import { allReadingsStale, type StalenessInput } from '@/utils/freshness'
import { fetchDeviceStatistics, fetchDeviceList } from '@/api/device'
import { fetchOrderStatistics } from '@/api/order'
import { fetchGisOverview, fetchEmergencyActive } from '@/api/gis'
import { fetchZmqStatus } from '@/api/zmq'
import type { DeviceResponse, DeviceStatisticsResponse } from '@/types/device'
import type { GisOverviewResponse } from '@/types/gis'
import type { EmergencyActiveState } from '@/types/emergency'
import type { BaseMapKind } from '@/types/pipe'
import type { AlarmEvent, ZeroMqStatusResponse } from '@/types/zmq'

const router = useRouter()
const { snapshot, connected, usePolling } = useDashboardWs()

const deviceStats = ref<DeviceStatisticsResponse>({ total: 0, online: 0, offline: 0 })
const orderStats = ref({ total: 0, pending: 0, inProgress: 0, completed: 0 })
const devices = ref<DeviceResponse[]>([])
const overview = ref<GisOverviewResponse | null>(null)
/**
 * 管段接口是否请求失败（后端未启动 / 网络异常）。
 * loadAll 用的是 Promise.allSettled，失败的请求会被静默忽略 —— 若不单独记录，
 * "后端挂了" 和 "接口通了但库里没数据" 在界面上完全一样，排查时会被误导。
 */
const gisLoadFailed = ref(false)
const emergency = ref<EmergencyActiveState | null>(null)
const zmqStatus = ref<ZeroMqStatusResponse | null>(null)
const sceneStatus = ref('正在初始化三维场景…')
const sceneLevel = ref<'info' | 'ok' | 'error'>('info')

/**
 * 地面透明度 0~1：**数值越大地面越透明**，1 = 地面完全消失、只剩地下管网。
 *
 * 注意别和 PipeScene 的 `groundAlpha` 搞混：那个是「不透明度」，两者互为 1−x。
 * 界面上给用户的就是"透明度"，拖到 100% 应当看不到地面、露出管道 —— 这才是直觉。
 */
const qs = new URLSearchParams(window.location.search)
const clamp01 = (v: number, d: number) => (Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : d)
/**
 * 链接可带 ?trans=1（透明度）打开；也兼容旧参数 ?ground=0.35（那是不透明度）。
 *
 * 默认 0.45 是实测出来的"黄金位"：这个档位下底图街巷（胡同、路网）和彩色地下管网
 * 能同时看清，也就是"地图与地下管道一起半透明显示"的效果。
 *   调小（→0）  地面变实，偏向"纯净底图"
 *   调大（→1）  地面消失，偏向"纯净管网"（做管网专题时用）
 */
const groundTransparency = ref(
  qs.has('trans')
    ? clamp01(parseFloat(qs.get('trans') as string), 0.45)
    : qs.has('ground')
      ? clamp01(1 - parseFloat(qs.get('ground') as string), 0.45)
      : 0.45,
)
/** 传给三维场景的不透明度 = 1 − 透明度 */
const groundOpacity = computed(() => 1 - groundTransparency.value)
const showPipes = ref(true)
const showDevices = ref(true)
const showLeaks = ref(true)

/**
 * 底图类型。img=天地图影像（看真实楼顶）、vec=天地图矢量（看城市建筑轮廓+路网）、
 * grid=程序化网格。前两种都需要 VITE_TIANDITU_KEY，没有 key 时会自动退到网格。
 */
const TD_KEY = (import.meta.env.VITE_TIANDITU_KEY ?? '').trim()
const hasTdKey = !!TD_KEY
const baseMap = ref<BaseMapKind>((qs.get('basemap') as BaseMapKind) || 'img')
/** 自动巡航也可由 URL 打开，便于演示/嵌入：/screen?ground=0&rotate=1 */
const autoRotate = ref(qs.get('rotate') === '1')

const sceneRef = ref<InstanceType<typeof PipeScene> | null>(null)
const chartRef = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null

const clock = ref('')
let clockTimer: ReturnType<typeof setInterval> | null = null
let refreshTimer: ReturnType<typeof setInterval> | null = null

const telemetry = computed(() => {
  if (snapshot.value?.deviceReadings?.length) return snapshot.value.deviceReadings
  return overview.value?.deviceReadings ?? []
})

/**
 * 实时预警清单 —— 直接取实时快照（WebSocket 推 / 轮询兜底）里的 AI 告警。
 *
 * 每条告警都带 `candidatePipes`（Python 算法输出的候选管段 Top-K，如 P-2 / P-4），
 * 而这几段管子在三维场景里**本来就是画着的**（业务管段图层，来自 /api/gis/overview
 * 的 pipeSegments）。所以"点击预警 → 跳到对应管道"不需要新增任何管线：
 * 把编号交给 PipeScene.focusSegment()，它套一圈红色高亮再把相机飞过去。
 */
const alarms = computed(() => snapshot.value?.recentAlarms ?? [])

/** 一条预警能定位的管段编号（候选管段 Top-K，去空去重） */
function alarmPipeIds(a: AlarmEvent): string[] {
  const ids = (a.candidatePipes ?? []).map((p) => p.pipeId)
  return [...new Set(ids.filter((v): v is string => !!v))]
}

/** 当前被点开定位的预警（用于行高亮，让用户知道"刚才点的是哪条"） */
const activeAlarmId = ref<string | null>(null)

/**
 * 点击预警条目 → 三维场景定位到它的候选管段。
 *
 * 一条告警可能给出多个候选管段（Top-K），点整行定位 Top-1；点候选管段那几个
 * 小标签可以分别定位到对应的那一段（见模板里的 @click.stop）。
 */
function focusAlarm(a: AlarmEvent, pipeId?: string) {
  const ids = alarmPipeIds(a)
  const target = pipeId ?? ids[0]
  if (!target) {
    sceneStatus.value = `预警 ${a.deviceName || a.deviceId} 没有候选管段，无法在三维场景中定位`
    sceneLevel.value = 'error'
    return
  }
  activeAlarmId.value = a.msgId
  sceneRef.value?.focusSegment(target)
}

const leakPoints = computed(() => overview.value?.leakPoints ?? [])

/** 业务管段：交给 PipeScene 沿历史管网走线绘制（3D 端此前没有这一层） */
const pipeSegments = computed(() => overview.value?.pipeSegments ?? [])

/**
 * 推演结果：交给 PipeScene 叠加应急管段图层。
 * 此前这份数据只用来显示 KPI 数字，大屏场景里看不到爆管/停水管段。
 */
const emergencyResult = computed(() =>
  emergency.value?.active ? emergency.value.simulation ?? null : null,
)

/** 历史管网规模，由 PipeScene 加载完 /models/3dtiles/ 后通过 network 事件上报 */
const netStats = ref({ segments: 0, nodes: 0 })

/** 各类型传感器的数量，用于右列/底部说明（设备是管道上的传感器，不是管道数量） */
const devicesByType = computed(() => {
  const map = new globalThis.Map<string, number>()
  for (const d of devices.value) {
    const key = d.deviceTypeName || '未分类'
    map.set(key, (map.get(key) ?? 0) + 1)
  }
  return [...map.entries()].map(([name, count]) => ({ name, count }))
})

const zmqOk = computed(() => {
  const s = zmqStatus.value
  if (!s?.enabled) return false
  return s.connected || s.listenerThreadAlive
})

/**
 * DMA 漏损排行：按 balanceRate 倒序，取前 5。
 * 优先实时口径（recentBalance，与实时预警/热力图同源），
 * 后端没返回实时数据时回退统计周期汇总，避免大屏空白。
 */
const dmaRankLive = computed(() =>
  (overview.value?.recentBalance?.records ?? []).some((r) => r.balanceRate != null),
)
const dmaRank = computed(() => {
  const live = (overview.value?.recentBalance?.records ?? []).filter((r) => r.balanceRate != null)
  const source = live.length ? live : (overview.value?.balanceRecords ?? [])
  return [...source]
    .sort((a, b) => (b.balanceRate ?? 0) - (a.balanceRate ?? 0))
    .slice(0, 5)
})

/**
 * 上报中设备数 / 上报率。
 *
 * ⚠ 用 `reporting` 而不是 `online`：后者是数据库里的**配置开关**（device_status），
 * 采集一停它照样是满的 —— 大屏会报"100% 在线"，属于界面骗人。
 * 后端的 `reporting` 排除过期读数（阈值见 waternet.realtime.reading-ttl-seconds）。
 * 后端没升级时回退到 online，至少不会显示 0。
 */
const reporting = computed(() => deviceStats.value.reporting ?? deviceStats.value.online)

/** 上报率 */
const onlineRate = computed(() => {
  const t = deviceStats.value.total || 0
  if (!t) return '—'
  return `${Math.round((reporting.value / t) * 1000) / 10}%`
})

/** 未上报设备数（含已停用） */
const notReporting = computed(() =>
  Math.max(0, (deviceStats.value.total || 0) - reporting.value),
)

/** 设备号 → 读数（只取新鲜度判定需要的字段，见 utils/freshness） */
const telemetryMap = computed(() => {
  const m = new globalThis.Map<string, StalenessInput>()
  for (const r of telemetry.value) m.set(r.deviceId, r)
  return m
})

/**
 * 采集链路是否整体停摆（读数全部过期）。
 *
 * 用前端自算而不是后端的 `reporting`：这张图要跟着**时间流逝**变，
 * 而 `reporting` 只在 `loadAll()` 轮询时刷新。判定口径见 utils/freshness.ts。
 */
const feedDown = computed(() =>
  allReadingsStale((devices.value ?? []).map((d) => d.deviceId), telemetryMap.value),
)

function fmtTime(d = new Date()) {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function shortTime(iso: string | null | undefined) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return String(iso).slice(11, 19)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function algorithmEventLabel(eventType?: string | null): string {
  if (eventType === 'GRADUAL') return '渐进式'
  if (eventType === 'BURST') return '突发式'
  if (eventType === 'UNKNOWN') return '待确认'
  return eventType || '规则告警'
}

function evidenceLabel(evidenceType?: string | null): string {
  if (evidenceType === 'FLOW_BALANCE') return '流量平衡'
  if (evidenceType === 'PRESSURE_RESIDUAL') return '压力残差'
  if (evidenceType === 'COMBINED') return '流量平衡 + 压力残差'
  return evidenceType || '多源监测'
}

function balanceColor(rate: number | null): string {
  const v = rate ?? 0
  if (v >= 12) return '#E24B4A'
  if (v >= 8) return '#EF9F27'
  return '#5DCAA5'
}

function renderChart() {
  if (!chartRef.value) return
  if (!telemetry.value.length) {
    chart?.clear()
    return
  }
  if (!chart) chart = echarts.init(chartRef.value, undefined, { renderer: 'canvas' })

  const rows = telemetry.value.slice(0, 12)
  // 左栏窄：12 个“分区-设备类型”长标签会互相叠字，压成分区首字+设备类型（如“鄞·压力计A”），
  // 完整名称仍可在悬停 tooltip 里看到。
  const names = rows.map((r) => {
    const raw = r.deviceName || r.deviceId
    return raw.replace(/^鄞州-/, '鄞·').replace(/^海曙-/, '曙·').replace(/^奉化-/, '奉·')
  })

  chart.setOption(
    {
      backgroundColor: 'transparent',
      grid: { left: 8, right: 8, top: 26, bottom: 4, containLabel: true },
      tooltip: {
        trigger: 'axis',
        backgroundColor: 'rgba(8,24,42,0.94)',
        borderColor: '#1B3554',
        textStyle: { color: '#CFE6FF', fontSize: 11 },
      },
      legend: {
        data: ['流量 m³/h', '压力 MPa'],
        textStyle: { color: '#7FA6CC', fontSize: 11 },
        itemWidth: 10,
        itemHeight: 8,
        top: 0,
      },
      xAxis: {
        type: 'category',
        data: names,
        axisLabel: { color: '#5F7A99', fontSize: 10, rotate: 40, interval: 'auto', hideOverlap: true },
        axisLine: { lineStyle: { color: '#1B3554' } },
        axisTick: { show: false },
      },
      yAxis: [
        {
          type: 'value',
          axisLabel: { color: '#5F7A99', fontSize: 10 },
          splitLine: { lineStyle: { color: 'rgba(27,53,84,0.6)' } },
        },
        {
          type: 'value',
          axisLabel: { color: '#5F7A99', fontSize: 10 },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: '流量 m³/h',
          type: 'bar',
          barWidth: 10,
          itemStyle: { color: '#2E9EFF', borderRadius: [2, 2, 0, 0] },
          data: rows.map((r) => (r.avgFlow == null ? null : Math.round(r.avgFlow * 10) / 10)),
        },
        {
          name: '压力 MPa',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          symbol: 'circle',
          symbolSize: 5,
          lineStyle: { color: '#FFC700', width: 2 },
          itemStyle: { color: '#FFC700' },
          data: rows.map((r) => (r.avgPress == null ? null : Math.round(r.avgPress * 1000) / 1000)),
        },
      ],
    },
    true,
  )
}

async function loadAll() {
  const [dev, order, gis, emg, zmq] = await Promise.allSettled([
    fetchDeviceStatistics(),
    fetchOrderStatistics(),
    fetchGisOverview(),
    fetchEmergencyActive(),
    fetchZmqStatus(),
  ])
  if (dev.status === 'fulfilled') deviceStats.value = dev.value
  if (order.status === 'fulfilled') orderStats.value = order.value
  if (gis.status === 'fulfilled') {
    overview.value = gis.value
    gisLoadFailed.value = false
  } else {
    gisLoadFailed.value = true
  }
  if (emg.status === 'fulfilled') emergency.value = emg.value
  if (zmq.status === 'fulfilled') zmqStatus.value = zmq.value

  if (!devices.value.length) {
    try {
      devices.value = await fetchDeviceList()
    } catch {
      // 权限不足时忽略，三维场景仅展示管网
    }
  }
  await nextTick()
  renderChart()
}

function onResize() {
  chart?.resize()
}

onMounted(async () => {
  clock.value = fmtTime()
  clockTimer = setInterval(() => {
    clock.value = fmtTime()
  }, 1000)

  await loadAll()
  refreshTimer = setInterval(loadAll, 15_000)
  window.addEventListener('resize', onResize)
})

onUnmounted(() => {
  if (clockTimer) clearInterval(clockTimer)
  if (refreshTimer) clearInterval(refreshTimer)
  window.removeEventListener('resize', onResize)
  chart?.dispose()
  chart = null
})

watch(telemetry, () => renderChart(), { deep: true })
</script>

<template>
  <div class="screen-root">
    <!-- 三维场景铺满整个大屏，其余面板浮在上面 -->
    <div class="scene-layer">
      <PipeScene
        ref="sceneRef"
        :ground-alpha="groundOpacity"
        :devices="devices"
        :telemetry="telemetry"
        :leak-points="leakPoints"
        :pipe-segments="pipeSegments"
        :emergency="emergencyResult"
        :pipe-load-failed="gisLoadFailed"
        :base-map="baseMap"
        :show-pipes="showPipes"
        :show-devices="showDevices"
        :show-leaks="showLeaks"
        :auto-rotate="autoRotate"
        @status="(p) => { sceneStatus = p.text; sceneLevel = p.level }"
        @network="(p) => (netStats = p)"
      />
    </div>

    <header class="topbar">
      <div class="topbar__left">
        <span class="clock">{{ clock }}</span>
        <span class="chip" :class="zmqOk ? 'chip--ok' : 'chip--off'">
          ZMQ {{ zmqOk ? '已连接' : '未连接' }}
        </span>
        <span class="chip" :class="connected ? 'chip--ok' : 'chip--warn'">
          {{ connected ? 'WebSocket' : usePolling ? 'HTTP 轮询' : '连接中' }}
        </span>
      </div>

      <h1 class="topbar__title">智慧水务数字孪生大屏</h1>

      <div class="topbar__right">
        <span class="chip chip--dim">
          {{ reporting }} / {{ deviceStats.total }} 设备上报中
        </span>
        <button class="ghost-btn" @click="sceneRef?.resetView()">复位视角</button>
        <button class="ghost-btn" @click="router.push('/dashboard')">返回系统</button>
      </div>
    </header>

    <main class="body">
      <!-- 左列 -->
      <aside class="col">
        <section class="panel">
          <h2 class="panel__title">关键指标</h2>
          <div class="kpi-grid">
            <div class="kpi">
              <span class="kpi__label">设备总数</span>
              <span class="kpi__value">{{ deviceStats.total }}</span>
            </div>
            <div class="kpi">
              <span class="kpi__label">上报 / 上报率</span>
              <span class="kpi__value kpi__value--ok">{{ reporting }}</span>
              <span class="kpi__sub">{{ onlineRate }}</span>
            </div>
            <div class="kpi">
              <span class="kpi__label">未上报设备</span>
              <span
                class="kpi__value"
                :class="notReporting > 0 ? 'kpi__value--warn' : 'kpi__value--dim'"
              >{{ notReporting }}</span>
            </div>
            <div class="kpi">
              <span class="kpi__label">待处理工单</span>
              <span class="kpi__value kpi__value--warn">{{ orderStats.pending }}</span>
            </div>
          </div>
        </section>

        <section class="panel panel--grow panel--rel">
          <h2 class="panel__title">
            实时流量 / 压力
            <!-- 数据停了曲线会一直平线，但标题还写着"实时"——必须明说，否则会被当成"读数稳定" -->
            <span v-if="feedDown" style="margin-left:8px;font-size:12px;font-weight:400;color:#ffb020">
              · 数据已停更
            </span>
          </h2>
          <div ref="chartRef" class="chart" />
          <p v-if="!telemetry.length" class="panel__empty">
            暂无实时读数
            <span>实时快照是后端内存缓存，需 IoT 模拟器或 C++ 引擎经 ZMQ 推送后才有值</span>
          </p>
        </section>

        <section class="panel">
          <h2 class="panel__title">DMA 漏损排行<span class="panel__title-tag" :class="{ 'panel__title-tag--off': !dmaRankLive }">{{ dmaRankLive ? '实时' : '汇总' }}</span></h2>
          <ul class="rank">
            <li v-for="r in dmaRank" :key="r.zoneId">
              <span class="rank__name">{{ r.zoneName }}</span>
              <span class="rank__bar">
                <i :style="{ width: `${Math.min(100, (r.balanceRate ?? 0) * 5)}%`, background: balanceColor(r.balanceRate) }" />
              </span>
              <span class="rank__val" :style="{ color: balanceColor(r.balanceRate) }">
                {{ r.balanceRate == null ? '—' : `${r.balanceRate.toFixed(1)}%` }}
              </span>
            </li>
            <li v-if="!dmaRank.length" class="empty">暂无分区平衡数据</li>
          </ul>
        </section>
      </aside>

      <!-- 中间场景的状态浮层 -->
      <div class="scene-overlay">
        <div class="scene-chip" :class="`scene-chip--${sceneLevel}`">{{ sceneStatus }}</div>
        <div v-if="netStats.segments" class="scene-chip scene-chip--dim">
          历史管网 · {{ netStats.segments }} 段 / {{ netStats.nodes }} 个管点 ·
          整体放大 {{ PIPE_NET_SCALE }}× 落到宁波 · 埋深 15 m
        </div>
        <div v-if="devicesByType.length" class="scene-chip scene-chip--dim">
          管上传感器
          <template v-for="(t, i) in devicesByType" :key="t.name">
            <span v-if="i"> · </span>{{ t.name }} {{ t.count }}
          </template>
          · 已挂载到管网节点
        </div>
      </div>

      <!-- 右列 -->
      <aside class="col">
        <section class="panel panel--grow">
          <h2 class="panel__title">
            实时预警
            <span class="panel__badge">{{ alarms.length }}</span>
          </h2>
          <ul class="alarms">
            <li
              v-for="a in alarms.slice(0, 6)"
              :key="a.msgId"
              :class="[
                `alarms__item--${(a.leakLevel ?? 0) >= 3 ? 'danger' : 'warn'}`,
                { 'alarms__item--link': alarmPipeIds(a).length, 'alarms__item--active': activeAlarmId === a.msgId },
              ]"
              :title="alarmPipeIds(a).length ? `点击定位到候选管段 ${alarmPipeIds(a)[0]}` : '该预警没有候选管段'"
              @click="focusAlarm(a)"
            >
              <div class="alarms__head">
                <span class="alarms__dev">{{ a.deviceName || a.deviceId }}</span>
                <span class="alarms__time">{{ shortTime(a.eventTime) }}</span>
              </div>
              <div class="alarms__desc">{{ a.alarmReason || a.description || a.title }}</div>
              <div v-if="a.algorithmEventType || a.confidence != null" class="alarms__algo">
                <span class="tag">检测：{{ algorithmEventLabel(a.algorithmEventType) }}</span>
                <span v-if="a.confidence != null" class="tag">置信度 {{ Math.round(a.confidence * 100) }}%</span>
                <span v-if="a.evidenceType" class="tag">证据：{{ evidenceLabel(a.evidenceType) }}</span>
              </div>
              <div v-if="a.candidatePipes?.length" class="alarms__candidate">
                候选管段：
                <template v-for="(p, i) in a.candidatePipes" :key="`${a.msgId}-${p.pipeId ?? i}`">
                  <span v-if="i" class="alarms__sep">、</span>
                  <button
                    v-if="p.pipeId"
                    class="alarms__pipe"
                    :title="`定位到管段 ${p.pipeId}`"
                    @click.stop="focusAlarm(a, p.pipeId)"
                  >{{ p.pipeId }}</button>
                  <span v-else>—</span>
                </template>
              </div>
              <div class="alarms__foot">
                <span>{{ a.leakLocation || '位置未知' }}</span>
                <span v-if="a.orderCreated" class="tag tag--ok">已生成工单</span>
                <span v-if="a.eventType" class="tag">{{ a.eventType }}</span>
              </div>
            </li>
            <li v-if="!alarms.length" class="empty">暂无预警事件</li>
          </ul>
          <p v-if="alarms.length" class="alarms__hint">
            点击条目 → 三维场景定位到候选管段（红色高亮）；点候选管段编号可分别定位
          </p>
        </section>

        <section class="panel">
          <h2 class="panel__title">
            声波漏点定位
            <span class="panel__badge">{{ leakPoints.length }}</span>
          </h2>
          <ul class="leaks">
            <li v-for="p in leakPoints.slice(0, 4)" :key="p.leakId">
              <div class="leaks__head">
                <span class="leaks__zone">{{ p.zoneName }}</span>
                <span class="leaks__r">±{{ p.errorRadiusM }} m</span>
              </div>
              <div class="leaks__meta">
                管段 {{ p.pipeSegment }} · 置信度 {{ Math.round((p.confidence ?? 0) * 100) }}%
                <template v-if="p.peakNoiseDb != null"> · {{ p.peakNoiseDb }} dB</template>
              </div>
            </li>
            <li v-if="!leakPoints.length" class="empty">暂无漏点定位结果</li>
          </ul>
        </section>

        <section class="panel">
          <h2 class="panel__title">爆管应急态势</h2>
          <template v-if="emergency?.active">
            <div class="kpi-grid kpi-grid--2">
              <div class="kpi">
                <span class="kpi__label">关阀</span>
                <span class="kpi__value kpi__value--warn">{{ emergency.simulation?.valveCloseCount ?? 0 }}</span>
              </div>
              <div class="kpi">
                <span class="kpi__label">停水设备</span>
                <span class="kpi__value kpi__value--danger">{{ emergency.simulation?.unservedDeviceCount ?? 0 }}</span>
              </div>
            </div>
            <p class="note">
              触发源 {{ emergency.triggerSource === 'AUTO_CPP' ? 'C++ 引擎自动检测' : '手工推演' }}
              · {{ shortTime(emergency.detectedAt) }}
            </p>
            <div class="valves">
              <span v-for="v in emergency.simulation?.closedValveLabels ?? []" :key="v" class="tag tag--warn">{{ v }}</span>
            </div>
          </template>
          <p v-else class="note note--ok">当前无进行中的爆管应急态势</p>
        </section>
      </aside>
    </main>

    <footer class="bottombar">
      <div class="ctrl">
        <span class="ctrl__label">地面透明度</span>
        <input
          v-model.number="groundTransparency"
          type="range"
          min="0"
          max="1"
          step="0.01"
          class="slider"
          title="0% = 地面实体（看不到管道）；100% = 地面消失，露出地下管网"
        />
        <span class="ctrl__val">{{ Math.round(groundTransparency * 100) }}%</span>
        <span class="ctrl__hint">{{ groundTransparency >= 0.98 ? '地面已隐藏' : '100% 可露出地下管网' }}</span>
      </div>

      <span class="divider" />

      <div class="ctrl">
        <span class="ctrl__label">底图</span>
        <button class="toggle" :class="{ 'toggle--on': baseMap === 'img' }" @click="baseMap = 'img'">影像</button>
        <button class="toggle" :class="{ 'toggle--on': baseMap === 'vec' }" @click="baseMap = 'vec'">矢量建筑</button>
        <button class="toggle" :class="{ 'toggle--on': baseMap === 'grid' }" @click="baseMap = 'grid'">网格</button>
        <span v-if="!hasTdKey" class="ctrl__warn">
          未配置 VITE_TIANDITU_KEY，暂时只能显示网格 · 申请地址 cloudcenter.tianditu.gov.cn
        </span>
      </div>

      <span class="divider" />

      <div class="ctrl">
        <span class="ctrl__label">图层</span>
        <button class="toggle" :class="{ 'toggle--on': showPipes }" @click="showPipes = !showPipes">地下管网</button>
        <button class="toggle" :class="{ 'toggle--on': showDevices }" @click="showDevices = !showDevices">设备点位</button>
        <button class="toggle" :class="{ 'toggle--on': showLeaks }" @click="showLeaks = !showLeaks">漏点标注</button>
        <button class="toggle" :class="{ 'toggle--on': autoRotate }" @click="autoRotate = !autoRotate">自动巡航</button>
      </div>

      <span class="divider" />

      <div v-if="netStats.segments" class="legend">
        <span class="ctrl__label">管网</span>
        <span
          class="legend__sw"
          :style="{ background: '#13c2c2' }"
          title="离线烘焙历史管网（真实 DXF 图纸重建）"
        />
        <span class="legend__joint" />
        <span class="ctrl__label">
          历史管网 {{ netStats.segments }} 段 / {{ netStats.nodes }} 管点 ·
          放大 {{ PIPE_NET_SCALE }}× 落到宁波 ·
          彩色套管 = 业务管段，颜色 = 运行压力（蓝 欠压 → 绿 0.40 → 红 超压）
        </span>
      </div>

      <!-- 推演进行中才出现：与 2D 一张图的「爆管推演」图例同一套配色 -->
      <div v-if="emergencyResult" class="legend">
        <span class="ctrl__label">爆管推演</span>
        <span class="legend__sw" :style="{ background: '#dc2626' }" title="爆管损坏管段" />
        <span class="ctrl__label">爆管</span>
        <span class="legend__sw" :style="{ background: '#d97706' }" title="停水管段（两端断水）" />
        <span class="ctrl__label">停水</span>
        <span class="legend__sw" :style="{ background: '#64748b' }" title="关阀隔离管段" />
        <span class="ctrl__label">关阀隔离</span>
      </div>

      <span class="spacer" />
      <span class="ctrl__label">底图 © 天地图</span>
    </footer>
  </div>
</template>

<style scoped lang="scss">
// 0.82 在亮卫星底图上会透出底图纹理、文字发灰；0.92 能保住对比度又不失"浮在场景上"的观感
$panel-bg: rgba(8, 20, 36, 0.92);
$line: rgba(120, 190, 255, 0.22);
$txt: #b9cfe6;
$dim: #5f7a99;

.screen-root {
  position: relative;
  width: 100vw;
  height: 100vh;
  display: grid;
  grid-template-rows: 56px 1fr 52px;
  overflow: hidden;
  background: #04101e;
  color: $txt;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}

.scene-layer {
  position: absolute;
  inset: 0;
  z-index: 0;
}

.topbar {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 18px;
  background: linear-gradient(180deg, rgba(10, 30, 54, 0.96), rgba(6, 18, 34, 0.72));
  border-bottom: 1px solid $line;

  &__title {
    margin: 0;
    font-size: 19px;
    font-weight: 500;
    letter-spacing: 4px;
    color: #dcecff;
    text-shadow: 0 0 14px rgba(80, 160, 255, 0.55);
  }

  &__left,
  &__right {
    display: flex;
    align-items: center;
    gap: 10px;
    flex: 0 0 auto;
  }
}

.clock {
  font-size: 13px;
  color: #9fc2e0;
  font-variant-numeric: tabular-nums;
}

.chip {
  padding: 3px 9px;
  border-radius: 3px;
  font-size: 11px;
  border: 1px solid $line;
  color: $txt;
  white-space: nowrap;

  &--ok {
    color: #5dcaa5;
    border-color: rgba(93, 202, 165, 0.5);
    background: rgba(15, 110, 86, 0.24);
  }

  &--warn {
    color: #ef9f27;
    border-color: rgba(239, 159, 39, 0.5);
  }

  &--off {
    color: #e24b4a;
    border-color: rgba(226, 75, 74, 0.5);
  }

  &--dim {
    color: $dim;
  }
}

.ghost-btn {
  padding: 4px 10px;
  border-radius: 3px;
  border: 1px solid $line;
  background: rgba(20, 48, 82, 0.6);
  color: #9fc2e0;
  font-size: 12px;
  cursor: pointer;
  transition: 0.15s;

  &:hover {
    color: #fff;
    border-color: rgba(120, 190, 255, 0.6);
  }
}

.body {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: 330px minmax(0, 1fr) 330px;
  gap: 12px;
  padding: 12px;
  min-height: 0;
  pointer-events: none;
}

.col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
  pointer-events: auto;
}

.panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding: 10px 12px 12px;
  background: $panel-bg;
  border: 1px solid $line;
  border-radius: 4px;
  backdrop-filter: blur(3px);

  &--grow {
    flex: 1 1 auto;
  }

  &__title {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 0 0 8px;
    padding-left: 8px;
    font-size: 13px;
    font-weight: 500;
    color: #cfe6ff;
    border-left: 2px solid #2e9eff;
  }

  /* 排行数据口径标签：实时（近 5 分钟）/ 汇总（统计周期回退） */
  &__title-tag {
    padding: 1px 7px;
    border-radius: 9px;
    font-size: 11px;
    letter-spacing: 1px;
    color: #0ea37f;
    background: rgba(14, 163, 127, 0.14);
    border: 1px solid rgba(14, 163, 127, 0.45);

    &.panel__title-tag--off {
      color: #d9a441;
      background: rgba(217, 164, 65, 0.12);
      border-color: rgba(217, 164, 65, 0.45);
    }
  }

  &__badge {
    padding: 0 6px;
    border-radius: 8px;
    font-size: 11px;
    color: #9fc2e0;
    background: rgba(46, 158, 255, 0.2);
  }
}

.kpi-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;

  &--2 {
    margin-bottom: 8px;
  }
}

.kpi {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  background: rgba(18, 38, 63, 0.9);
  border-radius: 3px;

  &__label {
    font-size: 11px;
    color: $dim;
  }

  &__value {
    font-size: 22px;
    font-weight: 500;
    color: #e6f1fb;
    font-variant-numeric: tabular-nums;
    line-height: 1.15;

    &--ok { color: #5dcaa5; }
    &--warn { color: #ef9f27; }
    &--danger { color: #e24b4a; }
    &--dim { color: #888780; }
  }

  &__sub {
    font-size: 11px;
    color: $dim;
  }
}

.chart {
  flex: 1 1 auto;
  min-height: 130px;
}

.panel--rel {
  position: relative;
}

.panel__empty {
  position: absolute;
  inset: 40px 12px 12px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  margin: 0;
  font-size: 12px;
  color: $dim;
  text-align: center;

  span {
    font-size: 11px;
    color: #43596f;
    line-height: 1.6;
    max-width: 240px;
  }
}

.rank {
  margin: 0;
  padding: 0;
  list-style: none;

  li {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 4px 0;
    font-size: 12px;
  }

  &__name {
    flex: 0 0 92px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__bar {
    flex: 1 1 auto;
    height: 6px;
    border-radius: 3px;
    background: rgba(27, 53, 84, 0.8);
    overflow: hidden;

    i {
      display: block;
      height: 100%;
      border-radius: 3px;
    }
  }

  &__val {
    flex: 0 0 46px;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
}

.scene-overlay {
  position: relative;
  pointer-events: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  align-items: flex-start;
  padding: 4px 0;
}

.scene-chip {
  padding: 4px 9px;
  border-radius: 3px;
  font-size: 11px;
  border: 1px solid $line;
  background: rgba(6, 18, 34, 0.78);
  color: $txt;

  &--ok { color: #5dcaa5; border-color: rgba(93, 202, 165, 0.45); }
  &--error { color: #f09595; border-color: rgba(226, 75, 74, 0.5); }
  &--dim { color: #9fc2e0; }
}

.alarms,
.leaks {
  margin: 0;
  padding: 0;
  list-style: none;
  overflow-y: auto;
  min-height: 0;
}

.alarms {
  &__item--danger { border-left-color: #e24b4a !important; }
  &__item--warn { border-left-color: #ef9f27 !important; }

  /* 有候选管段的行才可点：给手型 + hover 提亮，否则用户不知道这里能点 */
  &__item--link {
    cursor: pointer;
    transition: background 0.15s, box-shadow 0.15s;

    &:hover {
      background: rgba(30, 62, 100, 0.92);
      box-shadow: inset 0 0 0 1px rgba(120, 190, 255, 0.35);
    }
  }

  /* 刚点过的那条：套一圈红边（与 3D 里那条管的高亮同色），
     避免"点完不知道定位的是哪条预警" */
  &__item--active {
    box-shadow: inset 0 0 0 1px rgba(255, 45, 45, 0.65);
  }

  li {
    margin-bottom: 8px;
    padding: 6px 8px;
    border-left: 2px solid #2e9eff;
    background: rgba(18, 38, 63, 0.72);
    border-radius: 0 3px 3px 0;
  }

  /* 候选管段编号做成按钮：一条预警常有 Top-K 多个候选，允许逐段定位 */
  &__pipe {
    padding: 0 3px;
    border: 0;
    border-bottom: 1px dashed rgba(120, 190, 255, 0.55);
    background: transparent;
    color: #85b7eb;
    font-size: 11px;
    font-family: inherit;
    cursor: pointer;

    &:hover {
      color: #ffc700;
      border-bottom-color: #ffc700;
    }
  }

  &__sep {
    color: $dim;
  }

  &__hint {
    margin: 6px 0 0;
    font-size: 11px;
    color: #43596f;
    line-height: 1.5;
  }

  &__head {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    color: #e6f1fb;
  }

  &__time {
    color: $dim;
    font-variant-numeric: tabular-nums;
  }

  &__desc {
    margin: 3px 0;
    font-size: 11px;
    color: $txt;
    line-height: 1.5;
  }

  &__algo {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin: 4px 0;
  }

  &__candidate {
    margin: 4px 0;
    font-size: 11px;
    color: #b9d6eb;
    line-height: 1.5;
    overflow-wrap: anywhere;
  }

  &__foot {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    font-size: 11px;
    color: $dim;
  }
}

.leaks {
  li {
    margin-bottom: 8px;
    padding: 6px 8px;
    background: rgba(18, 38, 63, 0.72);
    border-radius: 3px;
  }

  &__head {
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: #e6f1fb;
  }

  &__r {
    color: #9fe1cb;
  }

  &__meta {
    margin-top: 3px;
    font-size: 11px;
    color: $dim;
    line-height: 1.5;
  }
}

.tag {
  padding: 1px 6px;
  border-radius: 3px;
  font-size: 10px;
  border: 1px solid $line;
  color: $dim;

  &--ok {
    color: #5dcaa5;
    border-color: rgba(93, 202, 165, 0.45);
  }

  &--warn {
    color: #ef9f27;
    border-color: rgba(239, 159, 39, 0.45);
    margin: 0 4px 4px 0;
    display: inline-block;
  }
}

.valves {
  margin-top: 6px;
}

.note {
  margin: 0;
  font-size: 11px;
  color: $dim;
  line-height: 1.6;

  &--ok {
    color: #5dcaa5;
  }
}

.empty {
  padding: 12px 0;
  font-size: 12px;
  color: $dim;
  text-align: center;
}

.bottombar {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 18px;
  background: linear-gradient(0deg, rgba(10, 30, 54, 0.96), rgba(6, 18, 34, 0.72));
  border-top: 1px solid $line;
  overflow: hidden;
}

.ctrl {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;

  &__label {
    font-size: 11px;
    color: $dim;
    white-space: nowrap;
  }

  &__val {
    font-size: 12px;
    color: #cfe6ff;
    font-variant-numeric: tabular-nums;
    width: 38px;
  }

  &__hint {
    font-size: 11px;
    color: #43596f;
    white-space: nowrap;
  }

  &__warn {
    font-size: 11px;
    color: #ef9f27;
    white-space: nowrap;
  }
}

.slider {
  width: 150px;
  accent-color: #2e9eff;
}

.divider {
  width: 1px;
  height: 18px;
  background: $line;
  flex: 0 0 auto;
}

.toggle {
  padding: 3px 9px;
  border-radius: 3px;
  border: 1px solid rgba(120, 190, 255, 0.28);
  background: transparent;
  color: $dim;
  font-size: 11px;
  cursor: pointer;
  transition: 0.15s;

  &--on {
    color: #85b7eb;
    border-color: rgba(55, 138, 221, 0.85);
    background: rgba(46, 158, 255, 0.16);
  }
}

.legend {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;

  &__sw {
    width: 11px;
    height: 11px;
    border-radius: 2px;
    box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.28);
  }

  &__joint {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: #fff;
    margin-right: 4px;
  }
}

.spacer {
  flex: 1 1 auto;
}
</style>
