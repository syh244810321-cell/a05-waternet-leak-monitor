<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import Sparkline from '@/components/common/Sparkline.vue'
import StatCard from '@/components/common/StatCard.vue'
import { fetchIotChartDevices, fetchIotTimeseries } from '@/api/iot'
import {
  fetchGlobalPressure,
  fetchZonePressurePage,
  updateGlobalPressure,
  updateZonePressure,
  updateZonePressureStatus,
  resetGlobalPressure,
  resetZonePressure,
} from '@/api/pressure'
import type { GlobalPressureResponse, ZonePressureResponse } from '@/api/pressure'

/**
 * 压力调度配置 —— 浅色控制台风格。
 *
 * 左侧：安全压力区间色带 + 双滑块 + 轻量输入框；
 * 右侧：分区参数表，每行带 24h 迷你走势（虚线为上下限）；
 * 顶部：一排白底统计卡，交代「总分区 / 正常 / 冲突 / 停用」。
 */
const auth = useAuthStore()
const loading = ref(false)
const globalConfig = ref<GlobalPressureResponse | null>(null)
const zoneList = ref<ZonePressureResponse[]>([])
const allZones = ref<ZonePressureResponse[]>([])
const zoneTotal = ref(0)
const zoneQuery = reactive({ page: 1, size: 10 })
/** 刚保存成功的分区，用于行内 ✔ 微标 + 整行浅绿闪一下 */
const savedZoneId = ref<number | null>(null)

const globalForm = reactive({
  globalUpper: 0,
  globalLower: 0,
  fluctuateTol: 0,
})

const canEdit = computed(() => auth.hasPerm('btn:pressure:config-edit'))
const canToggle = computed(() => auth.hasPerm('api:pressure:status-update'))
const canReset = computed(() => auth.hasPerm('btn:pressure:reset'))

/** 双滑块：两个把手对应下限 / 上限（0~1.6 MPa，刻度 0.01） */
const bandRange = computed<number[]>({
  get: () => [globalForm.globalLower, globalForm.globalUpper],
  set: (val) => {
    const [lower, upper] = val
    globalForm.globalLower = Number(lower.toFixed(2))
    globalForm.globalUpper = Number(upper.toFixed(2))
  },
})

/** 表单与已保存配置是否有差异 */
const globalDirty = computed(() => {
  const saved = globalConfig.value
  if (!saved) return false
  return (
    Math.abs(saved.globalUpper - globalForm.globalUpper) > 1e-6 ||
    Math.abs(saved.globalLower - globalForm.globalLower) > 1e-6 ||
    Math.abs(saved.fluctuateTol - globalForm.fluctuateTol) > 1e-6
  )
})

/** 分区阈值是否与全局冲突（上限>全局上限 或 下限<全局下限） */
function zoneConflict(row: ZonePressureResponse): boolean {
  return row.zoneUpper > globalForm.globalUpper || row.zoneLower < globalForm.globalLower
}

/** 顶部统计：以全量分区为准，避免分页导致数字跳动 */
const stats = computed(() => {
  const list = allZones.value
  return {
    total: zoneTotal.value || list.length,
    normal: list.filter((z) => z.zoneStatus && !zoneConflict(z)).length,
    conflict: list.filter((z) => z.zoneStatus && zoneConflict(z)).length,
    off: list.filter((z) => !z.zoneStatus).length,
  }
})

/** 从近 2 小时内读取最近 120 条设备压力读数；无读数时不绘制曲线。 */
const zoneTrends = ref<Record<number, number[]>>({})
const zoneTrendSources = ref<Record<number, string>>({})

async function loadTrends() {
  try {
    const devices = await fetchIotChartDevices()
    const results = await Promise.allSettled(zoneList.value.map(async (zone) => {
      const candidates = devices.filter((device) => device.zoneId === zone.zoneId)
      const device = candidates.find((item) => item.deviceName.includes('压力')) ?? candidates[0]
      if (!device) return { zoneId: zone.zoneId, values: [] as number[], source: '' }
      const series = await fetchIotTimeseries(device.deviceId, 120)
      const values = series.points
        .map((point) => point.pressValue)
        .filter((value): value is number => value !== null && Number.isFinite(value))
      return { zoneId: zone.zoneId, values, source: device.deviceName }
    }))
    const nextTrends: Record<number, number[]> = {}
    const nextSources: Record<number, string> = {}
    for (const result of results) {
      if (result.status !== 'fulfilled') continue
      nextTrends[result.value.zoneId] = result.value.values
      nextSources[result.value.zoneId] = result.value.source
    }
    zoneTrends.value = nextTrends
    zoneTrendSources.value = nextSources
  } catch {
    zoneTrends.value = {}
    zoneTrendSources.value = {}
  }
}

function trendDomain(row: ZonePressureResponse) {
  const span = Math.max(0.08, row.zoneUpper - row.zoneLower)
  return {
    min: Math.max(0, row.zoneLower - span * 0.35),
    max: Math.min(1.6, row.zoneUpper + span * 0.35),
  }
}

function trendColor(row: ZonePressureResponse): string {
  if (!row.zoneStatus) return '#cbd5e1'
  return zoneConflict(row) ? '#d97706' : '#16a34a'
}

function trendTitle(row: ZonePressureResponse): string {
  const source = zoneTrendSources.value[row.zoneId]
  return source
    ? `${row.zoneName}：${source} 近 2 小时内最近 120 条压力读数，虚线为 ${row.zoneLower.toFixed(2)} ~ ${row.zoneUpper.toFixed(2)} MPa`
    : `${row.zoneName}：近 2 小时暂无压力读数`
}

function rowClassName({ row }: { row: ZonePressureResponse }) {
  return savedZoneId.value === row.zoneId ? 'row--saved' : ''
}

async function loadGlobal() {
  globalConfig.value = await fetchGlobalPressure()
  Object.assign(globalForm, globalConfig.value)
}

async function loadZones() {
  loading.value = true
  try {
    const res = await fetchZonePressurePage(zoneQuery)
    zoneList.value = res.records
    zoneTotal.value = res.total
    await loadTrends()
  } finally {
    loading.value = false
  }
}

/** 统计用的全量分区（后端单页上限 100） */
async function loadOverview() {
  const res = await fetchZonePressurePage({ page: 1, size: 100 })
  allZones.value = res.records
}

async function refreshAll() {
  await Promise.all([loadZones(), loadOverview()])
}

async function saveGlobal() {
  if (globalForm.globalLower >= globalForm.globalUpper) {
    ElMessage.warning('压力下限必须小于压力上限')
    return
  }
  await updateGlobalPressure({ ...globalForm })
  ElMessage.success('全局参数已保存')
  await loadGlobal()
  await refreshAll()
}

async function resetGlobal() {
  await ElMessageBox.confirm('确定重置全局压力参数为出厂默认值？', '提示', { type: 'warning' })
  globalConfig.value = await resetGlobalPressure()
  Object.assign(globalForm, globalConfig.value)
  ElMessage.success('已重置')
  await refreshAll()
}

async function saveZone(row: ZonePressureResponse) {
  if (row.zoneLower >= row.zoneUpper) {
    ElMessage.warning(`${row.zoneName}：下限必须小于上限`)
    return
  }
  await updateZonePressure(row.zoneId, { zoneUpper: row.zoneUpper, zoneLower: row.zoneLower })
  savedZoneId.value = row.zoneId
  window.setTimeout(() => {
    if (savedZoneId.value === row.zoneId) savedZoneId.value = null
  }, 1800)
  ElMessage.success(`${row.zoneName} 参数已保存`)
  await loadOverview()
}

async function toggleZoneStatus(row: ZonePressureResponse) {
  await updateZonePressureStatus(row.zoneId, !row.zoneStatus)
  ElMessage.success(`${row.zoneName} 已${!row.zoneStatus ? '启用' : '停用'}`)
  await refreshAll()
}

async function resetZone(row: ZonePressureResponse) {
  await ElMessageBox.confirm(`确定重置分区 ${row.zoneName} 的参数？`, '提示', { type: 'warning' })
  await resetZonePressure(row.zoneId)
  ElMessage.success('已重置')
  await refreshAll()
}

onMounted(async () => {
  await loadGlobal()
  await refreshAll()
})
</script>

<template>
  <div class="page-container">
    <div class="page-header">
      <div>
        <h2>压力调度配置</h2>
        <p class="page-desc">设定全网与各 DMA 分区的压力上下限，超限将触发告警</p>
      </div>
    </div>

    <!-- 顶部概览：一排白底统计卡，交代整体健康状况 -->
    <div class="stat-grid">
      <StatCard
        title="总分区"
        :value="stats.total"
        suffix="个"
        description="纳入压力调度的 DMA 分区总数"
      />
      <StatCard
        title="配置正常"
        :value="stats.normal"
        suffix="个"
        color="#16a34a"
        description="已启用且阈值落在全局区间内"
      />
      <StatCard
        title="阈值冲突"
        :value="stats.conflict"
        suffix="个"
        color="#dc2626"
        description="分区阈值超出全局上下限"
      />
      <StatCard
        title="已停用"
        :value="stats.off"
        suffix="个"
        color="#94a3b8"
        description="当前不参与压力调度"
      />
    </div>

    <!-- 双栏：左全局参数 / 右分区表 -->
    <div class="pressure-duo">
      <section class="page-card global-card">
        <div class="section-header">
          <h3>全局压力参数</h3>
          <span class="hint">未单独配置的分区沿用这里</span>
          <el-button v-if="canReset" text class="section-header__action" @click="resetGlobal">
            重置默认
          </el-button>
        </div>

        <!-- 安全区间色带 + 双滑块 -->
        <div class="band">
          <div class="band__head">
            <span class="band__title">安全压力区间</span>
            <div class="band__values">
              <span class="band__val">下限 <b>{{ globalForm.globalLower.toFixed(2) }}</b></span>
              <span class="band__val">上限 <b>{{ globalForm.globalUpper.toFixed(2) }}</b></span>
            </div>
          </div>

          <div class="band__slider">
            <span class="band__gradient" />
            <el-slider
              v-model="bandRange"
              range
              :min="0"
              :max="1.6"
              :step="0.01"
              :show-tooltip="false"
              :disabled="!canEdit"
            />
          </div>

          <div class="band__scale">
            <span>0</span><span>0.4</span><span>0.8</span><span>1.2</span><span>1.6 MPa</span>
          </div>

          <div class="band__legend">
            <span><i class="dot dot--danger" />低于下限（欠压）</span>
            <span><i class="dot dot--ok" />安全区间</span>
            <span><i class="dot dot--danger" />高于上限（超压）</span>
          </div>
        </div>

        <div class="param-grid">
          <div class="param">
            <label>压力上限</label>
            <div class="unit-field">
              <el-input-number
                v-model="globalForm.globalUpper"
                :min="0"
                :max="1.6"
                :step="0.01"
                :precision="2"
                :controls="false"
                :disabled="!canEdit"
              />
              <span class="unit-field__unit">MPa</span>
            </div>
            <span class="param__hint">超过该值判定为超压</span>
          </div>

          <div class="param">
            <label>压力下限</label>
            <div class="unit-field">
              <el-input-number
                v-model="globalForm.globalLower"
                :min="0"
                :max="1.6"
                :step="0.01"
                :precision="2"
                :controls="false"
                :disabled="!canEdit"
              />
              <span class="unit-field__unit">MPa</span>
            </div>
            <span class="param__hint">低于该值判定为欠压</span>
          </div>

          <div class="param param--full">
            <label>
              波动容忍
              <el-tooltip
                content="瞬时压力波动落在该范围内不触发告警，用于过滤水锤、泵切换等短时抖动"
                placement="top"
              >
                <span class="help">?</span>
              </el-tooltip>
            </label>
            <div class="unit-field">
              <el-input-number
                v-model="globalForm.fluctuateTol"
                :min="0"
                :max="0.5"
                :step="0.01"
                :precision="2"
                :controls="false"
                :disabled="!canEdit"
              />
              <span class="unit-field__unit">MPa</span>
            </div>
            <span class="param__hint">瞬时波动在此范围内不告警</span>
          </div>
        </div>

        <div v-if="canEdit" class="form-actions">
          <span v-if="globalDirty" class="dirty">有未保存的修改</span>
          <el-button type="primary" @click="saveGlobal">保存全局参数</el-button>
        </div>
      </section>

      <section class="page-card table-card">
        <div class="section-header">
          <h3>分区压力参数</h3>
          <span class="hint">共 {{ zoneTotal }} 个分区 · 可单独覆盖全局阈值</span>
          <div class="legend">
            <span><i class="dot dot--ok" />正常</span>
            <span><i class="dot dot--warn" />阈值冲突</span>
            <span><i class="dot dot--off" />停用</span>
          </div>
        </div>

        <el-table
          v-loading="loading"
          :data="zoneList"
          :row-class-name="rowClassName"
          class="zone-table"
        >
          <el-table-column label="DMA 分区" min-width="168">
            <template #default="{ row }">
              <div class="zone-name">
                <span class="zone-name__text">{{ row.zoneName }}</span>
                <span v-if="zoneConflict(row) && row.zoneStatus" class="tag tag--warn">阈值冲突</span>
                <span v-else-if="!row.zoneStatus" class="tag tag--off">已停用</span>
                <span v-if="savedZoneId === row.zoneId" class="tag tag--ok">✔ 已保存</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="近期压力读数" width="164">
            <template #default="{ row }">
              <div class="trend" :title="trendTitle(row)">
                <Sparkline
                  v-if="(zoneTrends[row.zoneId]?.length ?? 0) >= 2"
                  :data="zoneTrends[row.zoneId] ?? []"
                  :width="128"
                  :height="34"
                  :low="row.zoneLower"
                  :high="row.zoneUpper"
                  :domain-min="trendDomain(row).min"
                  :domain-max="trendDomain(row).max"
                  :color="trendColor(row)"
                />
                <span v-else class="trend__empty">暂无读数</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="上限 (MPa)" width="146">
            <template #default="{ row }">
              <div class="unit-field unit-field--sm">
                <el-input-number
                  v-model="row.zoneUpper"
                  :min="0"
                  :max="1.6"
                  :step="0.01"
                  :precision="2"
                  :controls="false"
                  size="small"
                  :disabled="!canEdit"
                />
                <span class="unit-field__unit">MPa</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="下限 (MPa)" width="146">
            <template #default="{ row }">
              <div class="unit-field unit-field--sm">
                <el-input-number
                  v-model="row.zoneLower"
                  :min="0"
                  :max="1.6"
                  :step="0.01"
                  :precision="2"
                  :controls="false"
                  size="small"
                  :disabled="!canEdit"
                />
                <span class="unit-field__unit">MPa</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="启用" width="108">
            <template #default="{ row }">
              <div class="switch-cell">
                <el-switch
                  :model-value="row.zoneStatus"
                  :disabled="!canToggle"
                  @change="toggleZoneStatus(row)"
                />
                <span class="switch-cell__text" :class="{ 'is-off': !row.zoneStatus }">
                  {{ row.zoneStatus ? '已启用' : '已停用' }}
                </span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="132" fixed="right">
            <template #default="{ row }">
              <el-button v-if="canEdit" link type="primary" @click="saveZone(row)">保存</el-button>
              <el-button v-if="canReset" link @click="resetZone(row)">重置</el-button>
            </template>
          </el-table-column>

          <template #empty>
            <el-empty description="暂无分区配置" />
          </template>
        </el-table>

        <el-pagination
          v-model:current-page="zoneQuery.page"
          v-model:page-size="zoneQuery.size"
          layout="total, sizes, prev, pager, next"
          :page-sizes="[10, 20, 50]"
          :total="zoneTotal"
          @current-change="loadZones"
          @size-change="loadZones"
        />
      </section>
    </div>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;

.page-desc {
  margin: 6px 0 0;
  font-size: 13px;
  color: $text-secondary;
}

/* 概览卡：稍微压一点内边距，四张并排更紧凑 */
.stat-grid {
  gap: 14px;

  :deep(.stat-card) {
    padding: 14px 18px 14px 20px;
  }

  :deep(.stat-card__value) {
    font-size: 24px;
  }
}

/* ---------- 双栏 ---------- */
.pressure-duo {
  display: grid;
  grid-template-columns: minmax(340px, 5fr) minmax(0, 7fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1180px) {
  .pressure-duo {
    grid-template-columns: minmax(0, 1fr);
  }
}

.global-card {
  position: sticky;
  top: 12px;
}

.table-card {
  padding: 18px 20px 20px;
}

.section-header {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 16px;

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

  &__action {
    margin-left: auto;
  }
}

.hint {
  font-size: 12px;
  color: $text-tertiary;
}

.legend {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  margin-left: auto;
  font-size: 12px;
  color: $text-tertiary;

  span {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    white-space: nowrap;
  }
}

.dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;

  &--ok {
    background: $success;
  }

  &--warn {
    background: $warning;
  }

  &--danger {
    background: $danger;
  }

  &--off {
    background: #cbd5e1;
  }
}

/* ---------- 安全区间色带 + 双滑块 ---------- */
.band {
  padding: 14px 16px 12px;
  margin-bottom: 18px;
  background: $bg-panel-2;
  border: 1px solid $border-color;
  border-radius: $card-radius-sm;

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 4px;
  }

  &__title {
    font-size: 13px;
    font-weight: 500;
    color: $text-primary;
  }

  &__values {
    display: inline-flex;
    gap: 8px;
  }

  &__val {
    padding: 2px 8px;
    font-size: 12px;
    color: $text-secondary;
    background: #fff;
    border: 1px solid $border-color;
    border-radius: 999px;

    b {
      margin-left: 2px;
      font-variant-numeric: tabular-nums;
      color: $primary-color;
    }
  }

  &__slider {
    position: relative;
    padding: 4px 0;

    /* 色带：浅红（危险）→ 浅绿（安全）→ 浅红 */
    .band__gradient {
      position: absolute;
      left: 10px;
      right: 10px;
      top: 50%;
      height: 10px;
      border-radius: 999px;
      transform: translateY(-50%);
      background: linear-gradient(
        90deg,
        #fbc9c9 0%,
        #fde3b0 16%,
        #c6efd6 38%,
        #c6efd6 62%,
        #fde3b0 84%,
        #fbc9c9 100%
      );
      pointer-events: none;
    }

    :deep(.el-slider) {
      position: relative;
      z-index: 1;
      height: 26px;
      padding: 0 10px;
      --el-slider-height: 10px;
      --el-slider-runway-bg-color: transparent;
      --el-slider-button-size: 18px;
    }

    :deep(.el-slider__runway) {
      background: transparent;
      height: 10px;
    }

    :deep(.el-slider__bar) {
      height: 10px;
      border-radius: 999px;
      background: rgba(24, 95, 165, 0.2);
      box-shadow: inset 0 0 0 1px rgba(24, 95, 165, 0.28);
    }

    :deep(.el-slider__button) {
      width: 18px;
      height: 18px;
      background: #fff;
      border: 2px solid $primary-color;
      box-shadow: 0 2px 6px rgba(15, 23, 42, 0.16);
    }

    :deep(.el-slider__button-wrapper) {
      top: -13px;
    }
  }

  &__scale {
    display: flex;
    justify-content: space-between;
    padding: 0 6px;
    font-size: 10px;
    color: $text-tertiary;
    font-variant-numeric: tabular-nums;
  }

  &__legend {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    margin-top: 8px;
    padding-top: 9px;
    border-top: 1px dashed $border-color;
    font-size: 11px;
    color: $text-tertiary;

    span {
      display: inline-flex;
      align-items: center;
      gap: 5px;
    }
  }
}

/* ---------- 参数输入 ---------- */
.param-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px 12px;
}

.param {
  display: flex;
  flex-direction: column;
  gap: 6px;

  &--full {
    grid-column: span 2;
  }

  label {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 13px;
    font-weight: 500;
    color: $text-primary;
  }

  &__hint {
    font-size: 12px;
    color: $text-tertiary;
  }
}

.help {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  font-size: 10px;
  line-height: 1;
  color: $text-tertiary;
  background: #eef2f7;
  border-radius: 50%;
  cursor: help;

  &:hover {
    color: $primary-color;
    background: $primary-bg;
  }
}

/* 轻量输入框：浅灰底 + 单位后缀，去掉加减按钮 */
.unit-field {
  position: relative;

  :deep(.el-input-number) {
    width: 100%;
  }

  :deep(.el-input__wrapper) {
    background: $bg-panel-2;
    box-shadow: 0 0 0 1px $border-color inset;
    border-radius: 7px;

    &.is-focus {
      background: #fff;
      box-shadow: 0 0 0 1px $primary-color inset, 0 0 0 3px rgba(24, 95, 165, 0.1);
    }
  }

  :deep(.el-input__inner) {
    text-align: left;
    padding-right: 44px;
    font-variant-numeric: tabular-nums;
    font-weight: 600;
    color: $text-primary;
  }

  &__unit {
    position: absolute;
    top: 50%;
    right: 10px;
    transform: translateY(-50%);
    font-size: 11px;
    color: $text-tertiary;
    pointer-events: none;
  }

  &--sm :deep(.el-input__inner) {
    font-weight: 500;
    padding-right: 38px;
  }

  &--sm &__unit {
    right: 8px;
    font-size: 10px;
  }
}

.form-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid $card-border;
}

.dirty {
  margin-right: auto;
  font-size: 12px;
  color: $warning;

  &::before {
    content: '';
    display: inline-block;
    width: 6px;
    height: 6px;
    margin-right: 6px;
    border-radius: 50%;
    background: $warning;
  }
}

/* ---------- 分区表 ---------- */
.zone-table {
  --el-table-border-color: transparent;
  --el-table-header-bg-color: #fafafa;
  --el-table-row-hover-bg-color: #f8fafc;

  :deep(th.el-table__cell) {
    padding: 8px 0;
    background: #fafafa;
    border-bottom: 1px solid #eef1f5;
    font-size: 12px;
    font-weight: 600;
    color: #64748b;
  }

  :deep(td.el-table__cell) {
    padding: 9px 0;
    border-bottom: 1px solid #f2f4f7;
  }

  :deep(.el-table__row.row--saved > td.el-table__cell) {
    animation: row-flash 1.6s ease-out;
  }

  :deep(.el-table__row:last-child > td.el-table__cell) {
    border-bottom: none;
  }
}

@keyframes row-flash {
  0% {
    background: rgba(22, 163, 74, 0.12);
  }
  100% {
    background: transparent;
  }
}

.zone-name {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;

  &__text {
    font-weight: 600;
    color: $text-primary;
  }
}

.tag {
  padding: 1px 6px;
  font-size: 11px;
  line-height: 16px;
  border-radius: 4px;
  white-space: nowrap;

  &--warn {
    color: #b45309;
    background: #fff7e6;
    border: 1px solid #ffe0a3;
  }

  &--off {
    color: $text-tertiary;
    background: #f4f6f9;
    border: 1px solid $border-color;
  }

  &--ok {
    color: #15803d;
    background: #ecfdf3;
    border: 1px solid #bbf7d0;
  }
}

.trend {
  display: flex;
  align-items: center;
  padding: 2px 8px;
  background: $bg-panel-2;
  border: 1px solid #f1f4f8;
  border-radius: 6px;
  width: fit-content;
  cursor: default;
}

.trend__empty {
  min-width: 128px;
  min-height: 34px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #64748b;
  font-size: 12px;
}

.switch-cell {
  display: flex;
  align-items: center;
  gap: 8px;

  &__text {
    font-size: 11px;
    color: $success;
    white-space: nowrap;

    &.is-off {
      color: $text-tertiary;
    }
  }
}

:deep(.el-switch) {
  --el-switch-on-color: #{$primary-color};
  --el-switch-off-color: #cbd5e1;
}
</style>
