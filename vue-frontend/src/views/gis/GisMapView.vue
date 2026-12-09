<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Fold, Expand, Warning } from '@element-plus/icons-vue'
import OlMapView from '@/components/gis/OlMapView.vue'
import { useDashboardWs } from '@/composables/useDashboardWs'
import { fetchGisOverview, fetchEmergencyActive, clearEmergencyActive } from '@/api/gis'
import { fetchDeviceList } from '@/api/device'
import { simulateBurst } from '@/api/emergency'
import { fetchDmaZoneList } from '@/api/dma'
import type { GisLayerOptions, GisOverviewResponse, AiLeakPipe } from '@/types/gis'
import type { DeviceResponse } from '@/types/device'
import type { BurstSimulateResponse, BurstPipeInput } from '@/types/emergency'
import type { DmaZoneResponse } from '@/types/dma'
import type { EmergencyActiveState } from '@/types/emergency'
import { demoBalance, demoCandidates, demoRecordedAt, demoThreshold, demoZones } from './verifiedMixedDemo'

/**
 * 管网一张图 —— 全屏地图 + 悬浮浮岛布局。
 *
 * 与传统「左侧栏 + 右地图」分栏的差异：
 *   1. 地图铺满整个内容区做底
 *   2. 图层/图例收进左上角可折叠毛玻璃浮岛
 *   3. 爆管推演从右侧抽屉滑出，结果用分步 stepper 呈现
 *   4. 声波漏点变成底部横向卡片带，点击聚焦
 */
const loading = ref(false)
const simulating = ref(false)
const overview = ref<GisOverviewResponse | null>(null)
const devices = ref<DeviceResponse[]>([])
const zones = ref<DmaZoneResponse[]>([])
const activeEmergency = ref<EmergencyActiveState | null>(null)
const mapMode = ref<'live' | 'replay' | null>(null)
const collectionStopped = computed(() => overview.value?.collectionManaged && !overview.value.collectionStartedAt)
const replaying = computed(() => mapMode.value === 'replay' || (
  mapMode.value == null && collectionStopped.value && !activeEmergency.value?.active
))
const visibleCandidates = computed(() => replaying.value ? demoCandidates : overview.value?.aiLeakPipes ?? [])
const visibleNoise = computed(() => replaying.value || collectionStopped.value ? [] : overview.value?.leakPoints ?? [])
const visibleAcoustic = computed(() => replaying.value || collectionStopped.value ? [] : overview.value?.acousticLocations ?? [])
const visibleBalance = computed(() => replaying.value ? demoBalance : collectionStopped.value ? [] : overview.value?.recentBalance?.records)
const zoneStatuses = computed(() => {
  if (replaying.value) return demoZones
  if (!overview.value) return []
  const startedAt = overview.value.collectionStartedAt
  const warmingUp = startedAt && Date.now() - new Date(`${startedAt.slice(0, 19)}+08:00`).getTime() < 6 * 60_000
  return zones.value.map(({ zoneId, zoneName }) => {
    const alert = overview.value?.zoneAlerts?.find((item) => item.zoneId === zoneId)
    const balanceRate = visibleBalance.value?.find((item) => item.zoneId === zoneId)?.balanceRate ?? null
    if (alert?.eventType === 'BURST') return { zoneId, zoneName, status: '报警', tone: 'danger', balanceRate }
    if (alert?.eventType === 'GRADUAL') return { zoneId, zoneName, status: '预警', tone: 'warning', balanceRate }
    if (collectionStopped.value) return { zoneId, zoneName, status: '采集已停止', tone: 'info', balanceRate }
    if (warmingUp) return { zoneId, zoneName, status: '基线采集中', tone: 'info', balanceRate }
    if (balanceRate == null) return { zoneId, zoneName, status: '待采样', tone: 'info', balanceRate }
    return { zoneId, zoneName, status: '正常', tone: 'success', balanceRate }
  })
})

const { snapshot } = useDashboardWs()

const router = useRouter()

/** 左上浮岛折叠状态（折叠后只留一个小按钮） */
const panelCollapsed = ref(false)

/** 右侧爆管推演抽屉 */
const drawerVisible = ref(false)

const layers = ref<GisLayerOptions>({
  showPressure: true,
  showFlow: true,
  showHeatmap: true,
  showLeakPoints: true,
  showAiLeakPipes: true,
  showAcoustic: true,
  showEmergency: true,
})

/**
 * 未结工单 → AI 候选管段卡片。
 *
 * 后端返回的是打平的候选列表（已按置信度、得分排序），这里按工单归并，
 * 让「一次预警 = 一张工单 = 一组候选管段」在界面上一眼对得上。
 */
interface AiOrderCard {
  key: string
  orderId: string | null
  zoneId: number | null
  eventTypeName: string | null
  confidence: number | null
  candidates: AiLeakPipe[]
}

const aiOrderCards = computed<AiOrderCard[]>(() => {
  const cards: AiOrderCard[] = []
  const index = new Map<string, AiOrderCard>()
  for (const pipe of visibleCandidates.value) {
    const key = pipe.orderId ?? `zone-${pipe.zoneId}`
    let card = index.get(key)
    if (!card) {
      card = {
        key,
        orderId: pipe.orderId,
        zoneId: pipe.zoneId,
        eventTypeName: pipe.eventTypeName,
        confidence: pipe.confidence,
        candidates: [],
      }
      index.set(key, card)
      cards.push(card)
    }
    card.candidates.push(pipe)
  }
  return cards
})

const emergencyResult = computed<BurstSimulateResponse | null>(() => {
  if (replaying.value || !layers.value.showEmergency) return null
  return activeEmergency.value?.simulation ?? null
})

function zoneName(zoneId: number | null): string {
  if (zoneId == null) return '未知分区'
  return zones.value.find((z) => z.zoneId === zoneId)?.zoneName ?? `DMA-${zoneId}`
}

/** 后端 BigDecimal 序列化成数字，但历史数据可能为空，统一转成百分比文本 */
function percent(value: number | null): string {
  return value == null ? '—' : `${Math.round(value * 100)}%`
}

/**
 * 点击「AI 疑似漏损定位」卡片 → 跳到抢修工单页并**直接展开那张工单**。
 *
 * 工单页（`RepairOrderView`）本来就支持 `?orderId=`：`onMounted` 里读到它会
 * `showDetail(orderId)` 打开详情，随后 `router.replace` 清掉查询参数
 * （避免刷新又弹一次）。所以这边只负责带着 orderId 跳过去，工单页一行不用改。
 */
function openOrder(card: AiOrderCard) {
  if (!card.orderId) return
  router.push({ path: '/order/list', query: { orderId: card.orderId } })
}

/** 漏损等级 1/2/3 → 低/中/高（与工单页、预警等级的同一套档位） */
function leakLevelText(level: number | null | undefined): string {
  if (level == null) return '等级未定'
  if (level >= 3) return '等级 高'
  if (level >= 2) return '等级 中'
  return '等级 低'
}

const telemetry = computed(() => {
  if (snapshot.value?.deviceReadings?.length) {
    return snapshot.value.deviceReadings
  }
  return overview.value?.deviceReadings ?? []
})

const emergencyForm = ref({
  zoneId: 1 as number | undefined,
  fromNode: 'DC01-IN',
  toNode: 'DC01-TA',
  diameterMm: 200,
  scenarioNote: '爆管关阀演练',
})

/** 推演结果的分步视图：0=关阀方案 1=停水范围 2=抢修步骤 */
const resultStep = ref(0)

let refreshTimer: ReturnType<typeof setInterval> | null = null

async function loadOverview() {
  loading.value = true
  try {
    const [data, zoneList, deviceList, active] = await Promise.all([
      fetchGisOverview(),
      zones.value.length ? Promise.resolve(zones.value) : fetchDmaZoneList(),
      devices.value.length ? Promise.resolve(devices.value) : fetchDeviceList(),
      fetchEmergencyActive().catch(() => ({ active: false } as EmergencyActiveState)),
    ])
    overview.value = data
    devices.value = deviceList
    zones.value = zoneList
    activeEmergency.value = active
    if (zoneList.length && !emergencyForm.value.zoneId) {
      emergencyForm.value.zoneId = zoneList[0].zoneId
    }
  } finally {
    loading.value = false
  }
}

async function refreshActiveEmergency() {
  try {
    activeEmergency.value = await fetchEmergencyActive()
  } catch {
    // 权限不足时忽略
  }
}

function onZoneChange(zoneId: number) {
  const prefix = zoneId === 1 ? 'DC01' : zoneId === 2 ? 'XC02' : 'NC03'
  emergencyForm.value.fromNode = `${prefix}-IN`
  emergencyForm.value.toNode = `${prefix}-TA`
}

async function runEmergencySimulate() {
  const burstPipes: BurstPipeInput[] = [{
    fromNode: emergencyForm.value.fromNode.trim(),
    toNode: emergencyForm.value.toNode.trim(),
    diameterMm: emergencyForm.value.diameterMm,
    priority: 1,
  }]
  simulating.value = true
  try {
    const result = await simulateBurst({
      zoneId: emergencyForm.value.zoneId,
      burstPipes,
      scenarioNote: emergencyForm.value.scenarioNote,
    })
    activeEmergency.value = {
      active: true,
      triggerSource: 'MANUAL',
      detectedAt: new Date().toISOString(),
      simulation: result,
    }
    layers.value.showEmergency = true
    resultStep.value = 0
    ElMessage.success(`推演完成：关阀 ${result.valveCloseCount} 处，停水 ${result.unservedDeviceCount} 台`)
  } finally {
    simulating.value = false
  }
}

async function handleClearEmergency() {
  await clearEmergencyActive()
  activeEmergency.value = { active: false }
  drawerVisible.value = false
}

onMounted(() => {
  loadOverview()
  refreshTimer = setInterval(() => {
    loadOverview()
    refreshActiveEmergency()
  }, 15_000)
  // 地图容器在 v-if="overview" 挂载后尺寸才稳定，下一帧强制同步一次画布
  nextTick(() => window.dispatchEvent(new Event('resize')))
})

onUnmounted(() => {
  if (refreshTimer) clearInterval(refreshTimer)
})
</script>

<template>
  <div class="gis-page" v-loading="loading">
    <!-- 顶部薄页头：浮在地图上方 -->
    <header class="gis-topbar">
      <div>
        <h2>管网一张图</h2>
        <span class="gis-topbar__sub">压力 · 流量 · 漏损热力 · 声学定位 · 爆管应急</span>
      </div>
      <div class="gis-topbar__actions">
        <el-tag v-if="!replaying && activeEmergency?.active" type="danger" effect="dark" class="emergency-tag">
          <el-icon><Warning /></el-icon>
          爆管应急态势进行中
          <span v-if="activeEmergency.triggerSource === 'AUTO_CPP'">（自动检测）</span>
        </el-tag>
        <el-button type="danger" plain @click="mapMode = 'live'; drawerVisible = true">爆管推演</el-button>
      </div>
    </header>

    <div v-if="overview" class="gis-statusbar">
      <div class="gis-statusbar__mode" aria-label="地图数据来源">
        <el-button size="small" :type="replaying ? 'default' : 'primary'" :aria-pressed="!replaying" @click="mapMode = 'live'">实时</el-button>
        <el-button size="small" :type="replaying ? 'primary' : 'default'" :aria-pressed="!!replaying" @click="mapMode = 'replay'">演示回放</el-button>
        <span v-if="replaying" class="gis-statusbar__date">{{ demoRecordedAt }} · 模拟采集记录</span>
      </div>
      <ul class="gis-statusbar__zones" aria-label="分区研判状态">
        <li v-for="zone in zoneStatuses" :key="zone.zoneId">
          <span>{{ zone.zoneName }}</span>
          <el-tag size="small" :type="zone.tone">{{ zone.status }}</el-tag>
          <span v-if="zone.balanceRate != null" class="gis-statusbar__rate">{{ zone.balanceRate.toFixed(2) }}%</span>
        </li>
      </ul>
    </div>

    <!-- 地图铺满 -->
    <div class="gis-maparea">
      <OlMapView
        v-if="overview"
        :devices="devices"
        :pipe-segments="overview.pipeSegments"
        :leak-points="visibleNoise"
        :ai-leak-pipes="visibleCandidates"
        :acoustic-locations="visibleAcoustic"
        :balance-records="visibleBalance"
        :balance-rate-threshold="replaying ? demoThreshold : overview.balanceRateThreshold"
        :telemetry="replaying || collectionStopped ? [] : telemetry"
        :layers="layers"
        :emergency-result="emergencyResult"
      />
      <el-empty v-else description="正在加载管网数据…" class="gis-maparea__placeholder" />

      <!-- 左上毛玻璃浮岛：图层 + 图例 -->
      <transition name="float">
        <aside v-if="!panelCollapsed" class="glass-panel">
          <div class="glass-panel__head">
            <span>图层与图例</span>
            <el-button link :icon="Fold" @click="panelCollapsed = true" />
          </div>

          <div class="glass-panel__section">
            <el-checkbox v-model="layers.showPressure">压力分布</el-checkbox>
            <el-checkbox v-model="layers.showFlow">流量分布</el-checkbox>
            <el-checkbox v-model="layers.showHeatmap">产销差热度（分区级）</el-checkbox>
            <el-checkbox v-model="layers.showLeakPoints">噪声异常点</el-checkbox>
            <el-checkbox v-model="layers.showAiLeakPipes">AI 疑似漏损管段</el-checkbox>
            <el-checkbox v-model="layers.showAcoustic">声学精定位（米级）</el-checkbox>
            <el-checkbox v-model="layers.showEmergency">爆管应急态势</el-checkbox>
          </div>

          <!-- 推演进行中才出现：应急着色没有图例的话，"哪条是爆管"只能靠猜 -->
          <div v-if="emergencyResult" class="glass-panel__section">
            <div class="legend-row legend-row--head">爆管推演</div>
            <div class="legend-row">
              <span class="legend-line burst" />
              <span>爆管管段</span>
            </div>
            <div class="legend-row">
              <span class="legend-line outage" />
              <span>停水管段（两端断水）</span>
            </div>
            <div class="legend-row">
              <span class="legend-line isolated" />
              <span>关阀隔离管段</span>
            </div>
            <div class="legend-row">
              <span class="legend-dot damaged" />
              <span>爆管损坏设备</span>
            </div>
            <div class="legend-row">
              <span class="legend-dot outage" />
              <span>停水范围内设备</span>
            </div>
          </div>

          <div class="glass-panel__section">
            <div class="legend-row">
              <span class="legend-bar pressure" />
              <span>压力：低→高（蓝→红）</span>
            </div>
            <div class="legend-row">
              <span class="legend-dot leak" />
              <span>噪声异常点（非定位）</span>
            </div>
            <div class="legend-row">
              <span class="legend-line ai-top" />
              <span>AI 最疑似管段</span>
            </div>
            <div class="legend-row">
              <span class="legend-line ai-next" />
              <span>AI 次级候选</span>
            </div>
            <div class="legend-row">
              <span class="legend-line acoustic" />
              <span>声学精定位管段</span>
            </div>
            <div class="legend-row">
              <span class="legend-dot acoustic" />
              <span>精确漏点（米级）</span>
            </div>
            <div class="legend-tags">
              <el-tag size="small" type="primary" effect="dark">压力计</el-tag>
              <el-tag size="small" color="#722ed1" effect="dark">噪声仪</el-tag>
              <el-tag size="small" type="warning" effect="dark">阀门</el-tag>
              <el-tag size="small" type="success" effect="dark">流量计</el-tag>
            </div>
          </div>
        </aside>
      </transition>

      <!-- 折叠后的展开按钮 -->
      <el-button
        v-if="panelCollapsed"
        class="glass-expand"
        :icon="Expand"
        circle
        @click="panelCollapsed = false"
      />

      <!-- 底部卡片带：AI 研判候选管段（来自未结工单） + 噪声异常点 -->
      <div v-if="aiOrderCards.length || visibleNoise.length" class="leak-strip">
        <template v-if="aiOrderCards.length">
          <div class="leak-strip__head">
            <span class="leak-strip__title">{{ replaying ? 'AI 疑似漏损定位（演示回放）' : 'AI 疑似漏损定位（未结工单）' }}</span>
            <el-tag size="small" type="danger" effect="dark">{{ aiOrderCards.length }} {{ replaying ? '个异常分区' : '张工单' }}</el-tag>
          </div>
          <div class="leak-strip__scroll">
            <div
              v-for="card in aiOrderCards"
              :key="card.key"
              class="leak-chip ai-chip"
              :class="{ 'ai-chip--link': card.orderId }"
              :title="card.orderId ? `点击查看抢修工单 ${card.orderId}` : '演示回放候选管段'"
              @click="openOrder(card)"
            >
              <strong>
                {{ zoneName(card.zoneId) }}
                <em class="ai-chip__type">{{ card.eventTypeName ?? '未定性' }}</em>
              </strong>
              <span class="leak-chip__meta">
                候选 {{ card.candidates.map((c) => c.pipeNo).join(' / ') }}
              </span>
              <el-progress
                :percentage="Math.round((card.confidence ?? 0) * 100)"
                :stroke-width="4"
                :show-text="false"
                status="exception"
                class="leak-chip__bar"
              />
              <span class="leak-chip__foot">
                <!-- 叫「证据强度」而不是「置信度」：这是模型对证据的把握度，
                     不是"漏损发生概率"，写成置信度容易被当成概率读（答辩会被追问） -->
                <b class="leak-chip__conf">证据强度 {{ percent(card.confidence) }}</b>
                <i class="leak-chip__sub">{{ leakLevelText(card.candidates[0]?.leakLevel) }}</i>
              </span>
            </div>
          </div>
        </template>

        <template v-if="visibleNoise.length">
          <div class="leak-strip__head">
            <span class="leak-strip__title">噪声异常点</span>
            <el-tag size="small" type="danger" effect="light">{{ visibleNoise.length }} 处</el-tag>
          </div>
          <div class="leak-strip__scroll">
            <div
              v-for="p in visibleNoise"
              :key="p.leakId"
              class="leak-chip"
              :title="p.evidence || ''"
            >
              <strong>{{ p.zoneName }}</strong>
              <span class="leak-chip__meta">
                管段 {{ p.pipeSegment }} · 不确定度 ≈{{ p.errorRadiusM }}m{{ p.evidence?.includes('重心') ? '（重心法）' : '' }}
              </span>
              <el-progress
                :percentage="Math.round(p.confidence * 100)"
                :stroke-width="4"
                :show-text="false"
                status="exception"
                class="leak-chip__bar"
              />
              <span class="leak-chip__foot">
                <b class="leak-chip__conf">噪声 {{ p.peakNoiseDb != null ? `${p.peakNoiseDb} dB` : '—' }}</b>
                <!-- 这里必须说清楚：噪声强度只能说明"这几台噪声仪听到了异常"，
                     不能当成漏损概率。2D/3D 的漏点圆圈也是"可能范围"，不是定位结论 -->
                <i class="leak-chip__sub">仅指示强度，非漏损概率</i>
              </span>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- 爆管推演抽屉：从右侧滑出，结果用分步呈现 -->
    <el-drawer v-model="drawerVisible" title="爆管分析与关阀推演" size="440px">
      <div class="drawer-body">
        <el-alert
          v-if="activeEmergency?.active"
          :title="`当前态势：自动/手工推演 · ${activeEmergency.triggerDeviceName ?? '手工指定'}`"
          type="error"
          :closable="false"
          show-icon
          style="margin-bottom: 16px"
        />

        <el-form label-width="80px" size="small">
          <el-form-item label="DMA分区">
            <el-select v-model="emergencyForm.zoneId" style="width: 100%" @change="onZoneChange">
              <el-option v-for="z in zones" :key="z.zoneId" :label="z.zoneName" :value="z.zoneId" />
            </el-select>
          </el-form-item>
          <el-form-item label="爆管管段">
            <el-input v-model="emergencyForm.fromNode" placeholder="起点" style="margin-bottom: 4px" />
            <el-input v-model="emergencyForm.toNode" placeholder="终点" />
          </el-form-item>
          <el-form-item>
            <el-button type="danger" :loading="simulating" @click="runEmergencySimulate">
              执行关阀推演
            </el-button>
            <el-button v-if="activeEmergency?.active" @click="handleClearEmergency">
              清除态势
            </el-button>
          </el-form-item>
        </el-form>

        <template v-if="emergencyResult">
          <el-divider />
          <div class="result-summary">
            <div class="result-summary__item">
              <strong>{{ emergencyResult.valveCloseCount }}</strong>
              <span>关阀数</span>
            </div>
            <div class="result-summary__item">
              <strong>{{ emergencyResult.unservedDeviceCount }}</strong>
              <span>停水设备</span>
            </div>
            <div class="result-summary__item">
              <strong>{{ emergencyResult.servedDeviceCount }}</strong>
              <span>正常供水</span>
            </div>
          </div>

          <el-steps :active="resultStep" align-center finish-status="success" class="result-steps">
            <el-step title="关阀方案" @click="resultStep = 0" />
            <el-step title="停水范围" @click="resultStep = 1" />
            <el-step title="抢修步骤" @click="resultStep = 2" />
          </el-steps>

          <div v-if="resultStep === 0" class="result-pane">
            <el-tag v-for="label in emergencyResult.closedValveLabels" :key="label" type="warning" class="tag-block">
              {{ label }}
            </el-tag>
          </div>

          <div v-else-if="resultStep === 1" class="result-pane">
            <div v-for="notify in emergencyResult.outageNotifications" :key="notify.zoneId" class="notify-card">
              <strong>{{ notify.zoneName }}</strong>
              <p>{{ notify.notifyMessage }}</p>
              <el-tag v-for="dev in notify.affectedDevices" :key="dev" size="small" class="mini-tag">{{ dev }}</el-tag>
            </div>
          </div>

          <div v-else class="result-pane">
            <ol class="action-list">
              <li v-for="(act, idx) in emergencyResult.actionPlan" :key="idx">
                <strong>{{ act.title }}</strong> — {{ act.detail }}
              </li>
            </ol>
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;

/* 全页变为「地图铺底 + 浮岛」结构，不再左右分栏 */
.gis-page {
  position: relative;
  display: flex;
  flex-direction: column;
  height: calc(100vh - #{$topnav-height});
  overflow: hidden;
}

.gis-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 24px;
  background: $bg-panel;
  border-bottom: 1px solid $border-color;
  flex-shrink: 0;

  h2 {
    display: flex;
    align-items: center;
    gap: 9px;
    margin: 0;
    font-size: 17px;
    font-weight: 600;
    color: $text-primary;

    &::before {
      content: '';
      flex: 0 0 auto;
      width: 3px;
      height: 15px;
      border-radius: 2px;
      background: $primary-color;
    }
  }

  &__sub {
    margin-left: 12px;
    font-size: 12px;
    color: $text-tertiary;
  }

  &__actions {
    display: flex;
    align-items: center;
    gap: 10px;
  }
}

.emergency-tag {
  animation: emergency-blink 1.6s ease-in-out infinite;

  .el-icon {
    margin-right: 4px;
  }
}

@keyframes emergency-blink {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.65;
  }
}

.gis-statusbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 20px;
  padding: 8px 24px;
  background: #fff;
  border-bottom: 1px solid var(--el-border-color-light);
  color: var(--el-text-color-primary);
  font-size: 13px;
}

.gis-statusbar__mode, .gis-statusbar__zones, .gis-statusbar__zones li {
  display: flex;
  align-items: center;
  gap: 8px;
}

.gis-statusbar__mode {
  flex-wrap: wrap;
}

.gis-statusbar__mode .el-button + .el-button {
  margin-left: 0;
}

.gis-statusbar__zones {
  flex-wrap: wrap;
  gap: 6px 18px;
  padding: 0;
  margin: 0;
  list-style: none;
}

.gis-statusbar__date, .gis-statusbar__rate {
  color: var(--el-text-color-regular);
}

.gis-statusbar__rate {
  font-variant-numeric: tabular-nums;
}

.gis-maparea {
  position: relative;
  flex: 1;
  min-height: 0;

  :deep(.ol-map) {
    width: 100%;
    height: 100%;
  }

  &__placeholder {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
  }
}

/* 毛玻璃浮岛 */
.glass-panel {
  position: absolute;
  left: 16px;
  top: 16px;
  width: 268px;
  max-height: calc(100% - 140px);
  overflow-y: auto;
  padding: 14px 16px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.82);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid rgba(255, 255, 255, 0.6);
  box-shadow: 0 8px 28px rgba(4, 37, 63, 0.18);
  z-index: 5;

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 8px;
    font-size: 14px;
    font-weight: 600;
    color: $text-primary;
  }

  &__section {
    padding: 8px 0;

    & + & {
      border-top: 1px dashed rgba(148, 163, 184, 0.4);
    }
  }
}

.glass-panel .el-checkbox {
  display: flex;
  margin-right: 0;
}

.glass-expand {
  position: absolute;
  left: 16px;
  top: 16px;
  z-index: 5;
  background: rgba(255, 255, 255, 0.85);
  backdrop-filter: blur(10px);
}

.legend-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #475569;
  margin-bottom: 6px;
}

.legend-bar.pressure {
  width: 48px;
  height: 8px;
  border-radius: 4px;
  background: linear-gradient(to right, #313695, #fdae61, #d73027);
}

.legend-dot.leak {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #dc2626;
  border: 2px solid #fff;
  box-shadow: 0 0 0 1px #dc2626;
}

/* 爆管推演图例 —— 配色与 OlMapView.buildEmergencyPipeLayer / buildDeviceLayer 一一对应 */
.legend-row--head {
  font-weight: 600;
  color: #b91c1c;
}

.legend-line.burst {
  width: 28px;
  height: 0;
  border-top: 4px solid #dc2626;
}

.legend-line.outage {
  width: 28px;
  height: 0;
  border-top: 3px dashed #d97706;
}

.legend-line.isolated {
  width: 28px;
  height: 0;
  border-top: 3px dashed #64748b;
}

/* AI 疑似管段图例 —— 配色与 OlMapView.buildAiLeakLayer 一致 */
.legend-line.ai-top {
  width: 28px;
  height: 0;
  border-top: 4px solid #eb2f96;
  box-shadow: 0 2px 0 rgba(255, 255, 255, 0.85), 0 -2px 0 rgba(255, 255, 255, 0.85);
}

.legend-line.ai-next {
  width: 28px;
  height: 0;
  border-top: 3px dashed #eb2f96;
}

/* 声学精定位图例 —— 配色与 OlMapView.buildAcousticLayer 一致。
   刻意用青绿而不是沿用 AI 的品红：两级结论的确定性不同，同色会让人分不清哪个更硬。 */
.legend-line.acoustic {
  width: 28px;
  height: 0;
  border-top: 6px solid #0e9384;
  box-shadow: 0 3px 0 rgba(255, 255, 255, 0.9), 0 -3px 0 rgba(255, 255, 255, 0.9);
}

.legend-dot.acoustic {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #0e9384;
  box-shadow: 0 0 0 2px #fff;
}

.legend-dot.damaged {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #dc2626;
  border: 2px solid #fff;
  box-shadow: 0 0 0 1px #dc2626;
}

.legend-dot.outage {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #d97706;
  border: 2px solid #fff;
  box-shadow: 0 0 0 1px #d97706;
}

.legend-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
}

/* 底部漏点卡片带 */
.leak-strip {
  position: absolute;
  left: 16px;
  right: 16px;
  bottom: 16px;
  z-index: 5;
  padding: 10px 14px 12px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.88);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid rgba(255, 255, 255, 0.6);
  box-shadow: 0 8px 28px rgba(4, 37, 63, 0.16);

  &__head {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;

    &:not(:first-child) {
      margin-top: 10px;
    }
  }

  &__title {
    font-size: 13px;
    font-weight: 600;
    color: $text-primary;
  }

  /**
   * 卡片区从「横向滚动」改成**网格换行**。
   *
   * 原来 `overflow-x: auto` + 固定 200px 宽：屏幕上只摆得下 3 张多，第 4 张永远
   * 被切在右边、要拖动才能看到 —— 大屏演示时评委根本不知道还有第 4 张工单。
   * 改成自适应列（每列 ≥230px）后一屏能铺满 4~5 张，多出来的自动换行；
   * 高度上限 210px + 纵向滚动兜底，避免噪声点多时把地图盖掉。
   */
  &__scroll {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
    gap: 10px;
    max-height: 210px;
    overflow-y: auto;
    padding-bottom: 2px;
    align-content: start;
  }
}

.leak-chip {
  /* 网格里撑满单元格（原来写死 200px，配合横向滚动用；改网格后要自适应） */
  width: 100%;
  min-width: 0;
  display: flex;
  flex-direction: column;
  padding: 8px 10px;
  border-radius: 8px;
  background: $bg-panel;
  border: 1px solid $border-color;
  cursor: pointer;
  transition: border-color 0.2s, box-shadow 0.2s;

  &:hover {
    border-color: $danger;
    box-shadow: 0 4px 14px rgba(220, 38, 38, 0.14);
  }

  strong {
    display: block;
    font-size: 13px;
    color: $text-primary;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__meta {
    display: block;
    font-size: 11px;
    color: $text-tertiary;
    margin: 2px 0 6px;
    line-height: 1.45;
  }

  &__bar {
    margin-bottom: 2px;
  }

  /* 一行两指标：左边主指标（红），右边限定语（灰） —— 挤在一起才不会把卡片撑高 */
  &__foot {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px;
    margin-top: auto;
  }

  &__conf {
    font-size: 11px;
    font-weight: 600;
    color: $danger;
    white-space: nowrap;
  }

  &__sub {
    font-size: 10px;
    font-style: normal;
    color: $text-tertiary;
    text-align: right;
    line-height: 1.3;
    transition: opacity 0.15s;
  }
}

/* AI 研判卡片：左侧洋红色条与地图上的高亮管段同一语义 */
.ai-chip {
  border-left: 3px solid #eb2f96;

  &:hover {
    border-color: #eb2f96;
    box-shadow: 0 4px 14px rgba(235, 47, 150, 0.18);
  }

  &__type {
    margin-left: 6px;
    font-size: 11px;
    font-style: normal;
    color: #eb2f96;
  }
}

/**
 * 可跳转工单的 AI 卡片：悬停时右下角浮出「查看工单 →」。
 * 用绝对定位 + opacity，不占布局高度 —— 卡片带的高度与"噪声异常点"那组保持一致，
 * 不会因为多了个提示文字而把底部卡片带顶高一格。
 */
.ai-chip--link {
  position: relative;

  /* hover 时用「查看工单 →」顶掉右下角那句说明（同一个位置，不新增高度、不重叠） */
  &:hover .leak-chip__sub {
    opacity: 0;
  }

  &::after {
    content: '查看工单 →';
    position: absolute;
    right: 8px;
    bottom: 5px;
    font-size: 10px;
    color: #eb2f96;
    opacity: 0;
    transform: translateY(2px);
    transition: opacity 0.15s, transform 0.15s;
    pointer-events: none;
  }

  &:hover::after {
    opacity: 1;
    transform: translateY(0);
  }
}

/* 浮岛折叠/展开过渡 */
.float-enter-active,
.float-leave-active {
  transition: opacity 0.2s, transform 0.2s;
}

.float-enter-from,
.float-leave-to {
  opacity: 0;
  transform: translateX(-12px);
}

/* 抽屉内部 */
.drawer-body {
  padding: 0 4px;
}

.result-summary {
  display: flex;
  gap: 10px;
  margin-bottom: 16px;

  &__item {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    padding: 12px 0;
    border-radius: 8px;
    background: var(--wn-bg-inset);
    border: 1px solid $card-border;

    strong {
      font-size: 22px;
      color: $primary-color;
      font-variant-numeric: tabular-nums;
    }

    span {
      font-size: 12px;
      color: $text-secondary;
    }
  }
}

.result-steps {
  margin-bottom: 16px;

  :deep(.el-step__title) {
    cursor: pointer;
    font-size: 13px;
  }
}

.result-pane {
  min-height: 120px;
  padding: 12px;
  border-radius: 8px;
  background: var(--wn-bg-inset);
  border: 1px solid $card-border;
}

.tag-block,
.mini-tag {
  margin: 0 4px 4px 0;
}

.notify-card {
  font-size: 12px;
  padding: 8px;
  margin-bottom: 8px;
  background: $bg-panel;
  border-radius: 6px;
  border: 1px solid $card-border;

  p {
    margin: 4px 0;
    line-height: 1.5;
  }
}

.action-list {
  margin: 0;
  padding-left: 18px;
  font-size: 12px;
  color: #475569;
  line-height: 1.7;
}
</style>
