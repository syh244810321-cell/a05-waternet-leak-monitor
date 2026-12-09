<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted, computed } from 'vue'
import * as echarts from 'echarts'
import type { DeviceReading } from '@/types/zmq'
import { DATA_SOURCE } from '@/types/zmq'
import type { IotTimeseriesPoint } from '@/types/iot'
import { fetchIotTimeseries, fetchIotChartDevices } from '@/api/iot'

const props = withDefaults(
  defineProps<{
    readings: DeviceReading[]
    /** 图表高度（px），首页下钻卡传更紧凑的值 */
    height?: number
  }>(),
  { height: 360 },
)

const chartRef = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null
let refreshTimer: ReturnType<typeof setInterval> | null = null

const selectedDeviceId = ref('')
const chartDevices = ref<Array<{ deviceId: string; deviceName: string; zoneName?: string }>>([])
const points = ref<IotTimeseriesPoint[]>([])
const loading = ref(false)

/** 可选设备：优先 API 列表，WebSocket 快照兜底 */
const deviceOptions = computed(() => {
  if (chartDevices.value.length > 0) {
    return chartDevices.value.map((d) => ({
      value: d.deviceId,
      label: d.zoneName ? `${d.deviceName}（${d.zoneName}）` : d.deviceName,
    }))
  }
  return props.readings
    .filter((r) => isIotLiveReading(r) && (r.avgFlow != null || r.avgPress != null))
    .map((r) => ({
      value: r.deviceId,
      label: r.deviceName ?? r.deviceId,
    }))
})

function isIotLiveReading(live: DeviceReading) {
  return live.dataSource === DATA_SOURCE.MQTT || live.dataSource === DATA_SOURCE.MODBUS
}

function timestamp(value: string) {
  return Date.parse(value.replace(' ', 'T'))
}

function mergeLivePoint(live: DeviceReading | undefined) {
  if (!live || !selectedDeviceId.value || !isIotLiveReading(live)) return
  const time = live.collectTime ?? live.receivedAt
  if (!time) return

  const last = points.value[points.value.length - 1]
  const receivedTime = timestamp(time)
  const lastTime = last ? timestamp(last.collectTime) : -Infinity
  if (!Number.isFinite(receivedTime) || receivedTime < lastTime) return
  if (receivedTime === lastTime) {
    points.value = [
      ...points.value.slice(0, -1),
      {
        collectTime: time,
        flowValue: live.avgFlow,
        pressValue: live.avgPress,
      },
    ]
  } else {
    const next = [
      ...points.value,
      { collectTime: time, flowValue: live.avgFlow, pressValue: live.avgPress },
    ]
    points.value = next.length > 120 ? next.slice(-120) : next
  }
  renderChart()
}

async function loadChartDevices() {
  try {
    chartDevices.value = await fetchIotChartDevices()
    if (!selectedDeviceId.value && chartDevices.value.length > 0) {
      selectedDeviceId.value = chartDevices.value[0].deviceId
    }
  } catch {
    // 权限不足或无数据时由 readings 兜底
  }
}

async function loadTimeseries() {
  const deviceId = selectedDeviceId.value
  if (!deviceId) return
  loading.value = true
  try {
    const res = await fetchIotTimeseries(deviceId, 10)
    if (deviceId !== selectedDeviceId.value) return
    const samples = new Map<number, IotTimeseriesPoint>()
    for (const point of res.points ?? []) {
      const time = timestamp(point.collectTime)
      if (Number.isFinite(time)) samples.set(time, point)
    }
    points.value = [...samples.entries()].sort(([a], [b]) => a - b).map(([, point]) => point)
    mergeLivePoint(props.readings.find((r) => r.deviceId === deviceId))
    renderChart()
  } finally {
    if (deviceId === selectedDeviceId.value) loading.value = false
  }
}

function timeLabel(time: string) {
  return time.length >= 16 ? time.slice(11, 16) : time
}

function renderChart() {
  if (!chartRef.value) return
  if (!chart) chart = echarts.init(chartRef.value)

  const times = points.value.map((p) => p.collectTime)
  const flows = points.value.map((p) => p.flowValue)
  const presses = points.value.map((p) => p.pressValue)
  const minuteStarts = times.flatMap((time, index) =>
    index === 0 || timeLabel(time) !== timeLabel(times[index - 1]!) ? [index] : [],
  )
  const labelStep = Math.max(1, Math.ceil(minuteStarts.length / 8))
  const labelIndices = new Set(minuteStarts.filter((_, index) => index % labelStep === 0))

  chart.setOption({
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: '#cbd5e1', type: 'dashed' } },
      backgroundColor: '#fff',
      borderColor: '#e2e8f0',
      borderWidth: 1,
      textStyle: { color: '#0f172a', fontSize: 12 },
    },
    legend: {
      data: ['流量(m³/h)', '压力(MPa)'],
      top: 0,
      right: 0,
      itemWidth: 14,
      itemHeight: 8,
      textStyle: { fontSize: 11, color: '#64748b' },
    },
    grid: { left: 8, right: 8, bottom: 4, top: 48, containLabel: true },
    xAxis: {
      type: 'category',
      data: times,
      boundaryGap: false,
      axisLine: { lineStyle: { color: '#e2e8f0' } },
      axisTick: { show: false },
      /* 纵向网格线太密，去掉，只保留横向参考线 */
      splitLine: { show: false },
      axisLabel: {
        interval: (index: number) => labelIndices.has(index),
        hideOverlap: true,
        color: '#94a3b8',
        fontSize: 11,
        formatter: timeLabel,
      },
    },
    yAxis: [
      {
        type: 'value',
        name: '流量',
        nameGap: 10,
        min: 0,
        max: 500,
        nameTextStyle: { color: '#94a3b8', fontSize: 11 },
        axisLabel: { color: '#94a3b8', fontSize: 11 },
        splitLine: { lineStyle: { color: '#eef2f7' } },
      },
      {
        type: 'value',
        name: '压力',
        nameGap: 10,
        min: 0,
        max: 1.6,
        nameTextStyle: { color: '#94a3b8', fontSize: 11 },
        axisLabel: { color: '#94a3b8', fontSize: 11 },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '流量(m³/h)',
        type: 'line',
        smooth: true,
        showSymbol: times.length <= 24,
        data: flows,
        itemStyle: { color: '#185fa5' },
        areaStyle: { color: 'rgba(22,119,255,0.08)' },
      },
      {
        name: '压力(MPa)',
        type: 'line',
        smooth: true,
        yAxisIndex: 1,
        showSymbol: times.length <= 24,
        data: presses,
        itemStyle: { color: '#16a34a' },
      },
    ],
  })
}

function handleResize() {
  chart?.resize()
}

watch(selectedDeviceId, () => {
  loadTimeseries()
})

watch(
  () => props.readings,
  (readings) => {
    mergeLivePoint(readings.find((r) => r.deviceId === selectedDeviceId.value))
    if (!selectedDeviceId.value && deviceOptions.value.length > 0) {
      selectedDeviceId.value = deviceOptions.value[0].value
    }
  },
  { deep: true },
)

onMounted(async () => {
  await loadChartDevices()
  if (!selectedDeviceId.value && deviceOptions.value.length > 0) {
    selectedDeviceId.value = deviceOptions.value[0].value
  } else {
    await loadTimeseries()
  }
  refreshTimer = setInterval(loadTimeseries, 10_000)
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  if (refreshTimer) clearInterval(refreshTimer)
  window.removeEventListener('resize', handleResize)
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="chart-panel">
    <div class="chart-toolbar">
      <el-select
        v-model="selectedDeviceId"
        placeholder="选择监测设备"
        filterable
        style="width: 280px"
      >
        <el-option
          v-for="opt in deviceOptions"
          :key="opt.value"
          :label="opt.label"
          :value="opt.value"
        />
      </el-select>
      <span class="hint">近 10 分钟时序 · 每 10 秒自动刷新 · WebSocket 实时追加点</span>
    </div>
    <div
      v-loading="loading"
      ref="chartRef"
      class="flow-chart"
      :style="{ height: `${height}px` }"
    />
    <el-empty v-if="!loading && points.length === 0 && selectedDeviceId" description="暂无时序数据，请启动 IoT 模拟器" />
  </div>
</template>

<style scoped>
.chart-panel {
  position: relative;
}

.chart-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.hint {
  font-size: 12px;
  color: var(--wn-text-2);
}

.flow-chart {
  width: 100%;
}
</style>
