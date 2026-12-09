<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <view class="head">
      <view class="head-l">
        <text class="hi">抢修<text class="hi-name">工单</text></text>
        <text class="sub">{{ subline }}</text>
      </view>
      <view class="icon-btn" hover-class="press" :hover-stay-time="60" @click="onRefresh">
        <text class="fas fa-sync-alt" :class="{ spin: loading }"></text>
      </view>
    </view>

    <!-- 状态统计（点击即筛选）。
         调度视角 4 格（含「待派单」），工人视角 3 格 ——
         工人受数据权限约束看不到未派单的工单，「待派单」恒为 0，显示出来是死格子。 -->
    <view class="stats">
      <view
        class="stat"
        v-for="(c, i) in statCells"
        :key="c.label + i"
        hover-class="press"
        :hover-stay-time="60"
        @click="setFilter(c.key)"
      >
        <text class="stat-n" :class="c.cls">{{ c.n }}</text>
        <text class="stat-l">{{ c.label }}</text>
      </view>
    </view>

    <!-- 状态筛选 -->
    <view class="chips">
      <view class="chip" v-for="c in chips" :key="c.key" :class="{ on: filter === c.key }" @click="setFilter(c.key)">
        <text>{{ c.label }}</text>
      </view>
    </view>

    <view v-if="loading && !orders.length" class="hint">
      <text class="hint-t">正在加载工单…</text>
    </view>

    <view v-else-if="!orders.length" class="empty">
      <text class="empty-ic fas fa-clipboard-check"></text>
      <text class="empty-t">{{ emptyText }}</text>
      <text class="empty-s">{{ emptySub }}</text>
    </view>

    <!-- 工单卡：等级色标 + 分区大字号，工人扫一眼定位 -->
    <view class="order" v-for="o in orders" :key="o.orderId" hover-class="press" :hover-stay-time="60" @click="openOrder(o)">
      <view class="order-top">
        <view class="order-tagline">
          <text class="lvl" :class="lvlCls(o.leakLevel)">{{ o.leakLevelName || '—' }}</text>
          <text class="order-zone">{{ o.zoneName || '未知分区' }}</text>
        </view>
        <text class="st" :class="stCls(o)">{{ stName(o) }}</text>
      </view>

      <view class="order-dev">
        <text class="dev-id">{{ o.deviceId }}</text>
        <text class="dev-t">{{ o.deviceTypeName || '设备' }}</text>
        <text class="dev-assign" v-if="o.assignUserName">{{ o.assignUserName }}</text>
      </view>

      <view class="order-loc" v-if="o.leakLocation">
        <text class="loc-k">AI 研判</text>
        <text class="loc-v">{{ o.leakLocation }}</text>
      </view>

      <view class="order-foot">
        <text class="foot-t">{{ fmtTime(o.createTime) }}</text>
        <text class="foot-more">{{ o.orderStatus === 2 ? '查看记录' : '去处理' }} ›</text>
      </view>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 30) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, computed } from 'vue'
import { onShow, onPullDownRefresh } from '@dcloudio/uni-app'
import { fetchOrderPage, fetchOrderStats } from '@/common/api.js'
import { loadMe as loadAuth, has } from '@/common/auth.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
const userName = ref('')
const loading = ref(false)
const filter = ref('all')

/** 后端 /api/order/statistics 返回值（受数据权限约束：工人只统计自己的单） */
const stats = ref({ total: 0, pending: 0, inProgress: 0, completed: 0 })
const orders = ref([])

/**
 * 「待处理」的二次拆分：后端 statistics 只给 pending 总数，
 * 这里再拉一次待处理列表，按 assignUserId 区分「待派单 / 待接单」。
 * 拉取失败时退回 pending 总数，不显示错误的拆分值。
 */
const pendingSplit = ref({ unassigned: 0, assigned: 0 })

const chips = [
  { key: 'all', label: '全部' },
  { key: 'todo', label: '待处理' },
  { key: 'doing', label: '处理中' },
  { key: 'done', label: '已完成' },
]

/** 筛选 key → 后端 orderStatus（all 不带该参数） */
const STATUS_OF = { all: null, todo: 0, doing: 1, done: 2 }

/**
 * 调度视角判定：持 `api:order:assign`（能给别人派单）才是调度视角。
 * 用权限码而非 roleId —— 将来给"片区调度员"授权时界面自动切换，不改代码。
 *
 * 为什么必须区分：工人受数据权限 `data:order:own` 约束，**看不到未派单的工单**，
 * 所以「待派单」这一格对工人恒为 0，是个死格子，不该显示。
 */
const isDispatcher = computed(() => has('api:order:assign'))

/** 统计格：调度 4 格（含待派单），工人 3 格（去掉恒 0 的待派单） */
const statCells = computed(() => {
  const cells = []
  if (isDispatcher.value) {
    cells.push({ key: 'todo', n: pendingSplit.value.unassigned, label: '待派单', cls: 'c-err' })
    cells.push({ key: 'todo', n: pendingSplit.value.assigned, label: '待接单', cls: 'c-brand' })
  } else {
    cells.push({ key: 'todo', n: stats.value.pending, label: '待接单', cls: 'c-brand' })
  }
  cells.push({ key: 'doing', n: stats.value.inProgress, label: '处理中', cls: 'c-warn' })
  cells.push({ key: 'done', n: stats.value.completed, label: '已完成', cls: 'c-ok' })
  return cells
})

const subline = computed(() => {
  const who = userName.value || (isDispatcher.value ? '调度' : '维修工人')
  if (isDispatcher.value) {
    const n = pendingSplit.value.unassigned || 0
    return who + ' · ' + (n > 0 ? n + ' 单待派发' : '暂无待派发')
  }
  const n = stats.value.pending || 0
  return who + ' · ' + (n > 0 ? n + ' 单待接单' : '暂无待接单')
})

const emptyText = computed(() => {
  if (filter.value === 'todo') return isDispatcher.value ? '没有待派单或待接单的工单' : '没有待接单的工单'
  if (filter.value === 'doing') return '没有处理中的工单'
  if (filter.value === 'done') return '还没有已完成的工单'
  // 「暂无工单」对工人是误导——系统里有单，只是没派给他
  return isDispatcher.value ? '暂无工单' : '当前没有指派给你的工单'
})
const emptySub = computed(() =>
  filter.value === 'all' ? '调度派单后会出现在这里，下拉可刷新' : '切换上方筛选项查看其它状态'
)

/* ── 数据加载 ───────────────────────────── */

async function loadStats() {
  try {
    const s = await fetchOrderStats()
    if (s) stats.value = { ...stats.value, ...s }
  } catch (e) {
    /* 统计失败不清零，保留上次值，避免界面显示成 0 造成误导 */
  }

  // 拆分「待派单 / 待接单」——只有调度视角需要（工人看不到未派单的单，算了也是 0），省一次请求
  if (!isDispatcher.value) {
    pendingSplit.value = { unassigned: 0, assigned: stats.value.pending || 0 }
    return
  }
  try {
    const pg = await fetchOrderPage({ page: 1, size: 200, orderStatus: 0 })
    const list = (pg && pg.records) || []
    const unassigned = list.filter(o => o.assignUserId == null).length
    pendingSplit.value = { unassigned, assigned: list.length - unassigned }
  } catch (e) {
    const n = stats.value.pending || 0
    pendingSplit.value = { unassigned: n, assigned: 0 }
  }
}

async function loadList() {
  loading.value = true
  try {
    const pg = await fetchOrderPage({
      page: 1,
      size: 50,
      orderStatus: STATUS_OF[filter.value],
    })
    orders.value = (pg && pg.records) || []
  } catch (e) {
    orders.value = []
    uni.showToast({ title: e.message || '工单加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

async function loadMe() {
  // 统一走 common/auth.js：同时拿到身份与权限（权限决定统计格数量）
  const me = await loadAuth()
  userName.value = (me && me.username) || ''
}

async function loadAll() {
  // ⚠️ 必须先取权限：isDispatcher 决定统计格数量与是否拉待派单数量
  await loadMe()
  await Promise.all([loadStats(), loadList()])
}

onShow(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }

  // 首页「待处理工单」KPI 跳转时预筛到待接单
  const f = uni.getStorageSync('orderFilter')
  if (f) {
    filter.value = f === 'pending' ? 'todo' : f
    uni.removeStorageSync('orderFilter')
  }
  loadAll()
})

onPullDownRefresh(async () => {
  await loadAll()
  uni.stopPullDownRefresh()
})

/* ── 交互 ───────────────────────────────── */

function setFilter(k) {
  if (filter.value === k) return
  filter.value = k
  loadList()
}

async function onRefresh() {
  if (loading.value) return
  await loadAll()
  uni.showToast({ title: '已刷新', icon: 'none' })
}

function openOrder(o) {
  uni.navigateTo({
    url: '/pages/order/detail?id=' + encodeURIComponent(o.orderId),
    // 跳转失败不能静默吞掉：若新增页面未随 App 重启生效，navigateTo 会失败且无任何提示
    fail: (err) => {
      console.error('[order] navigateTo fail:', err)
      uni.showToast({
        title: '打开失败：' + ((err && err.errMsg) || '页面未生效，请重新运行 App'),
        icon: 'none',
        duration: 3000,
      })
    },
  })
}

/* ── 展示辅助 ───────────────────────────── */

/** 状态名：待处理(0) 区分「待派单 / 待接单」，这正是管理员要看的接取情况 */
function stName(o) {
  if (o.orderStatus === 2) return '已完成'
  if (o.orderStatus === 1) return '处理中'
  return o.assignUserId == null ? '待派单' : '待接单'
}
function stCls(o) {
  if (o.orderStatus === 2) return 'ok'
  if (o.orderStatus === 1) return 'doing'
  return o.assignUserId == null ? 'off' : 'todo'
}
/** 漏损等级：1 一般 / 2 较重 / 3 严重 */
function lvlCls(l) {
  return l === 3 ? 'lv3' : l === 2 ? 'lv2' : 'lv1'
}

/** ISO 时间 → "09-16 11:45" */
function fmtTime(t) {
  if (!t) return '—'
  const s = String(t).replace('T', ' ')
  return s.length >= 16 ? s.slice(5, 16) : s
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .6; }
.spin { animation: rot 1s linear infinite; }
@keyframes rot { to { transform: rotate(360deg); } }

.head { display: flex; align-items: flex-start; justify-content: space-between; padding: 16rpx 4rpx 24rpx; }
.head-l { flex: 1; }
.hi { font-size: 44rpx; font-weight: 800; color: $ink; display: block; }
.hi-name { color: $brand-primary; }
.sub { font-size: 24rpx; color: $ink-3; margin-top: 8rpx; display: block; }
.icon-btn { width: 80rpx; height: 80rpx; border-radius: 26rpx; background: $surface; display: flex; align-items: center; justify-content: center; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.06); font-size: 32rpx; color: $ink-2; }

/* 统计条：颜色即语义 */
.stats { display: flex; gap: 12rpx; margin-bottom: 24rpx; }
.stat { flex: 1; background: $surface; border-radius: 22rpx; padding: 20rpx 10rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); text-align: center; }
.stat-n { font-size: 40rpx; font-weight: 800; display: block; line-height: 1.1; }
.stat-l { font-size: 20rpx; color: $ink-3; margin-top: 6rpx; display: block; }
.c-err { color: #D13B2B; }
.c-brand { color: $brand-primary; }
.c-warn { color: #E6A23C; }
.c-ok { color: #1E8E5A; }

/* 筛选胶囊 */
.chips { display: flex; gap: 14rpx; margin-bottom: 24rpx; }
.chip { flex: 1; text-align: center; padding: 16rpx 0; border-radius: $r-pill; background: $surface-2; font-size: 24rpx; font-weight: 600; color: $ink-2; }
.chip.on { background: $brand-primary; color: #fff; }

.hint { text-align: center; padding: 90rpx 0; }
.hint-t { font-size: 26rpx; color: $ink-3; }

.order { background: $surface; border-radius: 28rpx; padding: 26rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 18rpx; }
.order-top { display: flex; justify-content: space-between; align-items: center; }
.order-tagline { display: flex; align-items: center; gap: 14rpx; flex: 1; }
.lvl { font-size: 22rpx; padding: 6rpx 18rpx; border-radius: 14rpx; font-weight: 700; }
.lvl.lv3 { background: $error-soft; color: #D13B2B; }
.lvl.lv2 { background: #FBF1E2; color: #C77B1E; }
.lvl.lv1 { background: $surface-2; color: $ink-2; }
.order-zone { font-size: 32rpx; font-weight: 800; color: $ink; }
.st { font-size: 23rpx; font-weight: 700; padding: 6rpx 20rpx; border-radius: $r-pill; }
.st.todo { background: $error-soft; color: #D13B2B; }
.st.doing { background: #FBF1E2; color: #C77B1E; }
.st.ok { background: $success-soft; color: $success; }
.st.off { background: $surface-2; color: $ink-3; }

.order-dev { display: flex; align-items: center; gap: 12rpx; margin: 18rpx 0 10rpx; }
.dev-id { font-size: 26rpx; font-weight: 700; color: $ink-2; }
.dev-t { font-size: 21rpx; color: $ink-3; background: $surface-2; padding: 4rpx 14rpx; border-radius: 10rpx; }
.dev-assign { font-size: 21rpx; color: $brand-primary-deep; background: $brand-primary-soft; padding: 4rpx 14rpx; border-radius: 10rpx; margin-left: auto; }

.order-loc { display: flex; gap: 12rpx; align-items: flex-start; margin-bottom: 16rpx; }
.loc-k { font-size: 20rpx; color: $ink-3; background: $surface-2; padding: 4rpx 12rpx; border-radius: 8rpx; flex-shrink: 0; }
.loc-v { font-size: 23rpx; color: $ink-2; line-height: 1.45; flex: 1; }

.order-foot { display: flex; justify-content: space-between; align-items: center; border-top: 1rpx dashed $border; padding-top: 16rpx; }
.foot-t { font-size: 22rpx; color: $ink-3; }
.foot-more { font-size: 23rpx; font-weight: 700; color: $brand-primary; }

.empty { text-align: center; padding: 90rpx 0; }
.empty-ic { font-size: 80rpx; color: $ink-3; }
.empty-t { font-size: 28rpx; font-weight: 700; color: $ink-2; margin-top: 24rpx; display: block; }
.empty-s { font-size: 23rpx; color: $ink-3; margin-top: 10rpx; display: block; }

.bottom-safe { width: 100%; }
</style>
