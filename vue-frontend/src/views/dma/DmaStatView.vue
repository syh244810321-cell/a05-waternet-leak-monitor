<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import * as echarts from 'echarts'
import OlMapView from '@/components/gis/OlMapView.vue'
import StatPills from '@/components/common/StatPills.vue'
import { fetchBalanceAll, fetchRecentBalance } from '@/api/dma'
import { fetchDeviceList } from '@/api/device'
import type { BalanceAllResult, BalanceSingleResult, RecentBalanceResult } from '@/types/dma'
import type { DeviceResponse } from '@/types/device'

/**
 * 漏损统计分析 —— 仪表环 + 双联布局。
 *
 * 与原版差异：
 *   1. KPI 压成页头胶囊条，平均产销差率升级为带警戒线的仪表环
 *   2. 主区 8/4 双栏：左热力图，右漏损排行条形图（超标红显）
 *   3. 明细表支持展开行：行内嵌进/售水量对比条
 */
const loading = ref(false)
const period = ref<'DAY' | 'WEEK' | 'MONTH'>('DAY')
const result = ref<BalanceAllResult | null>(null)
const devices = ref<DeviceResponse[]>([])
const recent = ref<RecentBalanceResult | null>(null)

let refreshTimer: ReturnType<typeof setInterval> | null = null

/**
 * 实时口径（与热力图同一条 SQL：近 5 分钟、10 秒分桶、表计齐全才算）。
 * 有实时数据时，仪表环和排行都跟随它，保证三个面板数字完全对应；
 * 采集停止或数据过期（45 秒内无完整桶）时自动回退统计周期口径。
 */
const liveRows = computed(() => (recent.value?.records ?? []).filter((r) => r.balanceRate != null))
const hasLive = computed(() => liveRows.value.length > 0)

/** 后端已带出近 5 分钟水量字段时，明细表才可切换实时口径（旧版后端回退统计周期） */
const liveDetailReady = computed(() => liveRows.value.some((r) => r.totalInflow != null))

/** 明细表数据源：日统计 + 实时窗口齐全 → 跟随实时（与热力图同源）；否则统计周期 */
const detailLive = computed(() => hasLive.value && liveDetailReady.value && period.value === 'DAY')
const detailRows = computed(() =>
  detailLive.value ? liveRows.value : (result.value?.records ?? []),
)

/** 平均产销差率：各分区算术平均，无数据时返回 null 以显示占位符 */
const avgRate = computed(() => {
  const rows = hasLive.value ? liveRows.value : (result.value?.records ?? []).filter((r) => r.balanceRate != null)
  if (!rows.length) return null
  return rows.reduce((sum, r) => sum + (r.balanceRate ?? 0), 0) / rows.length
})

/** 全网进水量合计（m³，统计周期口径） */
const totalInflow = computed(() =>
  (result.value?.records ?? []).reduce((sum, r) => sum + (r.totalInflow ?? 0), 0),
)

/** 实时口径进水量合计（近 5 分钟，m³） */
const liveInflowTotal = computed(() =>
  detailRows.value.reduce((sum, r) => sum + (r.totalInflow ?? 0), 0),
)

const detailOverCount = computed(() => detailRows.value.filter((r) => r.isOverLimit).length)

/** 千分位，进水量动辄上万，裸数字很难读 */
function fmt(n: number): string {
  return n.toLocaleString('zh-CN')
}

/* ---------- KPI 胶囊（跟随明细表口径：实时优先，回退统计周期） ---------- */
const kpiPills = computed(() => [
  { label: '分区总数', value: result.value?.totalZones ?? 0, color: '#185fa5' },
  {
    label: '损耗超标',
    value: detailOverCount.value,
    color: detailOverCount.value > 0 ? '#dc2626' : '#16a34a',
  },
  detailLive.value
    ? { label: '近 5 分钟进水量', value: fmt(liveInflowTotal.value), color: '#0284c7', suffix: 'm³' }
    : { label: '全网进水量', value: fmt(totalInflow.value), color: '#0284c7', suffix: 'm³' },
])

/* ---------- 仪表环 ---------- */
const gaugeRef = ref<HTMLDivElement | null>(null)
let gaugeChart: echarts.ECharts | null = null

const limitRate = computed(() => recent.value?.threshold ?? 10)

function renderGauge() {
  if (!gaugeRef.value) return
  if (!gaugeChart) gaugeChart = echarts.init(gaugeRef.value)
  const rate = avgRate.value ?? 0
  gaugeChart.setOption({
    series: [
      {
        type: 'gauge',
        startAngle: 210,
        endAngle: -30,
        min: 0,
        max: 40,
        splitNumber: 4,
        radius: '96%',
        center: ['50%', '58%'],
        axisLine: {
          lineStyle: {
            width: 12,
            color: [
              [Math.min(limitRate.value / 40, 0.85), '#16a34a'],
              [0.85, '#d97706'],
              [1, '#dc2626'],
            ],
          },
        },
        pointer: {
          length: '58%',
          width: 4,
          itemStyle: { color: '#0f172a' },
        },
        axisTick: { show: false },
        splitLine: { show: false },
        axisLabel: { show: false },
        anchor: { show: true, size: 8, itemStyle: { color: '#0f172a' } },
        title: { show: true, offsetCenter: [0, '72%'], fontSize: 12, color: '#94a3b8' },
        detail: {
          valueAnimation: true,
          offsetCenter: [0, '38%'],
          fontSize: 24,
          fontWeight: 600,
          formatter: (v: number) => `${v.toFixed(2)}%`,
          color: rate > limitRate.value ? '#dc2626' : '#0f172a',
        },
        data: [{ value: rate, name: '平均产销差率' }],
      },
    ],
  })
}

/* ---------- 漏损排行 ---------- */
const rankRef = ref<HTMLDivElement | null>(null)
let rankChart: echarts.ECharts | null = null

function renderRank() {
  const periodRows = (result.value?.records ?? []).filter((r) => r.balanceRate != null)
  const rows = [...(hasLive.value ? liveRows.value : periodRows)]
    .sort((a, b) => (b.balanceRate ?? 0) - (a.balanceRate ?? 0))
  if (!rankRef.value || !rows.length) return
  if (!rankChart) rankChart = echarts.init(rankRef.value)
  rankChart.setOption({
    grid: { left: 8, right: 44, top: 6, bottom: 6, containLabel: true },
    xAxis: { type: 'value', show: false },
    yAxis: {
      type: 'category',
      data: rows.map((r) => r.zoneName),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#64748b', fontSize: 12 },
      inverse: true,
    },
    series: [
      {
        type: 'bar',
        data: rows.map((r) => ({
          value: r.balanceRate,
          itemStyle: {
            color: r.isOverLimit ? '#dc2626' : '#185fa5',
            borderRadius: [0, 4, 4, 0],
          },
        })),
        barWidth: 12,
        label: {
          show: true,
          position: 'right',
          formatter: '{c}%',
          color: '#334155',
          fontSize: 11,
        },
      },
    ],
  })
}

async function loadData() {
  loading.value = true
  try {
    const [balance, deviceList, live] = await Promise.all([
      fetchBalanceAll(period.value),
      devices.value.length ? Promise.resolve(devices.value) : fetchDeviceList(),
      fetchRecentBalance().catch(() => null),
    ])
    result.value = balance
    recent.value = live
    if (!devices.value.length) {
      devices.value = deviceList
    }
    await nextTick()
    renderGauge()
    renderRank()
  } finally {
    loading.value = false
  }
}

/** 展开行内嵌：进/售水量对比条 */
function barWidth(row: BalanceSingleResult, key: 'totalInflow' | 'totalTerminal' | 'balanceAmount'): string {
  const max = Math.max(row.totalInflow ?? 0, row.totalTerminal ?? 0, Math.abs(row.balanceAmount ?? 0), 1)
  return `${Math.max((Math.abs(row[key] ?? 0) / max) * 100, 2)}%`
}

onMounted(() => {
  loadData()
  refreshTimer = setInterval(loadData, 30_000)
})

onUnmounted(() => {
  if (refreshTimer) clearInterval(refreshTimer)
  gaugeChart?.dispose()
  rankChart?.dispose()
  gaugeChart = null
  rankChart = null
})
</script>

<template>
  <div class="page-container">
    <div class="page-header">
      <div>
        <h2>漏损统计分析</h2>
        <p class="page-desc">查看各分区近期产销差，以及日、周、月统计</p>
      </div>
      <el-radio-group v-model="period" @change="loadData">
        <el-radio-button value="DAY">日</el-radio-button>
        <el-radio-button value="WEEK">周</el-radio-button>
        <el-radio-button value="MONTH">月</el-radio-button>
      </el-radio-group>
    </div>

    <StatPills :pills="kpiPills" />

    <div class="dma-duo">
      <!-- 左：热力图 -->
      <div v-loading="loading" class="page-card heatmap-card">
        <div class="section-header">
          <h3>漏损实时热力图</h3>
          <span class="hint">近 5 分钟实时 · 每 30 秒刷新</span>
        </div>
        <div class="heatmap-legend">
          <span><i class="heat-key heat-key--normal" /> 正常</span>
          <span><i class="heat-key heat-key--over" /> 超过 {{ limitRate }}%</span>
          <span><i class="heat-key" /> 采样不足</span>
        </div>
        <div class="map-container">
          <OlMapView
            v-if="recent?.records?.length"
            :devices="devices"
            :balance-records="recent.records"
            :balance-rate-threshold="recent.threshold"
            mode="heatmap"
          />
          <el-empty v-else description="暂无近期产销差数据" />
        </div>
      </div>

      <!-- 右：仪表环 + 漏损排行 -->
      <div class="dma-side">
        <div v-loading="loading" class="page-card gauge-card">
          <div class="section-header">
            <h3>平均产销差率</h3>
            <span class="hint">{{ hasLive ? '实时口径 · 与热力图同源 · ' : '统计周期汇总 · ' }}警戒线 {{ limitRate }}%</span>
          </div>
          <div ref="gaugeRef" class="gauge-box" />
        </div>
        <div v-loading="loading" class="page-card rank-card">
          <div class="section-header">
            <h3>分区漏损排行</h3>
            <span class="hint">{{ hasLive ? '实时口径 · 与热力图同源 · ' : '统计周期汇总 · ' }}红色为超标</span>
          </div>
          <div ref="rankRef" class="rank-box" />
        </div>
      </div>
    </div>

    <!-- 明细表：可展开行 -->
    <div v-loading="loading" class="page-card table-card">
      <div class="section-header">
        <h3>分区产销差明细</h3>
        <span class="hint">
          {{ detailLive ? '实时口径 · 近 5 分钟窗口 · ' : `统计周期汇总 · 共 ${result?.totalZones ?? 0} 个分区 · ${result?.overLimitCount ?? 0} 个超标 · ` }}点击行首展开对比
        </span>
      </div>

      <el-table :data="detailRows" row-key="zoneId">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="expand-pane">
              <div class="expand-bar">
                <span class="expand-bar__label">进水量</span>
                <span class="expand-bar__track">
                  <span class="expand-bar__fill expand-bar__fill--in" :style="{ width: barWidth(row, 'totalInflow') }" />
                </span>
                <span class="expand-bar__num">{{ fmt(row.totalInflow ?? 0) }} m³</span>
              </div>
              <div class="expand-bar">
                <span class="expand-bar__label">售水量</span>
                <span class="expand-bar__track">
                  <span class="expand-bar__fill expand-bar__fill--out" :style="{ width: barWidth(row, 'totalTerminal') }" />
                </span>
                <span class="expand-bar__num">{{ fmt(row.totalTerminal ?? 0) }} m³</span>
              </div>
              <div class="expand-bar">
                <span class="expand-bar__label">产销差</span>
                <span class="expand-bar__track">
                  <span class="expand-bar__fill expand-bar__fill--diff" :style="{ width: barWidth(row, 'balanceAmount') }" />
                </span>
                <span class="expand-bar__num">{{ fmt(row.balanceAmount ?? 0) }} m³</span>
              </div>
              <p class="expand-note">
                {{ row.startTime ? `统计区间 ${row.startTime} ~ ${row.endTime}` : '近 5 分钟实时窗口' }}
              </p>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="zoneName" label="DMA 分区" width="140">
          <template #default="{ row }">
            <span class="cell-strong">{{ row.zoneName }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="totalInflow" label="进水量 (m³)" width="130" align="right">
          <template #default="{ row }">{{ fmt(row.totalInflow ?? 0) }}</template>
        </el-table-column>
        <el-table-column prop="totalTerminal" label="售水量 (m³)" width="130" align="right">
          <template #default="{ row }">{{ fmt(row.totalTerminal ?? 0) }}</template>
        </el-table-column>
        <el-table-column prop="balanceAmount" label="产销差 (m³)" width="130" align="right">
          <template #default="{ row }">{{ fmt(row.balanceAmount ?? 0) }}</template>
        </el-table-column>
        <el-table-column label="产销差率" width="150">
          <template #default="{ row }">
            <div class="rate">
              <span class="rate__num">{{ row.balanceRate != null ? row.balanceRate.toFixed(2) : '—' }}%</span>
              <span class="rate__bar">
                <span
                  class="rate__fill"
                  :class="{ 'rate__fill--over': row.isOverLimit }"
                  :style="{ width: `${Math.min(row.balanceRate ?? 0, 100)}%` }"
                />
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="row.isOverLimit ? 'danger' : 'success'" size="small" effect="light">
              {{ row.statusLabel ?? (row.isOverLimit ? '损耗超标' : '正常') }}
            </el-tag>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无产销差数据" />
        </template>
      </el-table>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;

.dma-duo {
  display: grid;
  grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr);
  gap: 16px;
  margin-bottom: 16px;
  align-items: stretch;
}

@media (max-width: 1180px) {
  .dma-duo {
    grid-template-columns: minmax(0, 1fr);
  }
}

.heatmap-card {
  margin-bottom: 0;
}

.dma-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.gauge-box {
  height: 170px;
}

.rank-card {
  flex: 1;
  display: flex;
  flex-direction: column;
}

.rank-box {
  flex: 1;
  min-height: 150px;
}

.table-card {
  padding: 18px 20px 20px;
}

.section-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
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
}

.hint {
  font-size: 12px;
  color: $text-tertiary;
}

.heatmap-legend {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  font-size: 12px;
  color: $text-secondary;
}

.heat-key {
  display: inline-block;
  width: 9px;
  height: 9px;
  border: 2px solid #64748b;
  border-radius: 50%;
}

.heat-key--normal {
  border-color: #1d4ed8;
}

.heat-key--over {
  border-color: #b91c1c;
}

.map-container {
  height: 360px;
}

.cell-strong {
  font-weight: 600;
  color: $text-primary;
}

/* 展开行内容 */
.expand-pane {
  padding: 6px 12px 10px 24px;
}

.expand-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;

  &__label {
    flex: 0 0 48px;
    font-size: 12px;
    color: $text-secondary;
    text-align: right;
  }

  &__track {
    flex: 1;
    max-width: 420px;
    height: 8px;
    border-radius: 4px;
    background: var(--wn-bg-inset);
    overflow: hidden;
  }

  &__fill {
    display: block;
    height: 100%;
    border-radius: 4px;
    transition: width 0.4s;

    &--in {
      background: $primary-color;
    }

    &--out {
      background: $success;
    }

    &--diff {
      background: $warning;
    }
  }

  &__num {
    font-size: 12px;
    color: $text-primary;
    font-variant-numeric: tabular-nums;
  }
}

.expand-note {
  margin: 4px 0 0 60px;
  font-size: 12px;
  color: $text-tertiary;
}

/* 产销差率：数字 + 迷你进度条 */
.rate {
  display: flex;
  flex-direction: column;
  gap: 4px;

  &__num {
    font-size: 13px;
    font-variant-numeric: tabular-nums;
    color: $text-primary;
  }

  &__bar {
    display: block;
    height: 4px;
    border-radius: 2px;
    background: var(--wn-bg-inset);
    overflow: hidden;
  }

  &__fill {
    display: block;
    height: 100%;
    border-radius: 2px;
    background: $success;
    transition: width 0.3s;

    &--over {
      background: $danger;
    }
  }
}
</style>
