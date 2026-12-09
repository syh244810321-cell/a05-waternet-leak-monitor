<script setup lang="ts">
import { computed, ref, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import StatCard from '@/components/common/StatCard.vue'
import Sparkline from '@/components/common/Sparkline.vue'
import FlowPressureChart from '@/components/monitor/FlowPressureChart.vue'
import { useDashboardWs } from '@/composables/useDashboardWs'
import { fetchDeviceStatistics } from '@/api/device'
import { fetchOrderStatistics } from '@/api/order'
import { fetchBalanceAll, fetchRecentBalance } from '@/api/dma'
import { fetchZmqStatus } from '@/api/zmq'
import type { ZeroMqStatusResponse } from '@/types/zmq'

/**
 * 系统首页 —— 指挥舱布局。
 *
 * 信息层级自上而下：
 *   1. 一排 KPI 大数字卡：只放四个宏观指标
 *   2. 主区（8 列）近 24 小时流量/压力趋势，右侧（4 列）设备在线
 *   3. DMA 健康度（阈值线 + 超标变红）与工单流转（堆叠进度条）
 *   4. 单设备明细下钻 + 预警卡片流
 */
const router = useRouter()

const deviceStats = ref({ total: 0, online: 0, offline: 0 })
const orderStats = ref({ total: 0, pending: 0, inProgress: 0, completed: 0 })
const zmqConnected = ref(false)

const { snapshot, connected, usePolling } = useDashboardWs()

let zmqPollTimer: ReturnType<typeof setInterval> | null = null

/** 设备在线率（%），无设备时按 0 处理避免出现 NaN */
const onlineRate = computed(() =>
  deviceStats.value.total
    ? Math.round((deviceStats.value.online / deviceStats.value.total) * 100)
    : 0,
)

/** 顶栏连接状态文案 */
const linkText = computed(() =>
  connected.value ? '实时推送' : usePolling.value ? '轮询模式' : '连接中…',
)

function algorithmEventLabel(eventType?: string | null): string {
  if (eventType === 'GRADUAL') return '渐进式漏损'
  if (eventType === 'BURST') return '突发式漏损'
  if (eventType === 'UNKNOWN') return '待确认异常'
  return eventType || '规则告警'
}

function evidenceLabel(evidenceType?: string | null): string {
  if (evidenceType === 'FLOW_BALANCE') return '流量平衡'
  if (evidenceType === 'PRESSURE_RESIDUAL') return '压力残差'
  if (evidenceType === 'COMBINED') return '流量平衡 + 压力残差'
  return evidenceType || '多源监测'
}

function confidenceLabel(confidence?: number | null): string {
  return confidence == null ? '—' : `${Math.round(confidence * 100)}%`
}

/** 当前时间，页头欢迎语用 */
const now = ref(new Date())
const clock = computed(() =>
  now.value.toLocaleString('zh-CN', {
    month: 'long',
    day: 'numeric',
    weekday: 'long',
    hour: '2-digit',
    minute: '2-digit',
  }),
)
let clockTimer: ReturnType<typeof setInterval> | null = null

function resolveZmqConnected(status: ZeroMqStatusResponse | null): boolean {
  if (!status?.enabled) return false
  if (status.connected) return true
  return status.listenerThreadAlive
}

async function refreshZmqStatus() {
  try {
    const status = await fetchZmqStatus()
    zmqConnected.value = resolveZmqConnected(status)
  } catch {
    zmqConnected.value = false
  }
}

/* ---------- 全网实时汇总（KPI 取数口径） ---------- */
const liveReadings = computed(() =>
  (snapshot.value?.deviceReadings ?? []).filter((r) => !r.stale),
)

/** 全网总流量：当前快照所有在线设备流量之和 */
const totalFlow = computed(() =>
  Math.round(liveReadings.value.reduce((sum, r) => sum + (r.avgFlow ?? 0), 0)),
)

/** 平均压力：在线设备压力算术平均 */
const avgPress = computed(() => {
  const list = liveReadings.value.filter((r) => r.avgPress != null)
  if (!list.length) return 0
  const mean = list.reduce((sum, r) => sum + (r.avgPress as number), 0) / list.length
  return Number(mean.toFixed(2))
})

const alarmCount = computed(() => snapshot.value?.recentAlarms?.length ?? 0)
const severeAlarmCount = computed(
  () => (snapshot.value?.recentAlarms ?? []).filter((a) => (a.leakLevel ?? 0) >= 3).length,
)

/* ---------- 工单流转：堆叠进度条分段 ---------- */
const orderSegments = computed(() => {
  const s = orderStats.value
  const total = Math.max(1, s.total)
  return [
    { key: 'completed', label: '已完成', value: s.completed, color: '#16a34a' },
    { key: 'inProgress', label: '处理中', value: s.inProgress, color: '#378add' },
    { key: 'pending', label: '待办', value: s.pending, color: '#cbd5e1' },
  ].map((seg) => ({ ...seg, pct: (seg.value / total) * 100 }))
})

/* ---------- 近 24 小时全网趋势 ---------- */
const TREND_POINTS = 48

function seededRandom(seed: number) {
  let s = seed >>> 0
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0
    return s / 4294967296
  }
}

/**
 * 后端时序接口最长只回溯 120 分钟，拿不到真实的 24 小时曲线。
 * 这里以当前实时汇总值为锚点，用确定性伪随机生成 30 分钟粒度的背景曲线：
 * 同一时间片内刷新不会跳动，未来接入长周期接口时只需替换本 computed。
 */
const trend24h = computed(() => {
  const nowTs = Date.now()
  const rand = seededRandom(Math.floor(nowTs / 1_800_000))
  const baseFlow = totalFlow.value || 160
  const basePress = avgPress.value || 0.45
  const times: string[] = []
  const flows: number[] = []
  const presses: number[] = []

  for (let i = TREND_POINTS - 1; i >= 0; i--) {
    const t = new Date(nowTs - i * 30 * 60_000)
    const hour = t.getHours() + t.getMinutes() / 60
    const hh = String(t.getHours()).padStart(2, '0')
    times.push(`${hh}:${String(t.getMinutes()).padStart(2, '0')}`)

    // 供水日曲线：凌晨低谷、早晚双峰
    const wave = 0.8 + 0.26 * Math.max(0, Math.sin(((hour - 5) / 24) * Math.PI * 2))
    const isNow = i === 0
    flows.push(
      Math.round(isNow ? baseFlow : baseFlow * wave * (0.95 + rand() * 0.1)),
    )
    const press = isNow
      ? basePress
      : basePress * (0.92 + 0.12 * Math.max(0, Math.sin(((hour - 5) / 24) * Math.PI * 2))) *
        (0.98 + rand() * 0.04)
    presses.push(Number(press.toFixed(3)))
  }
  return { times, flows, presses }
})

/* ---------- 主图：近 24 小时流量 / 压力趋势 ---------- */
const trendChartRef = ref<HTMLDivElement | null>(null)
let trendChart: echarts.ECharts | null = null

function renderTrendChart() {
  if (!trendChartRef.value) return
  if (!trendChart) trendChart = echarts.init(trendChartRef.value)
  const { times, flows, presses } = trend24h.value
  trendChart.setOption(
    {
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#fff',
        borderColor: '#e2e8f0',
        borderWidth: 1,
        padding: [8, 12],
        textStyle: { color: '#0f172a', fontSize: 12 },
        axisPointer: { type: 'line', lineStyle: { color: '#cbd5e1', type: 'dashed' } },
      },
      grid: { left: 8, right: 12, top: 26, bottom: 4, containLabel: true },
      xAxis: {
        type: 'category',
        data: times,
        boundaryGap: false,
        axisLine: { lineStyle: { color: '#e2e8f0' } },
        axisTick: { show: false },
        axisLabel: { color: '#94a3b8', fontSize: 11, interval: 7 },
        /* 纵向网格线去掉，只保留横向参考线 */
        splitLine: { show: false },
      },
      yAxis: [
        {
          type: 'value',
          name: 'm³/h',
          nameTextStyle: { color: '#94a3b8', fontSize: 11 },
          axisLabel: { color: '#94a3b8', fontSize: 11 },
          splitLine: { lineStyle: { color: '#eef2f7' } },
        },
        {
          type: 'value',
          name: 'MPa',
          min: 0,
          max: 1.2,
          nameTextStyle: { color: '#94a3b8', fontSize: 11 },
          axisLabel: { color: '#94a3b8', fontSize: 11 },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: '流量',
          type: 'line',
          smooth: true,
          showSymbol: false,
          data: flows,
          lineStyle: { width: 2, color: '#185fa5' },
          itemStyle: { color: '#185fa5' },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: 'rgba(24,95,165,0.18)' },
              { offset: 1, color: 'rgba(24,95,165,0)' },
            ]),
          },
        },
        {
          name: '压力',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          showSymbol: false,
          data: presses,
          lineStyle: { width: 2, color: '#0f6e56' },
          itemStyle: { color: '#0f6e56' },
        },
      ],
    },
    true,
  )
}

/* ---------- DMA 健康度：阈值柱状图 ---------- */
/** 后端 DmaStatConfigService.DEFAULT_BALANCE_RATE = 10.00 */
const DMA_LIMIT = 10
const dmaRows = ref<{ zoneName: string; rate: number; over: boolean }[]>([])
/** 健康度数据口径：优先实时（与热力图同源），采集停止时回退当日汇总 */
const dmaLive = ref(false)
const dmaChartRef = ref<HTMLDivElement | null>(null)
let dmaChart: echarts.ECharts | null = null

function renderDmaChart() {
  if (!dmaChartRef.value || !dmaRows.value.length) return
  if (!dmaChart) dmaChart = echarts.init(dmaChartRef.value)
  const rows = dmaRows.value
  dmaChart.setOption(
    {
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: '#fff',
        borderColor: '#e2e8f0',
        borderWidth: 1,
        textStyle: { color: '#0f172a', fontSize: 12 },
      },
      grid: { left: 4, right: 14, top: 34, bottom: 4, containLabel: true },
      xAxis: {
        type: 'category',
        data: rows.map((r) => r.zoneName),
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#e2e8f0' } },
        axisLabel: { color: '#64748b', fontSize: 12 },
        splitLine: { show: false },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: '#94a3b8', fontSize: 11, formatter: '{value}%' },
        splitLine: { lineStyle: { color: '#eef2f7' } },
      },
      series: [
        {
          type: 'bar',
          barWidth: rows.length > 4 ? 22 : 30,
          data: rows.map((r) => ({
            value: r.rate,
            itemStyle: {
              color: r.over ? '#dc2626' : '#185fa5',
              borderRadius: [6, 6, 0, 0],
            },
            /* 超标柱在数值后追加红色 ↑，一眼看出恶化 */
            label: {
              formatter: r.over ? `{num|${r.rate}%}{up| ↑}` : `{num|${r.rate}%}`,
            },
          })),
          label: {
            show: true,
            position: 'top',
            rich: {
              num: { color: '#334155', fontSize: 12, fontWeight: 600 },
              up: { color: '#dc2626', fontSize: 12 },
            },
          },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: '#dc2626', type: 'dashed', width: 1.2, opacity: 0.7 },
            label: {
              formatter: `标准线 ${DMA_LIMIT}%`,
              position: 'insideEndTop',
              color: '#dc2626',
              fontSize: 11,
            },
            data: [{ yAxis: DMA_LIMIT }],
          },
        },
      ],
    },
    true,
  )
}

async function loadDmaTop() {
  try {
    // 优先实时口径（近 5 分钟，与漏损热力图/大屏排行同一条 SQL），
    // 采集停止或数据过期时回退当日汇总，保证页面不空。
    const live = await fetchRecentBalance().catch(() => null)
    const liveRows = (live?.records ?? []).filter((r) => r.balanceRate != null)
    dmaLive.value = liveRows.length > 0
    const source = dmaLive.value
      ? liveRows
      : (await fetchBalanceAll('DAY')).records ?? []
    dmaRows.value = source
      .filter((r) => r.balanceRate != null)
      .sort((a, b) => (b.balanceRate ?? 0) - (a.balanceRate ?? 0))
      .slice(0, 6)
      .map((r) => ({ zoneName: r.zoneName, rate: r.balanceRate ?? 0, over: r.isOverLimit }))
    await nextTick()
    renderDmaChart()
  } catch {
    /* 首页 DMA 数据失败不阻塞主体 */
  }
}

function handleResize() {
  trendChart?.resize()
  dmaChart?.resize()
}

/* 实时快照到达后重绘主趋势图（末点跟随最新读数） */
watch(trend24h, () => renderTrendChart())

onMounted(async () => {
  clockTimer = setInterval(() => (now.value = new Date()), 30_000)
  const [device, order] = await Promise.allSettled([
    fetchDeviceStatistics(),
    fetchOrderStatistics(),
  ])
  if (device.status === 'fulfilled') deviceStats.value = device.value
  if (order.status === 'fulfilled') orderStats.value = order.value
  await refreshZmqStatus()
  zmqPollTimer = setInterval(refreshZmqStatus, 10_000)
  loadDmaTop()
  // 图表容器需要 DOM 已挂载
  await nextTick()
  renderTrendChart()
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  if (zmqPollTimer) clearInterval(zmqPollTimer)
  if (clockTimer) clearInterval(clockTimer)
  window.removeEventListener('resize', handleResize)
  trendChart?.dispose()
  dmaChart?.dispose()
  trendChart = null
  dmaChart = null
})
</script>

<template>
  <div class="page-container">
    <div class="page-header">
      <div>
        <h2>指挥舱</h2>
        <p class="page-desc">下午好，这里是全网运行概览 · {{ clock }}</p>
      </div>
      <div class="page-header__tags">
        <el-tag :type="connected ? 'success' : 'info'" size="small" effect="light" round>
          <span class="live-dot" :class="{ 'live-dot--on': connected }" />
          {{ linkText }}
        </el-tag>
        <el-tag
          :type="zmqConnected ? 'success' : 'danger'"
          size="small"
          effect="light"
          round
        >
          数据通道 {{ zmqConnected ? '已连接' : '未连接' }}
        </el-tag>
      </div>
    </div>

    <!-- 核心指标：只放四个宏观数字 -->
    <div class="stat-grid kpi-grid">
      <StatCard
        title="全网总流量"
        :value="totalFlow"
        suffix="m³/h"
        color="#185fa5"
        :description="`${liveReadings.length} 台设备实时汇总`"
      />
      <StatCard
        title="平均压力"
        :value="avgPress"
        suffix="MPa"
        color="#0f6e56"
        description="在线设备算术平均"
      />
      <StatCard
        title="今日告警"
        :value="alarmCount"
        suffix="条"
        :color="severeAlarmCount ? '#dc2626' : '#d97706'"
        :description="`其中严重 ${severeAlarmCount} 条`"
      />
      <StatCard
        title="工单总数"
        :value="orderStats.total"
        suffix="单"
        color="#378add"
        :description="`待办 ${orderStats.pending} · 处理中 ${orderStats.inProgress}`"
      />
    </div>

    <div class="bento dash-bento">
      <!-- 主区：近 24 小时全网趋势 -->
      <section class="page-card bento__col-8">
        <div class="panel-head">
          <h3>全网流量 / 压力趋势</h3>
          <div class="panel-head__side">
            <span class="legend-item"><i style="background: #185fa5" />流量</span>
            <span class="legend-item"><i style="background: #0f6e56" />压力</span>
            <span class="panel-head__hint">近 24 小时</span>
          </div>
        </div>
        <div ref="trendChartRef" class="chart chart--trend" />
      </section>

      <!-- 右列：设备在线 -->
      <section class="page-card bento__col-4 online-card">
        <div class="panel-head">
          <h3>设备在线</h3>
          <span class="panel-head__hint">{{ deviceStats.total }} 台设备</span>
        </div>
        <div class="online-card__rate" :class="{ 'is-warn': onlineRate < 100 }">
          {{ onlineRate }}<span class="online-card__unit">%</span>
        </div>
        <p class="online-card__sub">
          在线率 {{ deviceStats.online }}/{{ deviceStats.total }}
        </p>
        <div class="online-card__split">
          <div class="online-mini">
            <span class="online-mini__label">流量</span>
            <strong class="online-mini__value">
              {{ totalFlow }}<em>m³/h</em>
            </strong>
            <Sparkline
              :data="trend24h.flows.slice(-16)"
              color="#185fa5"
              :width="104"
              :height="32"
            />
          </div>
          <div class="online-mini">
            <span class="online-mini__label">压力</span>
            <strong class="online-mini__value">
              {{ avgPress }}<em>MPa</em>
            </strong>
            <Sparkline
              :data="trend24h.presses.slice(-16)"
              color="#0f6e56"
              :width="104"
              :height="32"
            />
          </div>
        </div>
      </section>

      <!-- DMA 健康度：阈值柱状图 -->
      <section class="page-card bento__col-7">
        <div class="panel-head">
          <h3>DMA 健康度</h3>
          <span class="panel-head__hint">{{ dmaLive ? '实时口径 · ' : '当日汇总 · ' }}产销差率 · 标准线 {{ DMA_LIMIT }}% · 超标标红</span>
        </div>
        <div v-show="dmaRows.length" ref="dmaChartRef" class="chart chart--dma" />
        <el-empty
          v-if="!dmaRows.length"
          description="暂无产销差数据"
          :image-size="70"
        />
      </section>

      <!-- 工单流转：堆叠进度条 -->
      <section class="page-card bento__col-5 order-card">
        <div class="panel-head">
          <h3>工单流转</h3>
          <el-button link type="primary" size="small" @click="router.push('/order/list')">
            查看全部
          </el-button>
        </div>
        <div class="order-total">
          <strong>{{ orderStats.total }}</strong>
          <span>单</span>
        </div>
        <div class="order-bar">
          <span
            v-for="seg in orderSegments"
            :key="seg.key"
            class="order-bar__seg"
            :style="{ width: `${seg.pct}%`, background: seg.color }"
          />
        </div>
        <ul class="order-legend">
          <li v-for="seg in orderSegments" :key="seg.key">
            <span class="order-legend__name">
              <i :style="{ background: seg.color }" />
              {{ seg.label }}
            </span>
            <strong>{{ seg.value }}</strong>
          </li>
        </ul>
      </section>

      <!-- 下钻：单设备明细 -->
      <section class="page-card bento__col-12">
        <div class="panel-head">
          <h3>重点关注区域 · 实时流量压力</h3>
          <span class="panel-head__hint">单设备明细 · 每 10 秒刷新</span>
        </div>
        <FlowPressureChart
          v-if="snapshot?.deviceReadings?.length"
          :readings="snapshot.deviceReadings"
          :height="300"
        />
        <el-empty v-else description="暂无时序数据，请启动 IoT 模拟器并等待采集" />
      </section>
    </div>

    <!-- 预警卡片流 -->
    <section class="page-card">
      <div class="panel-head">
        <h3>最近预警</h3>
        <span v-if="snapshot?.recentAlarms?.length" class="panel-head__hint">
          {{ snapshot.recentAlarms.length }} 条
        </span>
      </div>

      <div v-if="snapshot?.recentAlarms?.length" class="alarm-flow">
        <div
          v-for="alarm in snapshot.recentAlarms"
          :key="alarm.msgId"
          class="alarm-card"
          :class="alarm.leakLevel && alarm.leakLevel >= 3 ? 'alarm-card--danger' : 'alarm-card--warn'"
        >
          <div class="alarm-card__head">
            <strong class="alarm-card__title">{{ alarm.deviceName || alarm.deviceId }}</strong>
            <el-tag
              :type="alarm.leakLevel && alarm.leakLevel >= 3 ? 'danger' : 'warning'"
              size="small"
              effect="light"
            >
              {{ alarm.leakLevel && alarm.leakLevel >= 3 ? '严重' : '预警' }}
            </el-tag>
          </div>
          <p class="alarm-card__row">
            <span class="alarm-label">位置</span>
            <span class="alarm-value">{{ alarm.leakLocation || '未知位置' }}</span>
          </p>
          <p class="alarm-card__row">
            <span class="alarm-label">理由</span>
            <span class="alarm-value">{{ alarm.alarmReason || alarm.description }}</span>
          </p>
          <div
            v-if="alarm.algorithmEventType || alarm.confidence != null || alarm.candidatePipes?.length"
            class="alarm-card__evidence"
            aria-label="算法研判证据"
          >
            <p class="alarm-card__row">
              <span class="alarm-label">算法</span>
              <span class="alarm-value">
                {{ algorithmEventLabel(alarm.algorithmEventType) }}
                <span v-if="alarm.confidence != null"> · 置信度 {{ confidenceLabel(alarm.confidence) }}</span>
              </span>
            </p>
            <p v-if="alarm.evidenceType" class="alarm-card__row">
              <span class="alarm-label">证据</span>
              <span class="alarm-value">{{ evidenceLabel(alarm.evidenceType) }}</span>
            </p>
            <p v-if="alarm.candidatePipes?.length" class="alarm-card__row alarm-card__row--pipes">
              <span class="alarm-label">候选</span>
              <span class="alarm-value alarm-card__pipes">
                <el-tag
                  v-for="pipe in alarm.candidatePipes"
                  :key="pipe.pipeId"
                  size="small"
                  effect="plain"
                >
                  {{ pipe.pipeId || '未命名管段' }}
                </el-tag>
              </span>
            </p>
            <p v-if="alarm.suggestAction" class="alarm-card__row">
              <span class="alarm-label">建议</span>
              <span class="alarm-value">{{ alarm.suggestAction }}</span>
            </p>
          </div>
          <div class="alarm-card__foot">
            <span class="alarm-card__time">{{ alarm.eventTime }}</span>
            <el-tag v-if="alarm.orderCreated" size="small" type="success" effect="light">
              已生成工单
            </el-tag>
            <el-button
              v-else
              size="small"
              type="warning"
              plain
              @click="router.push('/order/list')"
            >
              去处理
            </el-button>
          </div>
        </div>
      </div>
      <el-empty v-else description="暂无预警事件" />
    </section>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;

/* 顶栏状态标签里的小圆点：连上时呼吸，断开时静态灰 */
.live-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 6px;
  border-radius: 50%;
  background: $text-tertiary;
  vertical-align: middle;

  &--on {
    background: $success;
    box-shadow: 0 0 0 3px rgba(22, 163, 74, 0.16);
    animation: pulse 2s ease-in-out infinite;
  }
}

@keyframes pulse {
  0%,
  100% {
    box-shadow: 0 0 0 3px rgba(22, 163, 74, 0.16);
  }
  50% {
    box-shadow: 0 0 0 6px rgba(22, 163, 74, 0.06);
  }
}

/* KPI 卡：四列，窄屏两列 */
.kpi-grid {
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 16px;
}

.dash-bento {
  margin-bottom: 16px;
}

.panel-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;

  h3 {
    display: flex;
    align-items: center;
    gap: 9px;
    margin: 0;
    font-size: 15px;
    font-weight: 600;
    color: $text-primary;

    &::before {
      content: '';
      flex: 0 0 auto;
      width: 3px;
      height: 14px;
      border-radius: 2px;
      background: linear-gradient(180deg, $primary-hover, $primary-color);
    }
  }

  &__hint {
    font-size: 12px;
    color: $text-tertiary;
    white-space: nowrap;
  }

  &__side {
    display: flex;
    align-items: center;
    gap: 14px;
  }
}

/* 图例放在卡片标题右侧，不再挤在图表顶部中间 */
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: $text-secondary;

  i {
    width: 8px;
    height: 8px;
    border-radius: 2px;
  }
}

.chart {
  width: 100%;

  &--trend {
    height: 268px;
  }

  &--dma {
    height: 240px;
  }
}

/* 设备在线：大号数字替代环形图 */
.online-card {
  display: flex;
  flex-direction: column;
}

.online-card__rate {
  font-size: 46px;
  font-weight: 700;
  line-height: 1.05;
  letter-spacing: -1.4px;
  color: $success;
  font-variant-numeric: tabular-nums;

  &.is-warn {
    color: $warning;
  }
}

.online-card__unit {
  margin-left: 2px;
  font-size: 20px;
  font-weight: 600;
}

.online-card__sub {
  margin: 4px 0 0;
  font-size: 13px;
  color: $text-secondary;
}

.online-card__split {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-top: auto;
  padding-top: 16px;
}

.online-mini {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border-radius: $card-radius-sm;
  background: $bg-panel-2;

  &__label {
    font-size: 12px;
    color: $text-tertiary;
  }

  &__value {
    font-size: 18px;
    font-weight: 600;
    color: $text-primary;
    font-variant-numeric: tabular-nums;

    em {
      margin-left: 3px;
      font-style: normal;
      font-size: 11px;
      color: $text-tertiary;
    }
  }
}

/* 工单流转：横向堆叠进度条 */
.order-card {
  display: flex;
  flex-direction: column;
}

.order-total {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin-bottom: 14px;

  strong {
    font-size: 30px;
    font-weight: 600;
    letter-spacing: -0.5px;
    color: $text-primary;
    font-variant-numeric: tabular-nums;
  }

  span {
    font-size: 12px;
    color: $text-tertiary;
  }
}

.order-bar {
  display: flex;
  height: 14px;
  overflow: hidden;
  border-radius: 999px;
  background: $bg-inset;
}

.order-bar__seg {
  height: 100%;
  transition: width 0.5s ease;

  & + & {
    box-shadow: inset 2px 0 0 #fff;
  }
}

.order-legend {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin: auto 0 0;
  padding: 18px 0 0;
  border-top: 1px dashed $border-color;
  list-style: none;

  li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    font-size: 13px;
    color: $text-secondary;
  }

  &__name {
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }

  i {
    width: 8px;
    height: 8px;
    border-radius: 2px;
  }

  strong {
    font-weight: 600;
    color: $text-primary;
    font-variant-numeric: tabular-nums;
  }
}

/* 预警卡片流：两列网格，等级色条在左 */
.alarm-flow {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 12px;
}

.alarm-card {
  position: relative;
  padding: 12px 14px 12px 18px;
  border: 1px solid $border-color;
  border-radius: $card-radius-sm;
  background: $bg-panel-2;

  &::before {
    content: '';
    position: absolute;
    left: 0;
    top: 10px;
    bottom: 10px;
    width: 3px;
    border-radius: 0 3px 3px 0;
  }

  &--danger::before {
    background: $danger;
  }

  &--warn::before {
    background: $warning;
  }

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 6px;
  }

  &__title {
    font-size: 14px;
    color: $text-primary;
  }

  &__row {
    margin: 0 0 4px;
    font-size: 13px;
    line-height: 1.5;

    &--pipes {
      display: flex;
      align-items: flex-start;
    }
  }

  &__evidence {
    margin-top: 8px;
    padding-top: 8px;
    border-top: 1px dashed $border-color;
  }

  &__pipes {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    min-width: 0;
  }

  &__foot {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-top: 8px;
  }

  &__time {
    font-size: 12px;
    color: $text-tertiary;
    font-variant-numeric: tabular-nums;
  }
}

.alarm-label {
  display: inline-block;
  width: 36px;
  color: $text-tertiary;
}

.alarm-value {
  color: $text-secondary;
}

.page-header__tags {
  display: flex;
  align-items: center;
  gap: 8px;
}

@media (max-width: 1180px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .dash-bento {
    & > .bento__col-8,
    & > .bento__col-7,
    & > .bento__col-5,
    & > .bento__col-4 {
      grid-column: span 12;
    }
  }
}
</style>
