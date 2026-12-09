<script setup lang="ts">
/**
 * Sparkline —— 极简迷你趋势图（纯 SVG，无依赖）。
 *
 * 用在 KPI 胶囊 / 表格行 / 详情面板里，一眼看出"最近是升是降"。
 * 传一组数值，渲染面积折线；可选末点圆点与涨跌色。
 *
 * 可选阈值线：传 low / high 后，会在图内画出虚线（压力上下限），
 * 配合 domainMin / domainMax 固定纵轴刻度，阈值线才有意义。
 * 不传时行为与旧版完全一致（按数据自适应纵轴）。
 */
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    data: number[]
    width?: number
    height?: number
    /** 线与面积主色 */
    color?: string
    /** 虚线阈值（如分区压力下限） */
    low?: number
    /** 虚线阈值（如分区压力上限） */
    high?: number
    /** 固定纵轴下界（不传则按数据自适应） */
    domainMin?: number
    domainMax?: number
  }>(),
  { width: 96, height: 28, color: '#185fa5' },
)

const uid = `spark-${Math.random().toString(36).slice(2, 9)}`

const domain = computed(() => {
  if (props.data.length === 0) return { min: 0, max: 1 }
  const min = props.domainMin ?? Math.min(...props.data)
  const max = props.domainMax ?? Math.max(...props.data)
  return { min, max: max - min || 1 }
})

const padY = 3

function yOf(value: number) {
  const span = domain.value.max - domain.value.min || 1
  return padY + (1 - (value - domain.value.min) / span) * (props.height - padY * 2)
}

const pts = computed(() => {
  const data = props.data
  if (data.length < 2) return ''
  const innerW = props.width - 4
  return data
    .map((v, i) => {
      const x = 2 + (i / (data.length - 1)) * innerW
      return `${x.toFixed(1)},${yOf(v).toFixed(1)}`
    })
    .join(' ')
})

const lastPoint = computed(() => {
  const arr = pts.value.split(' ')
  return arr[arr.length - 1] ?? null
})

const areaPath = computed(() => {
  if (!pts.value) return ''
  const [lx] = (lastPoint.value ?? '0,0').split(',')
  return `M2,${props.height - 1} L${pts.value.split(' ').join(' L')} L${lx},${props.height - 1} Z`
})

const yLow = computed(() => Math.min(props.height - 0.5, Math.max(0.5, yOf(props.low ?? 0))))
const yHigh = computed(() => Math.min(props.height - 0.5, Math.max(0.5, yOf(props.high ?? 0))))
</script>

<template>
  <svg
    v-if="data.length >= 2"
    :width="width"
    :height="height"
    :viewBox="`0 0 ${width} ${height}`"
    class="sparkline"
    aria-hidden="true"
  >
    <defs>
      <linearGradient :id="uid" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" :stop-color="color" stop-opacity="0.22" />
        <stop offset="100%" :stop-color="color" stop-opacity="0" />
      </linearGradient>
    </defs>
    <path :d="areaPath" :fill="`url(#${uid})`" />
    <line
      v-if="low !== undefined"
      x1="1"
      :x2="width - 1"
      :y1="yLow"
      :y2="yLow"
      :stroke="color"
      stroke-opacity="0.5"
      stroke-width="1"
      stroke-dasharray="3 3"
    />
    <line
      v-if="high !== undefined"
      x1="1"
      :x2="width - 1"
      :y1="yHigh"
      :y2="yHigh"
      :stroke="color"
      stroke-opacity="0.5"
      stroke-width="1"
      stroke-dasharray="3 3"
    />
    <polyline
      :points="pts"
      fill="none"
      :stroke="color"
      stroke-width="1.5"
      stroke-linejoin="round"
      stroke-linecap="round"
    />
    <circle
      v-if="lastPoint"
      :cx="lastPoint.split(',')[0]"
      :cy="lastPoint.split(',')[1]"
      r="2.2"
      :fill="color"
    />
  </svg>
</template>

<style scoped>
.sparkline {
  display: block;
}
</style>
