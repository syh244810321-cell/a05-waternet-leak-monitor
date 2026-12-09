<script setup lang="ts">
/**
 * 报表中心。
 *
 * 左侧是按周期归档的历史报表快照，右侧是选中报表的详情。
 * 报表由后端定时任务在周期结束后自动生成（日 05:10 / 周周一 / 月 1 日 / 年 1 月 1 日），
 * 也可以在页面上「立即生成」补跑某一期。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { ElMessage } from 'element-plus'
import { Download, Refresh } from '@element-plus/icons-vue'
import StatPills from '@/components/common/StatPills.vue'
import { downloadReport, fetchReportDetail, fetchReportList, generateReport } from '@/api/report'
import type { ReportPeriod } from '@/api/report'
import type {
  ReportContent,
  ReportExportFormat,
  ReportListItem,
  ReportPeriodType,
} from '@/types/report'

const PERIODS: { value: ReportPeriod; type: ReportPeriodType; label: string }[] = [
  { value: 'DAY', type: 1, label: '日报' },
  { value: 'WEEK', type: 2, label: '周报' },
  { value: 'MONTH', type: 3, label: '月报' },
  { value: 'YEAR', type: 4, label: '年报' },
]

const period = ref<ReportPeriod>('DAY')
const targetDate = ref<string>('')
const list = ref<ReportListItem[]>([])
const detail = ref<ReportContent | null>(null)
const activeId = ref<number | null>(null)
const loadingList = ref(false)
const loadingDetail = ref(false)
const generating = ref(false)
const exporting = ref<ReportExportFormat | null>(null)

const currentPeriod = computed(() => PERIODS.find((p) => p.value === period.value) ?? PERIODS[0])

const overview = computed(() => detail.value?.overview ?? null)

const pills = computed(() => {
  const o = overview.value
  if (!o) return []
  return [
    { label: '供水量', value: fmt(o.totalInflow), suffix: '立方米', color: '#0284c7' },
    { label: '用水量', value: fmt(o.waterUsage), suffix: '立方米', color: '#185fa5' },
    {
      label: '泄漏率',
      value: fmt(o.leakRate),
      suffix: '%',
      color: (o.leakRate ?? 0) > 12 ? '#dc2626' : '#16a34a',
    },
    {
      label: '超限分区',
      value: `${o.overLimitCount ?? 0} / ${o.zoneCount ?? 0}`,
      color: (o.overLimitCount ?? 0) > 0 ? '#d97706' : '#16a34a',
    },
    {
      label: '设备在线率',
      value: fmt(o.deviceOnlineRate),
      suffix: '%',
      color: '#16a34a',
    },
    {
      label: '设备故障率',
      value: fmt(o.faultRate),
      suffix: '%',
      color: (o.faultRate ?? 0) > 0 ? '#d97706' : '#16a34a',
    },
    { label: '工单完成率', value: fmt(o.orderCompletionRate), suffix: '%', color: '#722ed1' },
    {
      label: '夜间疑似漏损',
      value: o.nightRiskCount ?? 0,
      suffix: '个分区',
      color: (o.nightRiskCount ?? 0) > 0 ? '#dc2626' : '#16a34a',
    },
  ]
})

/* ---------------- 趋势图 ---------------- */
const trendRef = ref<HTMLDivElement | null>(null)
let trendChart: echarts.ECharts | null = null

function renderTrend() {
  const t = detail.value?.trend
  if (!trendRef.value) return
  if (!trendChart) trendChart = echarts.init(trendRef.value)
  if (!t || !t.labels.length) {
    trendChart.clear()
    return
  }
  trendChart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { data: ['供水量', '用水量', '泄漏率'], top: 0, textStyle: { fontSize: 11 } },
    grid: { left: 56, right: 52, top: 34, bottom: 28 },
    xAxis: { type: 'category', data: t.labels, axisLabel: { fontSize: 11 } },
    yAxis: [
      { type: 'value', name: '水量', axisLabel: { fontSize: 11 } },
      { type: 'value', name: '泄漏率%', axisLabel: { fontSize: 11 }, splitLine: { show: false } },
    ],
    series: [
      {
        name: '供水量',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: t.inflow,
        lineStyle: { width: 2, color: '#185fa5' },
        itemStyle: { color: '#185fa5' },
      },
      {
        name: '用水量',
        type: 'line',
        smooth: true,
        symbol: 'none',
        data: t.waterUsage,
        lineStyle: { width: 2, color: '#16a34a' },
        itemStyle: { color: '#16a34a' },
      },
      {
        name: '泄漏率',
        type: 'line',
        smooth: true,
        symbol: 'none',
        yAxisIndex: 1,
        data: t.leakRate,
        lineStyle: { width: 2, color: '#dc2626' },
        itemStyle: { color: '#dc2626' },
      },
    ],
  })
}

/* ---------------- 数据加载 ---------------- */
async function loadList() {
  loadingList.value = true
  try {
    list.value = await fetchReportList(currentPeriod.value.type, 100)
    if (list.value.length && !list.value.some((r) => r.reportId === activeId.value)) {
      await selectReport(list.value[0].reportId)
    } else if (!list.value.length) {
      detail.value = null
      activeId.value = null
    }
  } catch {
    ElMessage.error('报表列表加载失败')
  } finally {
    loadingList.value = false
  }
}

async function selectReport(reportId: number) {
  activeId.value = reportId
  loadingDetail.value = true
  try {
    detail.value = await fetchReportDetail(reportId)
    await nextTick()
    renderTrend()
  } catch {
    ElMessage.error('报表详情加载失败')
  } finally {
    loadingDetail.value = false
  }
}

async function handleGenerate() {
  generating.value = true
  try {
    const record = await generateReport(period.value, targetDate.value || undefined)
    ElMessage.success(`已生成：${record.title}`)
    await loadList()
    await selectReport(record.reportId)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成失败')
  } finally {
    generating.value = false
  }
}

async function handleExport(format: ReportExportFormat) {
  if (!activeId.value) return
  exporting.value = format
  try {
    const res = await downloadReport(activeId.value, format)
    const blob = new Blob([res.data as BlobPart])
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${detail.value?.periodLabel ?? '报表'}-${detail.value?.periodStart ?? ''}.${format}`
    link.click()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('导出失败，请检查后端是否可用')
  } finally {
    exporting.value = null
  }
}

/* ---------------- 工具 ---------------- */
function fmt(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined) return '—'
  return Number(v).toLocaleString('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

function signed(v: number | null | undefined, suffix = ''): string {
  if (v === null || v === undefined) return '—'
  const s = v > 0 ? '+' : ''
  return `${s}${fmt(v)}${suffix}`
}

function deltaClass(v: number | null | undefined, invert = false): string {
  if (v === null || v === undefined || v === 0) return 'delta--flat'
  const worse = invert ? v < 0 : v > 0
  return worse ? 'delta--bad' : 'delta--good'
}

const resizeHandler = () => trendChart?.resize()

watch(period, async () => {
  activeId.value = null
  detail.value = null
  await loadList()
})

onMounted(async () => {
  await loadList()
  window.addEventListener('resize', resizeHandler)
})

onUnmounted(() => {
  window.removeEventListener('resize', resizeHandler)
  trendChart?.dispose()
  trendChart = null
})
</script>

<template>
  <div class="page-container">
    <div class="page-header">
      <div>
        <h2>报表中心</h2>
        <p class="page-desc">
          用水量 · 泄漏率 · 设备故障率等核心指标，按日 / 周 / 月 / 年自动归档，支持导出 Excel 与 PDF
        </p>
      </div>
      <div class="header-actions">
        <el-radio-group v-model="period">
          <el-radio-button v-for="p in PERIODS" :key="p.value" :value="p.value">
            {{ p.label }}
          </el-radio-button>
        </el-radio-group>
        <el-date-picker
          v-model="targetDate"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="默认取当前期"
          style="width: 150px"
        />
        <el-button type="primary" :icon="Refresh" :loading="generating" @click="handleGenerate">
          立即生成
        </el-button>
      </div>
    </div>

    <StatPills v-if="pills.length" :pills="pills" />

    <div class="report-layout">
      <!-- 左：历史报表 -->
      <div v-loading="loadingList" class="page-card report-list">
        <div class="section-header">
          <h3>{{ currentPeriod.label }}历史</h3>
          <span class="hint">{{ list.length }} 份</span>
        </div>
        <div v-if="list.length" class="report-list__body">
          <button
            v-for="item in list"
            :key="item.reportId"
            class="report-item"
            :class="{ 'report-item--active': item.reportId === activeId }"
            @click="selectReport(item.reportId)"
          >
            <span class="report-item__title">{{ item.title }}</span>
            <span class="report-item__summary">{{ item.summary }}</span>
            <span class="report-item__time">生成于 {{ item.createTime?.replace('T', ' ') }}</span>
          </button>
        </div>
        <el-empty v-else description="该周期还没有报表，点「立即生成」补一份" />
      </div>

      <!-- 右：报表详情 -->
      <div v-loading="loadingDetail" class="page-card report-detail">
        <template v-if="detail">
          <div class="section-header">
            <h3>{{ detail.periodStart }} ~ {{ detail.periodEnd }} {{ detail.periodLabel }}</h3>
            <div class="export-actions">
              <el-button
                size="small"
                :icon="Download"
                :loading="exporting === 'xlsx'"
                @click="handleExport('xlsx')"
              >
                导出 Excel
              </el-button>
              <el-button
                size="small"
                type="danger"
                plain
                :icon="Download"
                :loading="exporting === 'pdf'"
                @click="handleExport('pdf')"
              >
                导出 PDF
              </el-button>
            </div>
          </div>

          <!-- 指标卡 -->
          <div class="metric-grid">
            <div class="metric">
              <span class="metric__label">供水量</span>
              <span class="metric__value">{{ fmt(overview?.totalInflow) }}<i>m³</i></span>
            </div>
            <div class="metric">
              <span class="metric__label">用水量</span>
              <span class="metric__value">{{ fmt(overview?.waterUsage) }}<i>m³</i></span>
            </div>
            <div class="metric">
              <span class="metric__label">泄漏量</span>
              <span class="metric__value">{{ fmt(overview?.leakAmount) }}<i>m³</i></span>
            </div>
            <div class="metric">
              <span class="metric__label">泄漏率</span>
              <span class="metric__value metric__value--warn">{{ fmt(overview?.leakRate) }}<i>%</i></span>
            </div>
            <div class="metric">
              <span class="metric__label">设备在线率</span>
              <span class="metric__value">{{ fmt(overview?.deviceOnlineRate) }}<i>%</i></span>
            </div>
            <div class="metric">
              <span class="metric__label">设备故障率</span>
              <span class="metric__value">{{ fmt(overview?.faultRate) }}<i>%</i></span>
            </div>
            <div class="metric">
              <span class="metric__label">工单完成率</span>
              <span class="metric__value">{{ fmt(overview?.orderCompletionRate) }}<i>%</i></span>
            </div>
            <div class="metric">
              <span class="metric__label">平均处理时长</span>
              <span class="metric__value">{{ fmt(overview?.avgRepairHours) }}<i>小时</i></span>
            </div>
          </div>

          <!-- 环比 -->
          <div v-if="detail.comparison" class="compare-row">
            <span class="compare-row__label">环比 {{ detail.comparison.previousRange }}</span>
            <span :class="deltaClass(detail.comparison.leakRateDelta)">
              泄漏率 {{ signed(detail.comparison.leakRateDelta, ' 个百分点') }}
            </span>
            <span :class="deltaClass(detail.comparison.inflowDeltaRate)">
              供水量 {{ signed(detail.comparison.inflowDeltaRate, '%') }}
            </span>
            <span :class="deltaClass(detail.comparison.waterUsageDeltaRate)">
              用水量 {{ signed(detail.comparison.waterUsageDeltaRate, '%') }}
            </span>
          </div>

          <!-- 趋势 -->
          <div class="chart-block">
            <div class="section-header"><h3>区间趋势</h3></div>
            <div ref="trendRef" class="trend-chart" />
          </div>

          <!-- 分区明细 -->
          <div class="table-block">
            <div class="section-header"><h3>分区明细</h3></div>
            <el-table :data="detail.zones" size="small" border stripe>
              <el-table-column prop="zoneName" label="分区" min-width="110" />
              <el-table-column label="供水量" min-width="110" align="right">
                <template #default="{ row }">{{ fmt(row.totalInflow) }}</template>
              </el-table-column>
              <el-table-column label="用水量" min-width="110" align="right">
                <template #default="{ row }">{{ fmt(row.waterUsage) }}</template>
              </el-table-column>
              <el-table-column label="泄漏率" min-width="90" align="right">
                <template #default="{ row }">
                  <span :class="{ 'text-warn': (row.leakRate ?? 0) > 12 }">
                    {{ fmt(row.leakRate) }}%
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="超限" width="70" align="center">
                <template #default="{ row }">
                  <el-tag v-if="row.overLimit" type="danger" size="small">是</el-tag>
                  <el-tag v-else type="success" size="small">否</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="夜间最小流量" min-width="120" align="right">
                <template #default="{ row }">{{ fmt(row.nightMinFlow) }}</template>
              </el-table-column>
              <el-table-column label="疑似漏损" width="90" align="center">
                <template #default="{ row }">
                  <el-tag v-if="row.nightRisk" type="warning" size="small">是</el-tag>
                  <span v-else>—</span>
                </template>
              </el-table-column>
              <el-table-column label="故障设备" width="90" align="center">
                <template #default="{ row }">{{ row.faultDeviceCount ?? 0 }}</template>
              </el-table-column>
            </el-table>
          </div>

          <!-- 要点 -->
          <div v-if="detail.highlights.length" class="highlight-block">
            <div class="section-header"><h3>要点与建议</h3></div>
            <ul>
              <li v-for="(line, i) in detail.highlights" :key="i">{{ line }}</li>
            </ul>
          </div>
        </template>
        <el-empty v-else description="请选择左侧报表，或点「立即生成」创建一份" />
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.report-layout {
  display: grid;
  grid-template-columns: 300px 1fr;
  gap: 16px;
  align-items: start;
}

.report-list {
  padding: 16px;
}

.report-list__body {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 70vh;
  overflow-y: auto;
}

.report-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  background: transparent;
  text-align: left;
  cursor: pointer;
  transition: all 0.15s;

  &:hover {
    border-color: var(--el-color-primary-light-5);
    background: var(--el-color-primary-light-9);
  }

  &--active {
    border-color: var(--el-color-primary);
    background: var(--el-color-primary-light-9);
  }
}

.report-item__title {
  font-size: 13px;
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.report-item__summary {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.5;
}

.report-item__time {
  font-size: 11px;
  color: var(--el-text-color-placeholder);
}

.report-detail {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.export-actions {
  display: flex;
  gap: 8px;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
}

.metric {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
}

.metric__label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.metric__value {
  font-size: 17px;
  font-weight: 500;
  color: var(--el-text-color-primary);

  i {
    margin-left: 3px;
    font-size: 11px;
    font-style: normal;
    color: var(--el-text-color-secondary);
  }

  &--warn {
    color: #dc2626;
  }
}

.compare-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
  font-size: 12px;
}

.compare-row__label {
  color: var(--el-text-color-secondary);
}

.delta--good {
  color: #16a34a;
}

.delta--bad {
  color: #dc2626;
}

.delta--flat {
  color: var(--el-text-color-secondary);
}

.text-warn {
  color: #dc2626;
}

.trend-chart {
  width: 100%;
  height: 240px;
}

.chart-block,
.table-block,
.highlight-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.highlight-block ul {
  margin: 0;
  padding-left: 18px;

  li {
    font-size: 13px;
    line-height: 1.9;
    color: var(--el-text-color-regular);
  }
}
</style>
