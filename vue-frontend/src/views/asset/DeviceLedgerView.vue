<script setup lang="ts">
import { ref, reactive, computed, onMounted, h } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Monitor, Plus, Refresh, Delete, EditPen, SwitchButton, Filter } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { useDashboardWs } from '@/composables/useDashboardWs'
import {
  fetchDevicePage,
  fetchDeviceStatistics,
  createDevice,
  updateDevice,
  deleteDevice,
  batchDeleteDevices,
  updateDeviceStatus,
  checkMqttClientid,
} from '@/api/device'
import { fetchOrdersByDevice } from '@/api/order'
import { fetchDmaZoneList } from '@/api/dma'
import StatCard from '@/components/common/StatCard.vue'
import Sparkline from '@/components/common/Sparkline.vue'
import type { DeviceResponse } from '@/types/device'
import type { DmaZoneResponse } from '@/types/dma'
import type { DeviceReading, AlarmEvent } from '@/types/zmq'
import type { RepairOrderResponse } from '@/types/order'
import { DEVICE_TYPES, DEVICE_USES } from '@/types/device'

/**
 * 设备台账 —— 主从视图（Master-Detail）。
 *
 * 与原版「筛选卡 + 表格」的差异：
 *   1. 左侧紧凑设备列表（状态圆点 + 名称 + 类型），右侧详情面板
 *   2. 详情面板：基本信息 + MQTT 状态 + 实时读数 sparkline + 关联工单
 *   3. 新增/编辑走右侧抽屉，统计压成页头胶囊条
 */
const auth = useAuthStore()
const router = useRouter()
const { snapshot } = useDashboardWs()

const loading = ref(false)
const tableData = ref<DeviceResponse[]>([])
const total = ref(0)
const zones = ref<DmaZoneResponse[]>([])
const selectedIds = ref<string[]>([])

/** 当前选中的设备（主从视图右侧面板） */
const activeDevice = ref<DeviceResponse | null>(null)
/** 选中设备的关联工单 */
const activeOrders = ref<RepairOrderResponse[]>([])
const ordersLoading = ref(false)

/** 顶部概览（全量统计，不随筛选变化） */
const stats = ref({ total: 0, online: 0, offline: 0 })

const onlineRate = computed(() =>
  stats.value.total ? Math.round((stats.value.online / stats.value.total) * 100) : 0,
)

/** 顶部概览：三张轻量统计卡（用图标/数字替代长文案） */
const kpiCards = computed(() => [
  { title: '设备总数', value: stats.value.total, color: '#185fa5', description: '台账已录入' },
  {
    title: '在线设备',
    value: stats.value.online,
    color: '#16a34a',
    description: `在线率 ${onlineRate.value}%`,
  },
  {
    title: '离线设备',
    value: stats.value.offline,
    color: stats.value.offline ? '#dc2626' : '#94a3b8',
    description: stats.value.offline ? '需排查采集链路' : '全部在线',
  },
])

/**
 * 设备类型图标：自绘线性 SVG（emoji 在不同系统渲染差异大，麦克风之类也容易误读）。
 * 用路径数组表达，模板里一次渲染成 svg。
 */
const DEVICE_TYPE_PATHS: Record<number, string[]> = {
  /* 压力计：半圆表盘 + 指针 */
  1: [
    'M3.5 17.5a8.5 8.5 0 1 1 17 0',
    'M12 17.5l4.2-4.8',
    'M12 17.5m-1.1 0a1.1 1.1 0 1 0 2.2 0a1.1 1.1 0 1 0-2.2 0',
  ],
  /* 噪声记录仪：声波曲线 */
  2: ['M3 12c1.5-4 3-4 4.5 0s3 4 4.5 0 3-4 4.5 0 3 4 4.5 0'],
  /* 电动阀门：蝶形阀 */
  3: ['M4 6l8 6-8 6z', 'M20 6l-8 6 8 6z', 'M12 3v3'],
  /* 电磁流量计：仪表 + 穿过的流向箭头 */
  4: [
    'M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18',
    'M7.5 12h9',
    'M13.5 9l3 3-3 3',
  ],
}

function deviceTypePaths(type: number) {
  return DEVICE_TYPE_PATHS[type] ?? DEVICE_TYPE_PATHS[4]
}

/** 内联功能性组件：列表与详情头共用同一套图标 */
const DeviceTypeIcon = (props: { type: number; size?: number }) =>
  h(
    'svg',
    {
      viewBox: '0 0 24 24',
      width: props.size ?? 16,
      height: props.size ?? 16,
      fill: 'none',
      stroke: 'currentColor',
      'stroke-width': 1.7,
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
    },
    deviceTypePaths(props.type).map((d) => h('path', { d })),
  )

const query = reactive({
  page: 1,
  size: 50,
  zoneId: undefined as number | undefined,
  deviceType: undefined as number | undefined,
  deviceStatus: undefined as boolean | undefined,
  mqttClientid: '',
})

/** 是否有筛选条件生效（用于显示"重置"按钮） */
const hasFilter = computed(
  () =>
    query.zoneId !== undefined ||
    query.deviceType !== undefined ||
    query.deviceStatus !== undefined ||
    !!query.mqttClientid,
)

/** 高级筛选里生效的条件数，直接标在按钮上，避免用户忘了被筛过 */
const advancedFilterCount = computed(
  () => (typeof query.deviceStatus === 'boolean' ? 1 : 0) + (query.mqttClientid ? 1 : 0),
)

const drawerVisible = ref(false)
const drawerTitle = ref('新增设备')
const editingId = ref<string | null>(null)
const form = reactive({
  deviceType: 1,
  zoneId: undefined as number | undefined,
  deviceName: '',
  mqttClientid: '',
  deviceUse: 0,
})

/* ---------- 详情面板数据 ---------- */

/** 实时遥测里该设备的读数 */
const activeReading = computed<DeviceReading | null>(() => {
  if (!activeDevice.value) return null
  return snapshot.value?.deviceReadings?.find((r) => r.deviceId === activeDevice.value?.deviceId) ?? null
})

/** 该设备的告警流（时间倒序取 8 条） */
const activeAlarms = computed<AlarmEvent[]>(() => {
  if (!activeDevice.value) return []
  return (snapshot.value?.recentAlarms ?? [])
    .filter((a) => a.deviceId === activeDevice.value?.deviceId)
    .slice(0, 8)
})

/**
 * 读数 sparkline 数据：实时快照是单点流，把滚动快照积累的均值压成序列。
 * 用最近 12 条读数里同一设备的值——演示时IoT模拟器滚动推送，能看到真实波动。
 */
const activeFlowTrend = computed(() => {
  if (!activeDevice.value) return []
  return (snapshot.value?.deviceReadings ?? [])
    .filter((r) => r.deviceId === activeDevice.value?.deviceId && r.avgFlow != null)
    .slice(0, 12)
    .map((r) => r.avgFlow as number)
    .reverse()
})

const activePressTrend = computed(() => {
  if (!activeDevice.value) return []
  return (snapshot.value?.deviceReadings ?? [])
    .filter((r) => r.deviceId === activeDevice.value?.deviceId && r.avgPress != null)
    .slice(0, 12)
    .map((r) => r.avgPress as number)
    .reverse()
})

/**
 * 噪声记录仪（deviceType=2）只有 noiseDb/noiseFreq，avgFlow/avgPress 恒为 null。
 * 详情面板按设备类型分支：噪声仪显示分贝/频率曲线，其余设备显示流量/压力。
 */
const isNoiseDevice = computed(() => activeDevice.value?.deviceType === 2)

const activeNoiseDbTrend = computed(() => {
  if (!activeDevice.value) return []
  return (snapshot.value?.deviceReadings ?? [])
    .filter((r) => r.deviceId === activeDevice.value?.deviceId && r.noiseDb != null)
    .slice(0, 12)
    .map((r) => r.noiseDb as number)
    .reverse()
})

const activeNoiseFreqTrend = computed(() => {
  if (!activeDevice.value) return []
  return (snapshot.value?.deviceReadings ?? [])
    .filter((r) => r.deviceId === activeDevice.value?.deviceId && r.noiseFreq != null)
    .slice(0, 12)
    .map((r) => r.noiseFreq as number)
    .reverse()
})

async function selectDevice(row: DeviceResponse) {
  activeDevice.value = row
  activeOrders.value = []
  ordersLoading.value = true
  try {
    activeOrders.value = await fetchOrdersByDevice(row.deviceId)
  } catch {
    /* 工单查询失败不阻塞详情 */
  } finally {
    ordersLoading.value = false
  }
}

/** 工单号是 UUID，列表里只展示前 8 位便于口头核对 */
function shortOrderNo(orderId: string) {
  return orderId ? orderId.slice(0, 8) : '—'
}

/** 后端返回 ISO 字符串（2026-09-13T15:56:00），这里裁成分钟精度 */
function formatOrderTime(value: string | null) {
  return value ? value.replace('T', ' ').slice(0, 16) : '—'
}

/** 跳到工单页并直接打开该工单详情（RepairOrderView 读取 orderId 查询参数） */
function openOrder(order: RepairOrderResponse) {
  if (!order?.orderId) return
  router.push({ path: '/order/list', query: { orderId: order.orderId } })
}

async function loadZones() {
  zones.value = await fetchDmaZoneList()
}

async function loadStats() {
  try {
    stats.value = await fetchDeviceStatistics()
  } catch {
    /* 概览失败不影响台账主体，静默降级 */
  }
}

async function loadData() {
  loading.value = true
  try {
    const res = await fetchDevicePage({ ...query })
    tableData.value = res.records
    total.value = res.total
    // 主从视图：默认选中第一台设备，右侧面板不空
    if (!activeDevice.value && res.records.length) {
      await selectDevice(res.records[0])
    }
    // 选中项被筛掉时跟随更新
    if (activeDevice.value && !res.records.some((r) => r.deviceId === activeDevice.value?.deviceId)) {
      activeDevice.value = res.records[0] ?? null
    }
  } finally {
    loading.value = false
  }
}

/** 筛选条件变化后回到第一页再查，否则会停在越界页码上看到空表 */
function search() {
  query.page = 1
  loadData()
}

function resetFilter() {
  query.zoneId = undefined
  query.deviceType = undefined
  query.deviceStatus = undefined
  query.mqttClientid = ''
  search()
}

function openCreate() {
  drawerTitle.value = '新增设备'
  editingId.value = null
  Object.assign(form, {
    deviceType: 1,
    zoneId: zones.value[0]?.zoneId,
    deviceName: '',
    mqttClientid: '',
    deviceUse: 0,
  })
  drawerVisible.value = true
}

function openEdit(row: DeviceResponse) {
  drawerTitle.value = '编辑设备'
  editingId.value = row.deviceId
  Object.assign(form, {
    deviceType: row.deviceType,
    zoneId: row.zoneId,
    deviceName: row.deviceName ?? '',
    mqttClientid: row.mqttClientid,
    deviceUse: row.deviceUse,
  })
  drawerVisible.value = true
}

async function handleSubmit() {
  if (!form.zoneId || !form.deviceName.trim() || !form.mqttClientid) {
    ElMessage.warning('请填写完整信息')
    return
  }
  const check = await checkMqttClientid(form.mqttClientid, editingId.value ?? undefined)
  if (!check.available) {
    ElMessage.error('MQTT 标识已被占用')
    return
  }
  if (editingId.value) {
    await updateDevice(editingId.value, { ...form })
    ElMessage.success('更新成功')
  } else {
    await createDevice({ ...form, zoneId: form.zoneId })
    ElMessage.success('创建成功')
  }
  drawerVisible.value = false
  loadData()
  loadStats()
}

async function handleDelete(row: DeviceResponse) {
  await ElMessageBox.confirm(`确定删除设备「${row.deviceName || row.deviceId}」？`, '提示', {
    type: 'warning',
  })
  await deleteDevice(row.deviceId)
  ElMessage.success('已删除')
  if (activeDevice.value?.deviceId === row.deviceId) activeDevice.value = null
  loadData()
  loadStats()
}

async function handleBatchDelete() {
  if (!selectedIds.value.length) return
  await ElMessageBox.confirm(`确定批量删除 ${selectedIds.value.length} 台设备？`, '提示', {
    type: 'warning',
  })
  await batchDeleteDevices(selectedIds.value)
  ElMessage.success('批量删除成功')
  selectedIds.value = []
  loadData()
  loadStats()
}

async function toggleStatus(row: DeviceResponse) {
  await updateDeviceStatus(row.deviceId, !row.deviceStatus)
  ElMessage.success('状态已更新')
  loadData()
  loadStats()
}

onMounted(async () => {
  await loadZones()
  await Promise.all([loadStats(), loadData()])
})
</script>

<template>
  <div class="page-container">
    <div class="page-header">
      <div>
        <h2>设备台账</h2>
        <p class="page-desc">管网上的压力、流量、噪声等监测设备，点击左侧列表查看实时详情</p>
      </div>
      <div class="header-actions">
        <el-button
          v-if="auth.hasPerm('btn:device:delete')"
          :icon="Delete"
          :disabled="!selectedIds.length"
          @click="handleBatchDelete"
        >
          批量删除<template v-if="selectedIds.length">（{{ selectedIds.length }}）</template>
        </el-button>
        <el-button
          v-if="auth.hasPerm('btn:device:create')"
          type="primary"
          :icon="Plus"
          @click="openCreate"
        >
          新增设备
        </el-button>
      </div>
    </div>

    <!-- 概览：三张轻量统计卡 -->
    <div class="ledger-stats">
      <StatCard
        v-for="card in kpiCards"
        :key="card.title"
        :title="card.title"
        :value="card.value"
        :color="card.color"
        :description="card.description"
      />
    </div>

    <!-- 主从视图：左列表 + 右详情 -->
    <div class="master-detail">
      <!-- 左：紧凑列表 -->
      <div class="page-card list-card">
        <!-- 筛选：只留分区 / 类型，其余收进「高级筛选」 -->
        <div class="list-toolbar">
          <el-select v-model="query.zoneId" placeholder="全部分区" clearable size="small" @change="search">
            <el-option v-for="z in zones" :key="z.zoneId" :label="z.zoneName" :value="z.zoneId" />
          </el-select>
          <el-select v-model="query.deviceType" placeholder="全部类型" clearable size="small" @change="search">
            <el-option v-for="t in DEVICE_TYPES" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
          <el-popover placement="bottom-start" :width="252" trigger="click">
            <div class="filter-pop">
              <div class="filter-pop__row">
                <span class="filter-pop__label">在线状态</span>
                <el-select v-model="query.deviceStatus" placeholder="全部" clearable size="small" @change="search">
                  <el-option label="在线" :value="true" />
                  <el-option label="离线" :value="false" />
                </el-select>
              </div>
              <div class="filter-pop__row">
                <span class="filter-pop__label">MQTT 标识</span>
                <el-input
                  v-model="query.mqttClientid"
                  placeholder="按标识搜索"
                  clearable
                  size="small"
                  @clear="search"
                  @keyup.enter="search"
                />
              </div>
              <div class="filter-pop__foot">
                <el-button size="small" :icon="Refresh" :disabled="!hasFilter" @click="resetFilter">
                  重置
                </el-button>
                <el-button size="small" type="primary" @click="search">查询</el-button>
              </div>
            </div>
            <template #reference>
              <el-button
                size="small"
                :icon="Filter"
                :type="advancedFilterCount ? 'primary' : 'default'"
                :plain="!!advancedFilterCount"
                class="filter-btn"
              >
                高级筛选<template v-if="advancedFilterCount"> · {{ advancedFilterCount }}</template>
              </el-button>
            </template>
          </el-popover>
        </div>

        <div v-loading="loading" class="device-list">
          <button
            v-for="row in tableData"
            :key="row.deviceId"
            class="device-row"
            :class="{
              'device-row--active': activeDevice?.deviceId === row.deviceId,
              'device-row--offline': !row.deviceStatus,
            }"
            @click="selectDevice(row)"
          >
            <span class="device-row__icon"><DeviceTypeIcon :type="row.deviceType" /></span>
            <span class="device-row__body">
              <span class="device-row__name">{{ row.deviceName || row.deviceId }}</span>
              <span class="device-row__meta">
                <span class="device-row__zone">{{ row.zoneName ?? '未分区' }}</span>
                <span class="device-row__id" :title="row.deviceId">{{ row.deviceId }}</span>
              </span>
            </span>
            <span
              class="device-row__dot"
              :class="row.deviceStatus ? 'device-row__dot--on' : 'device-row__dot--off'"
            />
          </button>
          <el-empty v-if="!loading && !tableData.length" description="没有符合条件的设备" />
        </div>

        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.size"
          layout="prev, pager, next"
          small
          :total="total"
          @current-change="loadData"
        />
      </div>

      <!-- 右：详情面板 -->
      <div class="detail-pane">
        <template v-if="activeDevice">
          <div class="page-card detail-card">
            <div class="detail-head">
              <div class="detail-head__title">
                <span class="detail-head__icon">
                  <DeviceTypeIcon :type="activeDevice.deviceType" :size="18" />
                </span>
                <h3>{{ activeDevice.deviceName || activeDevice.deviceId }}</h3>
                <span
                  class="soft-tag"
                  :class="activeDevice.deviceStatus ? 'soft-tag--ok' : 'soft-tag--off'"
                >
                  {{ activeDevice.deviceStatus ? '在线' : '离线' }}
                </span>
                <span class="soft-tag soft-tag--type">{{ activeDevice.deviceTypeName }}</span>
              </div>
              <div class="detail-head__actions">
                <el-button
                  v-if="auth.hasPerm('btn:device:edit')"
                  text
                  size="small"
                  :icon="EditPen"
                  @click="openEdit(activeDevice)"
                >
                  编辑
                </el-button>
                <el-button
                  v-if="auth.hasPerm('api:device:update-status')"
                  text
                  size="small"
                  :icon="SwitchButton"
                  @click="toggleStatus(activeDevice)"
                >
                  {{ activeDevice.deviceStatus ? '置离线' : '置在线' }}
                </el-button>
                <el-button
                  v-if="auth.hasPerm('btn:device:delete')"
                  text
                  size="small"
                  type="danger"
                  :icon="Delete"
                  @click="handleDelete(activeDevice)"
                >
                  删除
                </el-button>
              </div>
            </div>

            <!-- 键值对：左灰标签 / 右加粗值，去掉表单感的浅色框 -->
            <div class="kv-grid">
              <div class="kv-item">
                <span class="kv-item__label">设备编号</span>
                <span class="kv-item__value kv-item__value--mono" :title="activeDevice.deviceId">
                  {{ activeDevice.deviceId }}
                </span>
              </div>
              <div class="kv-item">
                <span class="kv-item__label">MQTT 标识</span>
                <span class="kv-item__value kv-item__value--mono" :title="activeDevice.mqttClientid">
                  {{ activeDevice.mqttClientid }}
                </span>
              </div>
              <div class="kv-item">
                <span class="kv-item__label">所属分区</span>
                <span class="kv-item__value">{{ activeDevice.zoneName ?? '—' }}</span>
              </div>
              <div class="kv-item">
                <span class="kv-item__label">设备类型</span>
                <span class="kv-item__value">{{ activeDevice.deviceTypeName }}</span>
              </div>
              <div class="kv-item">
                <span class="kv-item__label">设备用途</span>
                <span class="kv-item__value">{{ activeDevice.deviceUseName || '—' }}</span>
              </div>
              <div class="kv-item">
                <span class="kv-item__label">安装时间</span>
                <span class="kv-item__value">{{ activeDevice.installTime ?? '—' }}</span>
              </div>
            </div>
          </div>

          <div class="page-card detail-card">
            <div class="section-head">
              <h4 class="section-title">实时读数</h4>
              <span class="hint">采集于 {{ activeReading?.collectTime || '—' }}</span>
            </div>
            <div v-if="activeReading" class="reading-grid">
              <!-- 噪声记录仪：分贝超 42 dB 参与声学定位，超 80 dB 记"数据异常" -->
              <template v-if="isNoiseDevice">
                <div class="reading-card" :class="{ 'is-warn': activeReading.isAbnormal }">
                  <div class="reading-card__main">
                    <span class="reading-card__label">噪声分贝</span>
                    <div class="reading-card__value">
                      <strong>{{
                        activeReading.noiseDb != null ? activeReading.noiseDb.toFixed(1) : '—'
                      }}</strong>
                      <span class="reading-card__unit">dB</span>
                    </div>
                    <span
                      class="read-badge"
                      :class="activeReading.isAbnormal ? 'read-badge--warn' : 'read-badge--ok'"
                    >
                      {{ activeReading.isAbnormal ? '数据异常' : '数据正常' }}
                    </span>
                  </div>
                  <Sparkline
                    class="reading-card__spark"
                    :data="activeNoiseDbTrend"
                    :color="activeReading.isAbnormal ? '#d97706' : '#185fa5'"
                    :width="92"
                    :height="36"
                  />
                </div>
                <div class="reading-card">
                  <div class="reading-card__main">
                    <span class="reading-card__label">噪声频率</span>
                    <div class="reading-card__value">
                      <strong>{{
                        activeReading.noiseFreq != null ? activeReading.noiseFreq.toFixed(1) : '—'
                      }}</strong>
                      <span class="reading-card__unit">Hz</span>
                    </div>
                    <span class="reading-card__note">近 12 次采集</span>
                  </div>
                  <Sparkline
                    class="reading-card__spark"
                    :data="activeNoiseFreqTrend"
                    color="#7c3aed"
                    :width="92"
                    :height="36"
                  />
                </div>
              </template>
              <template v-else>
                <div class="reading-card" :class="{ 'is-warn': activeReading.isAbnormal }">
                  <div class="reading-card__main">
                    <span class="reading-card__label">平均流量</span>
                    <div class="reading-card__value">
                      <strong>{{
                        activeReading.avgFlow != null ? activeReading.avgFlow.toFixed(2) : '—'
                      }}</strong>
                      <span class="reading-card__unit">m³/h</span>
                    </div>
                    <span
                      class="read-badge"
                      :class="activeReading.isAbnormal ? 'read-badge--warn' : 'read-badge--ok'"
                    >
                      {{ activeReading.isAbnormal ? '数据异常' : '数据正常' }}
                    </span>
                  </div>
                  <Sparkline
                    class="reading-card__spark"
                    :data="activeFlowTrend"
                    :color="activeReading.isAbnormal ? '#d97706' : '#378add'"
                    :width="92"
                    :height="36"
                  />
                </div>
                <div class="reading-card">
                  <div class="reading-card__main">
                    <span class="reading-card__label">平均压力</span>
                    <div class="reading-card__value">
                      <strong>{{
                        activeReading.avgPress != null ? activeReading.avgPress.toFixed(2) : '—'
                      }}</strong>
                      <span class="reading-card__unit">MPa</span>
                    </div>
                    <span class="reading-card__note">近 12 次采集</span>
                  </div>
                  <Sparkline
                    class="reading-card__spark"
                    :data="activePressTrend"
                    color="#0f6e56"
                    :width="92"
                    :height="36"
                  />
                </div>
              </template>
            </div>
            <p v-else class="empty-line">
              {{ activeDevice.deviceStatus ? '等待实时数据推送…' : '设备离线，暂无实时数据' }}
            </p>
          </div>

          <div class="page-card detail-card">
            <div class="section-head">
              <h4 class="section-title">关联预警</h4>
              <span class="hint">{{ activeAlarms.length ? `最近 ${activeAlarms.length} 条` : '近 24 小时' }}</span>
            </div>
            <div v-if="activeAlarms.length" class="alarm-mini">
              <div
                v-for="a in activeAlarms"
                :key="a.msgId"
                class="alarm-mini__item"
                :class="(a.leakLevel ?? 0) >= 3 ? 'alarm-mini__item--danger' : 'alarm-mini__item--warn'"
              >
                <span class="alarm-mini__text">{{ a.alarmReason || a.description }}</span>
                <span class="alarm-mini__level">{{ (a.leakLevel ?? 0) >= 3 ? '严重' : '一般' }}</span>
                <span class="alarm-mini__time">{{ a.eventTime }}</span>
              </div>
            </div>
            <p v-else class="empty-line">暂无近期预警，设备运行平稳</p>
          </div>

          <div v-loading="ordersLoading" class="page-card detail-card">
            <div class="section-head">
              <h4 class="section-title">关联工单</h4>
              <span class="hint">{{ activeOrders.length }} 条</span>
            </div>
            <div v-if="activeOrders.length" class="order-mini">
              <div
                v-for="o in activeOrders"
                :key="o.orderId"
                class="order-mini__row order-mini__row--link"
                role="button"
                tabindex="0"
                title="查看工单详情"
                @click="openOrder(o)"
                @keyup.enter="openOrder(o)"
              >
                <div class="order-mini__top">
                  <el-tag :type="o.orderStatus === 2 ? 'success' : o.orderStatus === 1 ? 'primary' : 'warning'" size="small" effect="light">
                    {{ o.orderStatusName }}
                  </el-tag>
                  <span class="order-mini__level">{{ o.leakLevelName }}</span>
                  <span class="order-mini__no">#{{ shortOrderNo(o.orderId) }}</span>
                </div>
                <div class="order-mini__meta">
                  <span class="order-mini__loc" :title="o.leakLocation || ''">
                    {{ o.leakLocation || '未填写漏点位置' }}
                  </span>
                  <span class="order-mini__sep">·</span>
                  <span>{{ o.assignUserName || '未指派' }}</span>
                  <span class="order-mini__time">{{ formatOrderTime(o.createTime) }}</span>
                  <span class="order-mini__go">查看 ›</span>
                </div>
              </div>
            </div>
            <p v-else class="empty-line">该设备暂无关联工单</p>
          </div>
        </template>

        <div v-else class="page-card detail-card detail-card--empty">
          <el-icon :size="36" color="#94a3b8"><Monitor /></el-icon>
          <p>在左侧选择一台设备查看实时详情</p>
        </div>
      </div>
    </div>

    <!-- 新增/编辑抽屉 -->
    <el-drawer v-model="drawerVisible" :title="drawerTitle" size="440px">
      <el-form label-width="100px">
        <el-form-item label="设备类型" required>
          <el-select v-model="form.deviceType" style="width: 100%">
            <el-option v-for="t in DEVICE_TYPES" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="DMA分区" required>
          <el-select v-model="form.zoneId" style="width: 100%">
            <el-option v-for="z in zones" :key="z.zoneId" :label="z.zoneName" :value="z.zoneId" />
          </el-select>
        </el-form-item>
        <el-form-item label="设备名称" required>
          <el-input v-model="form.deviceName" maxlength="48" placeholder="如：鄞州-进水表" />
        </el-form-item>
        <el-form-item label="MQTT标识" required>
          <el-input v-model="form.mqttClientid" maxlength="64" />
        </el-form-item>
        <el-form-item label="设备用途">
          <el-select v-model="form.deviceUse" style="width: 100%">
            <el-option v-for="u in DEVICE_USES" :key="u.value" :label="u.label" :value="u.value" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="drawerVisible = false">取消</el-button>
        <el-button type="primary" @click="handleSubmit">确定</el-button>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;

.page-desc {
  margin: 6px 0 0;
  font-size: 13px;
  color: $text-secondary;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

/* ---------- 顶部统计卡 ---------- */
.ledger-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 16px;
}

@media (max-width: 900px) {
  .ledger-stats {
    grid-template-columns: minmax(0, 1fr);
  }
}

/* ---------- 主从布局 ---------- */
.master-detail {
  display: grid;
  grid-template-columns: minmax(300px, 380px) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1100px) {
  .master-detail {
    grid-template-columns: minmax(0, 1fr);
  }
}

.list-card {
  padding: 12px 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.list-toolbar {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;

  .el-input,
  .el-select {
    width: 100%;
  }

  .filter-btn {
    grid-column: span 2;
    width: 100%;
    margin-left: 0;
  }
}

/* 高级筛选浮层（slot 内容在父组件作用域内，scoped 样式可命中） */
.filter-pop {
  display: flex;
  flex-direction: column;
  gap: 10px;

  &__row {
    display: flex;
    align-items: center;
    gap: 10px;

    .el-select,
    .el-input {
      flex: 1;
      min-width: 0;
    }
  }

  &__label {
    flex: none;
    width: 60px;
    font-size: 12px;
    color: $text-secondary;
  }

  &__foot {
    display: flex;
    justify-content: flex-end;
    gap: 8px;

    .el-button {
      margin-left: 0;
    }
  }
}

.device-list {
  min-height: 300px;
  max-height: calc(100vh - 380px);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.device-row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border: 1px solid $border-color;
  border-radius: 8px;
  background: $bg-panel;
  cursor: pointer;
  text-align: left;
  font: inherit;
  transition: background 0.15s, border-color 0.15s;

  &:hover {
    background: #f6faff;
    border-color: $primary-border;
  }

  &--active {
    background: $primary-bg;
    border-color: $primary-border;
    box-shadow: inset 3px 0 0 $primary-color;

    .device-row__icon {
      background: $bg-panel;
    }
  }

  &--offline {
    opacity: 0.72;
  }

  &__icon {
    flex: 0 0 auto;
    display: grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border-radius: 8px;
    background: var(--wn-bg-inset);
    color: $primary-color;
  }

  &__body {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  &__name {
    font-size: 13px;
    font-weight: 600;
    color: $text-primary;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__meta {
    display: flex;
    align-items: baseline;
    gap: 8px;
    min-width: 0;
    font-size: 11px;
    color: $text-tertiary;
  }

  &__zone {
    flex: none;
  }

  &__id {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    text-align: right;
    font-family: 'Cascadia Mono', Consolas, monospace;
    color: #b6c2d1;
  }

  &__dot {
    flex: 0 0 auto;
    width: 8px;
    height: 8px;
    border-radius: 50%;

    &--on {
      background: $success;
      box-shadow: 0 0 0 3px rgba(22, 163, 74, 0.14);
    }

    &--off {
      background: $text-tertiary;
    }
  }
}

.list-card :deep(.el-pagination) {
  justify-content: center;
  margin-top: 6px;
}

/* ---------- 详情面板 ---------- */
.detail-pane {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.detail-card {
  padding: 16px 20px;

  &--empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 10px;
    padding: 60px 20px;
    color: $text-tertiary;

    p {
      margin: 0;
      font-size: 13px;
    }
  }
}

.detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;

  &__title {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;

    h3 {
      margin: 0;
      font-size: 17px;
      font-weight: 600;
      color: $text-primary;
    }
  }

  &__icon {
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border-radius: 9px;
    background: $primary-bg;
    color: $primary-color;
  }

  &__actions {
    display: flex;
    align-items: center;
    gap: 2px;

    .el-button {
      margin-left: 0;
    }
  }
}

/* 柔和状态标签：浅底 + 深色字，比纯色块安静 */
.soft-tag {
  display: inline-flex;
  align-items: center;
  height: 21px;
  padding: 0 8px;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 500;
  line-height: 1;

  &--ok {
    color: #15803d;
    background: rgba(22, 163, 74, 0.1);
  }

  &--off {
    color: $text-secondary;
    background: rgba(100, 116, 139, 0.1);
  }

  &--type {
    color: $primary-color;
    background: $primary-bg;
  }
}

/* 键值对：标签固定宽度在左，值右对齐加粗，不要灰底盒子 */
.kv-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 28px;
  margin-top: 14px;
}

@media (max-width: 760px) {
  .kv-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.kv-item {
  display: flex;
  align-items: baseline;
  gap: 12px;
  min-width: 0;
  padding: 9px 0;
  border-bottom: 1px dashed $border-color;

  &__label {
    flex: none;
    width: 66px;
    font-size: 12px;
    color: $text-tertiary;
  }

  &__value {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    text-align: right;
    font-size: 13px;
    font-weight: 600;
    color: $text-primary;
  }

  &__value--mono {
    font-family: 'Cascadia Mono', Consolas, monospace;
    font-size: 12px;
    font-weight: 500;
    color: #334155;
  }
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;

  .hint {
    font-size: 12px;
    color: $text-tertiary;
  }
}

/* 卡片标题前的极细蓝竖线，作为品牌色锚点 */
.section-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: $text-primary;

  &::before {
    content: '';
    flex: 0 0 auto;
    width: 3px;
    height: 13px;
    border-radius: 2px;
    background: $primary-color;
  }
}

/* 数据微卡：左数字 + 单位，右 sparkline */
.reading-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

@media (max-width: 900px) {
  .reading-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.reading-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px;
  border: 1px solid $border-color;
  border-radius: 10px;
  background: #fbfcfe;

  &__main {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }

  &__label {
    font-size: 12px;
    color: $text-secondary;
  }

  &__value {
    display: flex;
    align-items: baseline;
    gap: 4px;

    strong {
      font-size: 26px;
      font-weight: 600;
      line-height: 1.1;
      color: $text-primary;
      font-variant-numeric: tabular-nums;
    }
  }

  &__unit {
    font-size: 12px;
    color: $text-tertiary;
  }

  &__note {
    font-size: 11px;
    color: $text-tertiary;
  }

  &__spark {
    flex: 0 0 auto;
    opacity: 0.9;
  }

  &.is-warn {
    border-color: rgba(217, 119, 6, 0.32);
    background: #fffaf2;

    strong {
      color: $warning;
    }
  }
}

.read-badge {
  align-self: flex-start;
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 11px;
  line-height: 16px;

  &--ok {
    color: #15803d;
    background: rgba(22, 163, 74, 0.1);
  }

  &--warn {
    color: #b45309;
    background: rgba(217, 119, 6, 0.14);
  }
}

/* 空态只留一行浅色字，避免大片留白 */
.empty-line {
  margin: 0;
  padding: 10px 0 6px;
  font-size: 12px;
  color: $text-tertiary;
}

.alarm-mini {
  display: flex;
  flex-direction: column;
  gap: 8px;

  &__item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 12px;
    border-left: 3px solid $warning;
    border-radius: 0 8px 8px 0;
    background: $bg-panel-2;
    font-size: 12px;
  }

  &__item--danger {
    border-left-color: $danger;
    background: rgba(220, 38, 38, 0.05);
  }

  &__item--danger &__level {
    color: $danger;
  }

  &__text {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: $text-primary;
  }

  &__level {
    flex: none;
    font-size: 11px;
    color: $warning;
  }

  &__time {
    flex: none;
    color: $text-tertiary;
    font-variant-numeric: tabular-nums;
  }
}

.order-mini {
  display: flex;
  flex-direction: column;
  gap: 6px;

  &__row {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: 8px 10px;
    border-radius: 6px;
    background: var(--wn-bg-inset);
    font-size: 12px;
  }

  &__row--link {
    cursor: pointer;
    transition: background 0.15s ease, box-shadow 0.15s ease;

    &:hover,
    &:focus-visible {
      background: var(--wn-bg-panel);
      box-shadow: inset 0 0 0 1px var(--wn-border);
      outline: none;
    }

    &:hover .order-mini__go,
    &:focus-visible .order-mini__go {
      color: var(--el-color-primary);
    }
  }

  &__top {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  &__level {
    color: $text-secondary;
  }

  &__no {
    margin-left: auto;
    color: $text-tertiary;
    letter-spacing: 0.02em;
    font-variant-numeric: tabular-nums;
  }

  &__meta {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    color: $text-secondary;
  }

  &__loc {
    max-width: 46%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__sep {
    color: $text-tertiary;
  }

  &__time {
    margin-left: auto;
    flex: none;
    color: $text-tertiary;
    font-variant-numeric: tabular-nums;
  }

  &__go {
    flex: none;
    margin-left: 8px;
    color: $text-tertiary;
    transition: color 0.15s ease;
  }
}

.circle-check,
.circle-close {
  display: none;
}
</style>
