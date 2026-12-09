<script setup lang="ts">
import { ref, reactive, onMounted, onBeforeUnmount, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Camera,
  CircleCheck,
  Clock,
  Delete as DeleteIcon,
  Picture,
  Refresh,
  Search,
  Tickets,
  Tools,
} from '@element-plus/icons-vue'
import StatCard from '@/components/common/StatCard.vue'
import { useAuthStore } from '@/stores/auth'
import { fetchUserList } from '@/api/user'
import {
  fetchOrderPage,
  fetchOrderDetail,
  fetchOrderStatistics,
  assignOrder,
  deleteOrderPhoto,
  fetchOrderPhotoContent,
  fetchOrderPhotos,
  updateOrderStatus,
  uploadOrderPhoto,
} from '@/api/order'
import type { RepairOrderPhotoResponse, RepairOrderPhotoStage, RepairOrderResponse } from '@/types/order'
import { LEAK_LEVELS } from '@/types/order'
import type { UserInfoResponse } from '@/types/auth'

/**
 * 抢修工单 —— 左侧列表 + 右侧详情的主从视图。
 *
 * 三列看板信息密度失衡（三列都挤、卡片长短不一），改为：
 *   左侧窄栏：状态 Tab + 检索 + 紧凑工单行（只留设备号 / 位置 / 状态时间）
 *   右侧详情：AI 研判、基础信息 KV、候选管段、现场影像、流转时间轴
 * 所有操作（指派 / 完成）集中在详情头部，列表只负责选择。
 */
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const loading = ref(false)
const actionLoading = ref(false)
const detailLoading = ref(false)
const orders = ref<RepairOrderResponse[]>([])
const total = ref(0)
const stats = ref({ total: 0, pending: 0, inProgress: 0, completed: 0 })
const activeOrderId = ref<string | null>(null)
const detail = ref<RepairOrderResponse | null>(null)
const photos = ref<RepairOrderPhotoResponse[]>([])
const photosLoading = ref(false)
const photoUploadLoading = ref(false)
const photoUploadStage = ref<RepairOrderPhotoStage | null>(null)
const pendingPhotoStage = ref<RepairOrderPhotoStage>('BEFORE')
const cameraInput = ref<HTMLInputElement | null>(null)
const galleryInput = ref<HTMLInputElement | null>(null)
const photoUrls = ref<Record<string, string>>({})

const photoStages = [
  { value: 'BEFORE' as const, title: '到场照', helper: '拍摄漏损点、管道和现场环境' },
  { value: 'AFTER' as const, title: '完工照', helper: '拍摄维修后的管道和处理结果' },
]

const assignDialogVisible = ref(false)
const assignTarget = ref<RepairOrderResponse | null>(null)
const userOptions = ref<UserInfoResponse[]>([])
const assignForm = reactive({ assignUserId: undefined as number | undefined })

const query = reactive({
  page: 1,
  size: 50,
  deviceId: '',
  orderStatus: undefined as number | undefined,
  leakLevel: undefined as number | undefined,
})

const canAssign = computed(() => auth.hasPerm('api:order:assign'))
const canComplete = computed(() => auth.hasPerm('api:order:update-status'))
const canUploadPhoto = computed(() => auth.hasPerm('api:order:photo-upload'))
const canDeletePhoto = computed(() => auth.hasPerm('api:order:photo-delete'))

const kpiCards = computed(() => [
  { title: '工单总数', value: stats.value.total, color: '#185fa5', description: '全部抢修工单', icon: Tickets },
  { title: '待处理', value: stats.value.pending, color: '#d97706', description: '等待指派处理人', icon: Clock },
  { title: '处理中', value: stats.value.inProgress, color: '#0284c7', description: '现场抢修进行中', icon: Tools },
  { title: '已完成', value: stats.value.completed, color: '#16a34a', description: '证据齐全已闭环', icon: CircleCheck },
])

const statusTabs = computed(() => [
  { value: undefined as number | undefined, label: '全部', count: stats.value.total },
  { value: 0, label: '待处理', count: stats.value.pending },
  { value: 1, label: '处理中', count: stats.value.inProgress },
  { value: 2, label: '已完成', count: stats.value.completed },
])

/** 流转记录：由创建 / 指派 / 完成三个时间点推导 */
const timelineItems = computed(() => {
  const order = detail.value
  if (!order) return []
  const items: Array<{ title: string; desc: string; time: string; tone: 'done' | 'wait' }> = [
    {
      title: '系统生成工单',
      desc: `漏损等级：${order.leakLevelName}`,
      time: prettyTime(order.createTime),
      tone: 'done',
    },
  ]
  if (order.assignUserId != null) {
    items.push({
      title: '已指派处理人',
      desc: order.assignUserName ?? `用户#${order.assignUserId}`,
      time: '',
      tone: order.orderStatus >= 1 ? 'done' : 'wait',
    })
  } else {
    items.push({ title: '等待指派', desc: '尚未分配抢修人员', time: '', tone: 'wait' })
  }
  if (order.orderStatus === 2 && order.finishTime) {
    items.push({ title: '工单已完成', desc: '现场影像与处理结果已归档', time: prettyTime(order.finishTime), tone: 'done' })
  } else {
    items.push({ title: '现场处理中', desc: '上传到场照与完工照后可闭环', time: '', tone: 'wait' })
  }
  return items
})

const photoRequirementLabel = computed(() => {
  const before = hasValidPhoto(photos.value, 'BEFORE')
  const after = hasValidPhoto(photos.value, 'AFTER')
  if (before && after) return '证据齐全'
  if (!before && !after) return '待上传到场照、完工照'
  return before ? '还缺完工照' : '还缺到场照'
})

/* ---------- 数据加载 ---------- */

async function loadStats() {
  stats.value = await fetchOrderStatistics()
}

async function loadData() {
  loading.value = true
  try {
    const res = await fetchOrderPage({ ...query })
    orders.value = res.records
    total.value = res.total
  } finally {
    loading.value = false
  }
}

async function refreshAll() {
  await Promise.all([loadStats(), loadData()])
}

async function search() {
  query.page = 1
  await loadData()
}

function resetFilter() {
  query.deviceId = ''
  query.leakLevel = undefined
  query.orderStatus = undefined
  search()
}

function switchStatus(value: number | undefined) {
  if (query.orderStatus === value) return
  query.orderStatus = value
  query.page = 1
  loadData()
}

function selectOrder(row: RepairOrderResponse) {
  if (row.orderId === activeOrderId.value) return
  showDetail(row.orderId)
}

async function showDetail(orderId: string) {
  revokePhotoUrls()
  photos.value = []
  activeOrderId.value = orderId
  detailLoading.value = true
  try {
    const [order, orderPhotos] = await Promise.all([fetchOrderDetail(orderId), fetchOrderPhotos(orderId)])
    detail.value = order
    await hydratePhotoUrls(orderPhotos)
  } finally {
    detailLoading.value = false
  }
}

/* ---------- 图片 ---------- */

function revokePhotoUrls() {
  Object.values(photoUrls.value).forEach((url) => URL.revokeObjectURL(url))
  photoUrls.value = {}
}

async function hydratePhotoUrls(orderPhotos: RepairOrderPhotoResponse[]) {
  photosLoading.value = true
  try {
    photos.value = orderPhotos
    await Promise.all(
      orderPhotos.map(async (photo) => {
        try {
          const response = await fetchOrderPhotoContent(photo.orderId, photo.photoId)
          photoUrls.value[photo.photoId] = URL.createObjectURL(response.data)
        } catch {
          // 元数据仍可展示；图片内容失败时由缩略图占位和错误提示承接。
        }
      }),
    )
  } finally {
    photosLoading.value = false
  }
}

async function reloadPhotos() {
  if (!detail.value) return
  revokePhotoUrls()
  await hydratePhotoUrls(await fetchOrderPhotos(detail.value.orderId))
}

function photosFor(stage: RepairOrderPhotoStage) {
  return photos.value.filter((photo) => photo.photoStage === stage)
}

function hasValidPhoto(photoList: RepairOrderPhotoResponse[], stage: RepairOrderPhotoStage) {
  return photoList.some(
    (photo) => photo.photoStage === stage
      && photo.qualityStatus !== 'REJECT'
      && photo.reviewStatus !== 'REJECT',
  )
}

function qualityTagType(status: RepairOrderPhotoResponse['qualityStatus']) {
  if (status === 'PASS') return 'success'
  if (status === 'REJECT') return 'danger'
  return 'warning'
}

function qualityLabel(status: RepairOrderPhotoResponse['qualityStatus']) {
  if (status === 'PASS') return '质检通过'
  if (status === 'REJECT') return '请重新拍摄'
  return '建议复核'
}

function choosePhoto(stage: RepairOrderPhotoStage, source: 'camera' | 'gallery') {
  pendingPhotoStage.value = stage
  const input = source === 'camera' ? cameraInput.value : galleryInput.value
  input?.click()
}

function readCurrentLocation(): Promise<{ latitude?: number; longitude?: number; accuracy?: number } | undefined> {
  if (!navigator.geolocation) return Promise.resolve(undefined)
  return new Promise((resolve) => {
    navigator.geolocation.getCurrentPosition(
      (position) => resolve({
        latitude: position.coords.latitude,
        longitude: position.coords.longitude,
        accuracy: position.coords.accuracy,
      }),
      () => resolve(undefined),
      { enableHighAccuracy: false, timeout: 3500, maximumAge: 120000 },
    )
  })
}

async function handlePhotoInput(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !detail.value) return
  if (!['image/jpeg', 'image/png'].includes(file.type)) {
    ElMessage.warning('请选择 JPEG 或 PNG 图片')
    return
  }
  if (file.size > 8 * 1024 * 1024) {
    ElMessage.warning('单张照片不能超过 8MB')
    return
  }

  photoUploadLoading.value = true
  photoUploadStage.value = pendingPhotoStage.value
  try {
    const location = await readCurrentLocation()
    await uploadOrderPhoto(detail.value.orderId, pendingPhotoStage.value, file, location)
    ElMessage.success(`${pendingPhotoStage.value === 'BEFORE' ? '到场照' : '完工照'}上传成功`)
    await reloadPhotos()
  } finally {
    photoUploadLoading.value = false
    photoUploadStage.value = null
  }
}

async function removePhoto(photo: RepairOrderPhotoResponse) {
  if (!detail.value || !canDeletePhoto.value) return
  await ElMessageBox.confirm('删除后不可恢复，确认删除这张现场照片吗？', '删除照片', {
    type: 'warning',
    confirmButtonText: '删除',
    cancelButtonText: '取消',
  })
  photoUploadLoading.value = true
  try {
    await deleteOrderPhoto(detail.value.orderId, photo.photoId)
    ElMessage.success('照片已删除')
    await reloadPhotos()
  } finally {
    photoUploadLoading.value = false
  }
}

/* ---------- 展示辅助 ---------- */

function prettyTime(value: string | null | undefined) {
  if (!value) return '—'
  return value.replace('T', ' ').slice(0, 16)
}

/** 列表里的时间只留到分钟，省掉重复的年份 */
function shortTime(value: string | null) {
  if (!value) return '—'
  return value.replace('T', ' ').slice(5, 16)
}

function assigneeText(row: RepairOrderResponse) {
  return row.assignUserName ?? (row.assignUserId != null ? `用户#${row.assignUserId}` : '未指派')
}

function canAssignRow(row: RepairOrderResponse) {
  return canAssign.value && row.orderStatus === 0
}

function canCompleteRow(row: RepairOrderResponse) {
  return canComplete.value && row.orderStatus === 1
}

/* ---------- 操作 ---------- */

async function openAssign(row: RepairOrderResponse) {
  assignTarget.value = row
  assignForm.assignUserId = row.assignUserId ?? undefined
  if (userOptions.value.length === 0) {
    const users = await fetchUserList()
    userOptions.value = users.filter((u) => u.userStatus)
  }
  assignDialogVisible.value = true
}

async function submitAssign() {
  if (!assignTarget.value || assignForm.assignUserId == null) {
    ElMessage.warning('请选择指派人员')
    return
  }
  actionLoading.value = true
  try {
    const updated = await assignOrder(assignTarget.value.orderId, {
      assignUserId: assignForm.assignUserId,
    })
    ElMessage.success('指派成功')
    assignDialogVisible.value = false
    if (detail.value?.orderId === updated.orderId) {
      detail.value = updated
    }
    await refreshAll()
  } finally {
    actionLoading.value = false
  }
}

async function completeOrder(row: RepairOrderResponse) {
  const photoList = row.orderId === detail.value?.orderId ? photos.value : await fetchOrderPhotos(row.orderId)
  if (!hasValidPhoto(photoList, 'BEFORE') || !hasValidPhoto(photoList, 'AFTER')) {
    await showDetail(row.orderId)
    ElMessage.warning('请先上传有效的到场照和完工照，再完成工单')
    return
  }
  await ElMessageBox.confirm(
    `确认将工单标记为已完成？\n设备：${row.deviceId}`,
    '完成工单',
    { type: 'warning', confirmButtonText: '确认完成', cancelButtonText: '取消' },
  )
  actionLoading.value = true
  try {
    const updated = await updateOrderStatus(row.orderId, { orderStatus: 2 })
    ElMessage.success('工单已完成')
    if (detail.value?.orderId === updated.orderId) {
      detail.value = updated
    }
    await refreshAll()
  } finally {
    actionLoading.value = false
  }
}

onMounted(async () => {
  await refreshAll()
  // 从设备台账等页面跳转过来时带 orderId，直接打开该工单详情；
  // 打开后清掉查询参数，避免刷新或返回时又弹一次。
  const orderId = typeof route.query.orderId === 'string' ? route.query.orderId : ''
  if (orderId) {
    router.replace({ path: route.path, query: {} })
    try {
      await showDetail(orderId)
    } catch {
      ElMessage.warning('该工单不存在或已被删除')
    }
  }
})

onBeforeUnmount(() => {
  revokePhotoUrls()
})
</script>

<template>
  <div class="page-container">
    <div class="page-header">
      <div>
        <h2>抢修工单</h2>
        <p class="page-desc">漏损告警自动生成抢修工单，左侧选中即可查看 AI 研判与现场影像</p>
      </div>
    </div>

    <div class="order-kpi">
      <StatCard
        v-for="c in kpiCards"
        :key="c.title"
        :title="c.title"
        :value="c.value"
        :color="c.color"
        :description="c.description"
      >
        <template #icon>
          <el-icon><component :is="c.icon" /></el-icon>
        </template>
      </StatCard>
    </div>

    <div class="order-layout">
      <!-- 左：工单列表 -->
      <aside class="page-card order-list">
        <div class="order-tabs">
          <button
            v-for="tab in statusTabs"
            :key="tab.label"
            type="button"
            class="order-tab"
            :class="{ 'is-active': query.orderStatus === tab.value }"
            @click="switchStatus(tab.value)"
          >
            {{ tab.label }}
            <span class="order-tab__count">{{ tab.count }}</span>
          </button>
        </div>

        <div class="order-filters">
          <el-input
            v-model="query.deviceId"
            size="small"
            placeholder="搜索设备 ID"
            clearable
            :prefix-icon="Search"
            @keyup.enter="search"
            @clear="search"
          />
          <el-select
            v-model="query.leakLevel"
            size="small"
            placeholder="漏损等级"
            clearable
            @change="search"
          >
            <el-option v-for="l in LEAK_LEVELS" :key="l.value" :label="l.label" :value="l.value" />
          </el-select>
          <el-button size="small" :icon="Refresh" circle title="刷新" @click="resetFilter" />
        </div>

        <div v-loading="loading" class="order-rows">
          <button
            v-for="row in orders"
            :key="row.orderId"
            type="button"
            class="order-row"
            :class="[
              `order-row--l${row.leakLevel}`,
              { 'is-active': row.orderId === activeOrderId },
            ]"
            @click="selectOrder(row)"
          >
            <span class="order-row__band" />
            <div class="order-row__main">
              <div class="order-row__top">
                <strong>{{ row.deviceId }}</strong>
                <el-tag
                  :type="row.leakLevel >= 3 ? 'danger' : row.leakLevel === 2 ? 'warning' : 'info'"
                  size="small"
                  effect="light"
                >
                  {{ row.leakLevelName }}
                </el-tag>
              </div>
              <p class="order-row__loc">
                {{ row.zoneName ?? '未分区' }}<template v-if="row.leakLocation"> · {{ row.leakLocation }}</template>
              </p>
              <div class="order-row__meta">
                <span class="order-row__status" :class="`is-s${row.orderStatus}`">
                  {{ row.orderStatusName }}
                </span>
                <span class="order-row__assignee">{{ assigneeText(row) }}</span>
                <time>{{ shortTime(row.createTime) }}</time>
              </div>
            </div>
          </button>

          <div v-if="!loading && !orders.length" class="order-rows__empty">
            没有符合条件的工单
          </div>
        </div>

        <div v-if="total > query.size" class="order-list__pager">
          <el-pagination
            v-model:current-page="query.page"
            small
            layout="prev, pager, next"
            :page-size="query.size"
            :total="total"
            @current-change="loadData"
          />
        </div>
      </aside>

      <!-- 右：工单详情 -->
      <section v-loading="detailLoading" class="order-detail">
        <template v-if="detail">
          <div class="page-card detail-head">
            <div class="detail-head__main">
              <div class="detail-head__title">
                <h3>{{ detail.deviceId }}</h3>
                <span class="level-chip" :class="`level-chip--l${detail.leakLevel}`">
                  {{ detail.leakLevelName }}
                </span>
                <span class="status-chip" :class="`status-chip--s${detail.orderStatus}`">
                  {{ detail.orderStatusName }}
                </span>
              </div>
              <p class="detail-head__sub">
                工单 {{ detail.orderId.slice(0, 8) }} · {{ prettyTime(detail.createTime) }} 创建
              </p>
            </div>
            <div class="detail-head__actions">
              <el-button
                v-if="canAssignRow(detail)"
                type="primary"
                plain
                :disabled="actionLoading"
                @click="openAssign(detail)"
              >
                指派人员
              </el-button>
              <el-button
                v-if="canCompleteRow(detail)"
                type="success"
                :disabled="actionLoading"
                @click="completeOrder(detail)"
              >
                完成工单
              </el-button>
            </div>
          </div>

          <!-- AI 研判 -->
          <section v-if="detail.eventType || detail.candidatePipes?.length" class="page-card ai-card">
            <div class="ai-card__head">
              <span class="ai-card__badge">AI 研判</span>
              <strong class="ai-card__event">{{ detail.eventTypeName ?? '事件类型未记录' }}</strong>
              <span v-if="detail.confidence != null" class="ai-card__conf">
                {{ Math.round(detail.confidence * 100) }}%
              </span>
            </div>
            <p class="ai-card__line">
              <template v-if="detail.candidatePipes?.length">
                最疑似管段 <b>{{ detail.candidatePipes[0].pipeId }}</b>
              </template>
              <template v-else>暂无候选管段</template>
              <template v-if="detail.evidenceType"> · 证据 {{ detail.evidenceType }}</template>
              <template v-if="detail.modelVersion"> · 模型 {{ detail.modelVersion }}</template>
            </p>
            <div v-if="detail.confidence != null" class="ai-card__bar">
              <span
                class="ai-card__bar-fill"
                :style="{ width: `${Math.min(100, Math.round(detail.confidence * 100))}%` }"
              />
            </div>
          </section>

          <!-- 基础信息 -->
          <section class="page-card detail-card">
            <h4 class="detail-card__title">基础信息</h4>
            <div class="kv-grid">
              <div class="kv">
                <span>设备类型</span>
                <b>{{ detail.deviceTypeName ?? '—' }}</b>
              </div>
              <div class="kv">
                <span>DMA 分区</span>
                <b>{{ detail.zoneName ?? '—' }}</b>
              </div>
              <div class="kv">
                <span>漏损位置</span>
                <b>{{ detail.leakLocation ?? '—' }}</b>
              </div>
              <div class="kv">
                <span>指派人员</span>
                <b>{{ assigneeText(detail) }}</b>
              </div>
              <div class="kv">
                <span>创建时间</span>
                <b class="kv__mono">{{ prettyTime(detail.createTime) }}</b>
              </div>
              <div class="kv">
                <span>完成时间</span>
                <b class="kv__mono">{{ prettyTime(detail.finishTime) }}</b>
              </div>
            </div>
          </section>

          <!-- AI 候选管段 -->
          <section v-if="detail.candidatePipes?.length" class="page-card ai-candidates">
            <div class="ai-candidates__head">
              <h4 class="detail-card__title">AI 候选管段</h4>
              <span>按疑似度排序，Top-1 已在管网一张图高亮；得分是候选之间的相对排序，不是米级定位</span>
            </div>
            <ol class="ai-candidates__list">
              <li v-for="(c, idx) in detail.candidatePipes" :key="c.pipeId" class="ai-candidates__item">
                <span class="ai-candidates__rank" :class="{ 'is-top': idx === 0 }">{{ idx + 1 }}</span>
                <div class="ai-candidates__main">
                  <strong>{{ c.pipeId }}</strong>
                  <span>{{ c.fromNode }} → {{ c.toNode }}</span>
                  <em v-if="c.evidence">{{ c.evidence }}</em>
                </div>
                <el-progress
                  class="ai-candidates__bar"
                  :percentage="Math.round(c.score * 100)"
                  :stroke-width="8"
                  :show-text="false"
                  :color="idx === 0 ? '#185fa5' : '#a8ccec'"
                />
              </li>
            </ol>
          </section>

          <!-- 现场影像 -->
          <section class="page-card photo-evidence" aria-labelledby="photo-evidence-title">
            <div class="photo-evidence__head">
              <div>
                <h4 id="photo-evidence-title" class="detail-card__title">现场影像证据</h4>
                <p>先拍到场照，维修完成后再拍完工照；两类照片齐全后才可闭环。</p>
              </div>
              <el-tag
                :type="photoRequirementLabel === '证据齐全' ? 'success' : 'warning'"
                effect="light"
                round
              >
                {{ photoRequirementLabel }}
              </el-tag>
            </div>

            <div v-loading="photosLoading" class="photo-stages">
              <article v-for="stage in photoStages" :key="stage.value" class="photo-stage-card">
                <div class="photo-stage-card__head">
                  <div>
                    <strong>{{ stage.title }}</strong>
                    <span>{{ stage.helper }}</span>
                  </div>
                  <el-tag
                    size="small"
                    :type="hasValidPhoto(photos, stage.value) ? 'success' : 'info'"
                    effect="plain"
                  >
                    {{ hasValidPhoto(photos, stage.value) ? '已完成' : '待拍摄' }}
                  </el-tag>
                </div>

                <div v-if="photosFor(stage.value).length" class="photo-grid">
                  <div v-for="photo in photosFor(stage.value)" :key="photo.photoId" class="photo-tile">
                    <img
                      v-if="photoUrls[photo.photoId]"
                      :src="photoUrls[photo.photoId]"
                      :alt="`${stage.title}：${photo.originalName ?? '现场照片'}`"
                      loading="lazy"
                    />
                    <div v-else class="photo-tile__placeholder">照片加载中</div>
                    <div class="photo-tile__badge">
                      <el-tag :type="qualityTagType(photo.qualityStatus)" size="small" effect="dark">
                        {{ qualityLabel(photo.qualityStatus) }}
                      </el-tag>
                    </div>
                    <button
                      v-if="canDeletePhoto && detail.orderStatus !== 2"
                      class="photo-tile__delete"
                      type="button"
                      :aria-label="`删除${stage.title}`"
                      :disabled="photoUploadLoading"
                      @click="removePhoto(photo)"
                    >
                      <el-icon><DeleteIcon /></el-icon>
                    </button>
                    <span
                      class="photo-tile__meta"
                      :title="photo.qualityReasons ?? undefined"
                    >
                      {{ photo.latitude != null ? '已记录定位' : '未获取定位' }} · {{ photo.width }}×{{ photo.height }}
                    </span>
                  </div>
                </div>
                <div v-else class="photo-stage-card__empty">还没有{{ stage.title }}</div>

                <div v-if="canUploadPhoto && detail.orderStatus !== 2" class="photo-stage-card__actions">
                  <el-button
                    type="primary"
                    plain
                    :icon="Camera"
                    :loading="photoUploadLoading && photoUploadStage === stage.value"
                    :disabled="photoUploadLoading"
                    @click="choosePhoto(stage.value, 'camera')"
                  >
                    拍照上传
                  </el-button>
                  <el-button
                    plain
                    :icon="Picture"
                    :disabled="photoUploadLoading"
                    @click="choosePhoto(stage.value, 'gallery')"
                  >
                    从相册选择
                  </el-button>
                </div>
              </article>
            </div>

            <p class="photo-evidence__hint" aria-live="polite">
              <span class="photo-evidence__hint-dot" />
              AI检查清晰度、亮度和重复照片；“建议复核”不会阻断上传，但完成工单仍需人工确认。
            </p>
          </section>

          <!-- 流转记录 -->
          <section class="page-card detail-card">
            <h4 class="detail-card__title">流转记录</h4>
            <ol class="timeline">
              <li
                v-for="(item, idx) in timelineItems"
                :key="idx"
                class="timeline__item"
                :class="`timeline__item--${item.tone}`"
              >
                <span class="timeline__dot" />
                <div class="timeline__body">
                  <div class="timeline__row">
                    <strong>{{ item.title }}</strong>
                    <time v-if="item.time">{{ item.time }}</time>
                  </div>
                  <p>{{ item.desc }}</p>
                </div>
              </li>
            </ol>
          </section>
        </template>

        <!-- 空态 -->
        <div v-else class="page-card detail-empty">
          <svg viewBox="0 0 120 120" class="detail-empty__art" aria-hidden="true">
            <rect x="30" y="24" width="60" height="74" rx="9" fill="#eef4fb" stroke="#c7ddf5" stroke-width="2" />
            <rect x="48" y="15" width="24" height="14" rx="5" fill="#fff" stroke="#a8ccec" stroke-width="2" />
            <path d="M44 52h32M44 66h26M44 80h18" stroke="#a8ccec" stroke-width="4" stroke-linecap="round" />
            <circle cx="82" cy="84" r="16" fill="#fff" stroke="#185fa5" stroke-width="2.5" />
            <path d="M93 95l9 9" stroke="#185fa5" stroke-width="3.5" stroke-linecap="round" />
          </svg>
          <p class="detail-empty__title">请在左侧选择工单查看详情</p>
          <span class="detail-empty__desc">AI 研判、基础信息、现场影像与流转记录都会显示在这里</span>
        </div>
      </section>
    </div>

    <input
      ref="cameraInput"
      class="photo-input"
      type="file"
      accept="image/jpeg,image/png"
      capture="environment"
      @change="handlePhotoInput"
    />
    <input
      ref="galleryInput"
      class="photo-input"
      type="file"
      accept="image/jpeg,image/png"
      @change="handlePhotoInput"
    />

    <el-dialog v-model="assignDialogVisible" title="指派处理人" width="400px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="工单设备">
          <span>{{ assignTarget?.deviceId }}</span>
        </el-form-item>
        <el-form-item label="处理人" required>
          <el-select
            v-model="assignForm.assignUserId"
            placeholder="选择处理人"
            filterable
            style="width: 100%"
          >
            <el-option
              v-for="u in userOptions"
              :key="u.userId"
              :label="`${u.username}（${u.roleName}）`"
              :value="u.userId"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="assignDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="actionLoading" @click="submitAssign">确认指派</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;

/* ------------------------------------------------------------------ */
/* 顶部概览                                                            */
/* ------------------------------------------------------------------ */

.order-kpi {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 14px;
}

/* ------------------------------------------------------------------ */
/* 主从布局                                                            */
/* ------------------------------------------------------------------ */

.order-layout {
  display: grid;
  grid-template-columns: 376px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}

/* ------------------------------------------------------------------ */
/* 左：工单列表                                                        */
/* ------------------------------------------------------------------ */

.order-list {
  position: sticky;
  top: 12px;
  display: flex;
  flex-direction: column;
  padding: 0;
  overflow: hidden;
}

.order-tabs {
  display: flex;
  gap: 2px;
  padding: 6px 8px 0;
  overflow-x: auto;
  border-bottom: 1px solid $border-color;
  background: $bg-panel;

  &::-webkit-scrollbar {
    height: 0;
  }
}

.order-tab {
  position: relative;
  flex: 1 1 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 9px 6px 10px;
  border: 0;
  border-radius: 6px 6px 0 0;
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.2;
  white-space: nowrap;
  color: $text-secondary;
  cursor: pointer;
  transition:
    color 0.18s,
    background 0.18s;

  &::after {
    content: '';
    position: absolute;
    left: 10px;
    right: 10px;
    bottom: 0;
    height: 2px;
    border-radius: 2px 2px 0 0;
    background: transparent;
    transition: background 0.18s;
  }

  &__count {
    padding: 3px 6px;
    border-radius: 999px;
    background: $bg-inset;
    font-size: 11px;
    line-height: 1;
    color: $text-tertiary;
    font-variant-numeric: tabular-nums;
    transition:
      background 0.18s,
      color 0.18s;
  }

  &:hover {
    background: $bg-panel-2;
    color: $text-primary;
  }

  &.is-active {
    color: $primary-color;
    font-weight: 600;

    &::after {
      background: $primary-color;
    }

    .order-tab__count {
      background: $primary-bg;
      color: $primary-color;
    }
  }
}

.order-filters {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 96px auto;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-bottom: 1px solid $border-color;
  background: $bg-panel;
}

.order-rows {
  flex: 1 1 auto;
  min-height: 260px;
  max-height: calc(100vh - 372px);
  overflow-y: auto;
  padding: 2px 0 4px;
}

.order-row {
  position: relative;
  display: flex;
  gap: 12px;
  width: 100%;
  padding: 12px 14px 12px 0;
  border: 0;
  border-bottom: 1px solid rgba($border-color, 0.65);
  background: transparent;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 0.16s;

  &:last-child {
    border-bottom: 0;
  }

  &:hover {
    background: $bg-panel-2;
  }

  &.is-active {
    background: $primary-bg;

    .order-row__band {
      width: 4px;
    }

    .order-row__top strong {
      color: $primary-active;
    }
  }

  &__band {
    flex: 0 0 auto;
    width: 3px;
    align-self: stretch;
    border-radius: 0 3px 3px 0;
    background: $border-strong;
    transition:
      width 0.16s,
      background 0.16s;
  }

  &--l2 .order-row__band {
    background: $warning;
  }

  &--l3 .order-row__band {
    background: $danger;
  }

  &__main {
    flex: 1 1 auto;
    min-width: 0;
  }

  &__top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;

    strong {
      font-size: 14px;
      font-weight: 600;
      letter-spacing: 0.2px;
      color: $text-primary;
    }

    :deep(.el-tag) {
      height: 18px;
      padding: 0 7px;
      font-size: 11px;
      flex: 0 0 auto;
    }
  }

  &__loc {
    margin: 4px 0 6px;
    overflow: hidden;
    font-size: 12.5px;
    color: $text-secondary;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__meta {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 11.5px;
    color: $text-tertiary;

    time {
      margin-left: auto;
      font-variant-numeric: tabular-nums;
    }
  }

  &__status {
    padding: 1px 7px;
    border-radius: 999px;
    font-size: 11px;
    line-height: 16px;
    background: $bg-inset;
    color: $text-secondary;

    &.is-s0 {
      background: #fdf0dd;
      color: #b45309;
    }

    &.is-s1 {
      background: #e3f1fd;
      color: #0369a1;
    }

    &.is-s2 {
      background: #e8f7ee;
      color: #15803d;
    }
  }

  &__assignee {
    max-width: 96px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.order-rows__empty {
  padding: 56px 0;
  font-size: 13px;
  color: $text-tertiary;
  text-align: center;
}

.order-list__pager {
  display: flex;
  justify-content: center;
  padding: 8px 12px;
  border-top: 1px solid $border-color;
  background: $bg-panel;
}

/* ------------------------------------------------------------------ */
/* 右：详情                                                            */
/* ------------------------------------------------------------------ */

.order-detail {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  min-height: 420px;
}

.detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  padding: 18px 22px;

  &__main {
    min-width: 0;
  }

  &__title {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;

    h3 {
      margin: 0;
      font-size: 22px;
      font-weight: 600;
      letter-spacing: 0.3px;
      color: $text-primary;
    }
  }

  &__sub {
    margin: 7px 0 0;
    font-size: 12.5px;
    color: $text-tertiary;
    font-variant-numeric: tabular-nums;
  }

  &__actions {
    flex: 0 0 auto;
    display: flex;
    gap: 10px;
  }
}

.level-chip {
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
  line-height: 19px;

  &--l1 {
    background: #eef2f7;
    color: #475569;
  }

  &--l2 {
    background: #fdf0dd;
    color: #b45309;
  }

  &--l3 {
    background: #fdeaea;
    color: #b91c1c;
  }
}

.status-chip {
  padding: 2px 9px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 12px;
  line-height: 19px;

  &--s0 {
    border-color: #f6e0b6;
    background: #fff8ec;
    color: #b45309;
  }

  &--s1 {
    border-color: #cbe4fa;
    background: #eaf4fe;
    color: #0369a1;
  }

  &--s2 {
    border-color: #c9ebd5;
    background: #edf8f1;
    color: #15803d;
  }
}

/* AI 研判 */
.ai-card {
  padding: 15px 22px 16px 19px;
  border-color: #d3e5f8;
  border-left: 3px solid $primary-color;
  background: linear-gradient(180deg, #f3f8ff, #f9fcff);
  box-shadow: none;

  &__head {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
  }

  &__badge {
    padding: 2px 8px;
    border-radius: 6px;
    background: $primary-color;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.4px;
    color: #fff;
  }

  &__event {
    font-size: 16px;
    font-weight: 600;
    color: $text-primary;
  }

  &__conf {
    margin-left: auto;
    font-size: 20px;
    font-weight: 600;
    color: $primary-color;
    font-variant-numeric: tabular-nums;
  }

  &__line {
    margin: 9px 0 0;
    font-size: 12.5px;
    color: $text-secondary;

    b {
      font-weight: 600;
      color: $text-primary;
    }
  }

  &__bar {
    height: 5px;
    margin-top: 10px;
    border-radius: 999px;
    background: #dbeafe;
    overflow: hidden;
  }

  &__bar-fill {
    display: block;
    height: 100%;
    border-radius: inherit;
    background: linear-gradient(90deg, $primary-hover, $primary-color);
    transition: width 0.3s ease;
  }
}

/* 通用详情卡 */
.detail-card {
  padding: 16px 22px 18px;
}

.detail-card__title {
  position: relative;
  margin: 0 0 14px;
  padding-left: 9px;
  font-size: 13.5px;
  font-weight: 600;
  color: $text-primary;

  &::before {
    content: '';
    position: absolute;
    left: 0;
    top: 50%;
    width: 3px;
    height: 13px;
    border-radius: 2px;
    background: $primary-color;
    transform: translateY(-50%);
  }
}

/* 基础信息键值栅格 */
.kv-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1px;
  border: 1px solid $border-color;
  border-radius: $card-radius-sm;
  background: $border-color;
  overflow: hidden;
}

.kv {
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 11px 14px;
  background: $bg-panel;

  span {
    flex: 0 0 72px;
    font-size: 12.5px;
    color: $text-tertiary;
  }

  b {
    flex: 1 1 auto;
    min-width: 0;
    font-size: 13px;
    font-weight: 500;
    color: $text-primary;
    word-break: break-all;
  }
}

.kv b.kv__mono {
  font-family: ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace;
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
}

/* AI 候选管段 */
.ai-candidates {
  padding: 16px 22px 16px;

  &__head {
    margin-bottom: 12px;

    h4 {
      margin-bottom: 0;
    }

    > span {
      display: block;
      margin-top: 6px;
      font-size: 12px;
      line-height: 1.6;
      color: $text-tertiary;
    }
  }

  &__list {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  &__item {
    display: grid;
    grid-template-columns: 22px minmax(0, 1fr) 132px;
    align-items: center;
    gap: 12px;
    padding: 9px 12px;
    border-radius: $card-radius-sm;
    background: $bg-panel-2;
  }

  &__rank {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 22px;
    height: 22px;
    border-radius: 7px;
    background: #eef2f7;
    font-size: 11.5px;
    font-weight: 600;
    color: $text-secondary;

    &.is-top {
      background: $primary-color;
      color: #fff;
    }
  }

  &__main {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;

    strong {
      font-size: 13px;
      color: $text-primary;
    }

    span {
      font-size: 12px;
      color: $text-secondary;
    }

    em {
      font-style: normal;
      font-size: 11.5px;
      color: $text-tertiary;
    }
  }

  &__bar {
    :deep(.el-progress-bar__outer) {
      background: #dbeafe;
    }
  }
}

/* 现场影像 */
.photo-evidence {
  padding: 16px 22px 18px;

  &__head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
    margin-bottom: 14px;

    h4 {
      margin-bottom: 0;
    }

    p {
      margin: 6px 0 0;
      font-size: 12px;
      line-height: 1.6;
      color: $text-tertiary;
    }
  }

  &__hint {
    display: flex;
    align-items: center;
    gap: 7px;
    margin: 12px 0 0;
    font-size: 11.5px;
    line-height: 1.6;
    color: $text-tertiary;
  }

  &__hint-dot {
    flex: 0 0 auto;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: $primary-color;
  }
}

.photo-stages {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.photo-stage-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid $border-color;
  border-radius: $card-radius-sm;
  background: $bg-panel;

  &__head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;

    strong {
      display: block;
      font-size: 13px;
      color: $text-primary;
    }

    > div > span {
      display: block;
      margin-top: 3px;
      font-size: 11.5px;
      line-height: 1.5;
      color: $text-tertiary;
    }
  }

  &__empty {
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 26px 0;
    border: 1px dashed $border-strong;
    border-radius: 8px;
    background: $bg-panel-2;
    font-size: 12px;
    color: $text-tertiary;
  }

  &__actions {
    display: flex;
    gap: 8px;
  }
}

.photo-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.photo-tile {
  position: relative;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  border-radius: 8px;
  background: $bg-inset;

  img {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }

  &__placeholder {
    display: flex;
    align-items: center;
    justify-content: center;
    height: 100%;
    font-size: 11.5px;
    color: $text-tertiary;
  }

  &__badge {
    position: absolute;
    left: 6px;
    top: 6px;

    :deep(.el-tag) {
      height: 18px;
      padding: 0 5px;
      font-size: 10px;
    }
  }

  &__delete {
    position: absolute;
    right: 6px;
    top: 6px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 22px;
    height: 22px;
    padding: 0;
    border: 0;
    border-radius: 50%;
    background: rgba(15, 23, 42, 0.55);
    font-size: 12px;
    color: #fff;
    cursor: pointer;
    transition: background 0.16s;

    &:hover {
      background: $danger;
    }
  }

  &__meta {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    padding: 10px 6px 3px;
    background: linear-gradient(to top, rgba(15, 23, 42, 0.66), transparent);
    font-size: 10px;
    color: #fff;
  }
}

.photo-input {
  display: none;
}

/* 流转时间轴 */
.timeline {
  margin: 0;
  padding: 0;
  list-style: none;

  &__item {
    position: relative;
    padding: 0 0 18px 22px;

    &::before {
      content: '';
      position: absolute;
      left: 5px;
      top: 15px;
      bottom: 0;
      width: 1px;
      background: $border-color;
    }

    &:last-child {
      padding-bottom: 0;

      &::before {
        display: none;
      }
    }

    &--done .timeline__dot {
      border-color: $primary-color;
      background: $primary-color;
      box-shadow: 0 0 0 3px rgba(24, 95, 165, 0.12);
    }

    &--wait .timeline__row strong {
      font-weight: 400;
      color: $text-secondary;
    }
  }

  &__dot {
    position: absolute;
    left: 0;
    top: 4px;
    width: 11px;
    height: 11px;
    border: 2px solid $border-strong;
    border-radius: 50%;
    background: #fff;
  }

  &__body {
    min-width: 0;

    p {
      margin: 3px 0 0;
      font-size: 12px;
      color: $text-secondary;
    }
  }

  &__row {
    display: flex;
    align-items: baseline;
    gap: 10px;

    strong {
      font-size: 13px;
      font-weight: 500;
      color: $text-primary;
    }

    time {
      font-size: 11.5px;
      color: $text-tertiary;
      font-variant-numeric: tabular-nums;
    }
  }
}

/* 空态 */
.detail-empty {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 420px;
  padding: 48px 24px;

  &__art {
    width: 132px;
    height: 132px;
    opacity: 0.9;
  }

  &__title {
    margin: 14px 0 0;
    font-size: 15px;
    font-weight: 500;
    color: $text-secondary;
  }

  &__desc {
    margin-top: 6px;
    font-size: 12.5px;
    color: $text-tertiary;
    text-align: center;
  }
}

/* ------------------------------------------------------------------ */
/* 响应式                                                              */
/* ------------------------------------------------------------------ */

@media (max-width: 1280px) {
  .order-layout {
    grid-template-columns: 336px minmax(0, 1fr);
  }
}

@media (max-width: 1080px) {
  .order-kpi {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .order-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .order-list {
    position: static;
  }

  .order-rows {
    max-height: 420px;
  }

  .ai-candidates__item {
    grid-template-columns: 22px minmax(0, 1fr);
  }

  .ai-candidates__bar {
    grid-column: 1 / -1;
  }
}

@media (max-width: 760px) {
  .kv-grid,
  .photo-stages {
    grid-template-columns: minmax(0, 1fr);
  }

  .detail-head {
    flex-direction: column;

    &__actions {
      width: 100%;

      :deep(.el-button) {
        flex: 1 1 auto;
      }
    }
  }
}
</style>
