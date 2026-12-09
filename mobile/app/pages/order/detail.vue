<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <!-- 导航 -->
    <view class="nav">
      <view class="back" hover-class="press" :hover-stay-time="60" @click="back">
        <text class="fas fa-chevron-left"></text>
      </view>
      <text class="nav-t">工单详情</text>
      <view class="back ghost"></view>
    </view>

    <view v-if="!o" class="hint"><text class="hint-t">{{ err || '加载中…' }}</text></view>

    <view v-else class="body">
      <!-- 状态头 -->
      <view class="hero">
        <view class="hero-top">
          <text class="lvl" :class="lvlCls(o.leakLevel)">{{ o.leakLevelName || '—' }}漏损</text>
          <text class="st" :class="stCls">{{ stName }}</text>
        </view>
        <text class="hero-zone">{{ o.zoneName || '未知分区' }}</text>
        <text class="hero-dev">{{ o.deviceId }} · {{ o.deviceTypeName || '设备' }}</text>
      </view>

      <!-- 定位卡：显示现场真实坐标（与管网一张图同源），点击可在地图中定位该点 -->
      <view class="mapcard" hover-class="press" :hover-stay-time="60" @click="goGis">
        <view class="pin"><text class="fas fa-map-marker-alt"></text></view>
        <view class="mapcard-l">
          <text class="mapcard-t">{{ o.zoneName || '未知分区' }} · 设备节点 {{ o.deviceId }}</text>
          <text class="mapcard-coord" v-if="site">{{ site.lngText }}, {{ site.latText }}</text>
          <text class="mapcard-coord pending" v-else>现场坐标待接入</text>
          <text class="mapcard-s" v-if="site && site.pipeText">{{ site.pipeText }}</text>
          <text class="mapcard-s">点击在地图中定位该点</text>
        </view>
        <text class="fas fa-chevron-right mapcard-a"></text>
      </view>

      <!-- 工单信息 -->
      <view class="card">
        <text class="card-h">工单信息</text>
        <view class="row"><text class="k">漏损等级</text><text class="v strong" :class="{ red: o.leakLevel === 3 }">{{ o.leakLevelName || '—' }}</text></view>
        <view class="row"><text class="k">关联设备</text><text class="v">{{ o.deviceId }}</text></view>
        <view class="row"><text class="k">设备类型</text><text class="v">{{ o.deviceTypeName || '—' }}</text></view>
        <view class="row"><text class="k">所属分区</text><text class="v">{{ o.zoneName || '—' }}</text></view>
        <view class="row" v-if="o.leakLocation"><text class="k">漏损位置</text><text class="v">{{ o.leakLocation }}</text></view>
        <view class="row"><text class="k">处理人</text><text class="v">{{ o.assignUserName || '未指派' }}</text></view>
        <view class="row"><text class="k">创建时间</text><text class="v mono">{{ fmtTime(o.createTime) }}</text></view>
        <view class="row" v-if="o.finishTime"><text class="k">完工时间</text><text class="v mono">{{ fmtTime(o.finishTime) }}</text></view>
      </view>

      <!-- 漏损位置已并入「工单信息」的「漏损位置」行：
           修复后该字段 = 分区名 + 设备节点，与「所属分区 / 关联设备」同源，独立成卡会重复展示 -->

      <!-- 处理进度 -->
      <view class="card">
        <text class="card-h">处理进度</text>
        <view class="tl">
          <view class="tl-item" v-for="(s, i) in steps" :key="i">
            <view class="tl-dot" :class="s.state">
              <text v-if="s.state === 'done'" class="fas fa-check"></text>
            </view>
            <view class="tl-line" v-if="i < steps.length - 1" :class="{ done: s.state === 'done' }"></view>
            <view class="tl-body">
              <text class="tl-t" :class="{ cur: s.state === 'cur' }">{{ s.title }}</text>
              <text class="tl-s">{{ s.sub }}</text>
            </view>
          </view>
        </view>
      </view>

      <!-- 完工留痕：仅完工状态展示。说明 + 到场照 + 完工照（M5 完工留痕） -->
      <view v-if="o.orderStatus === 2" class="card finish">
        <text class="card-h">完工留痕</text>

        <view v-if="finishNote" class="f-remark">
          <text class="f-remark-ic fas fa-clipboard-check"></text>
          <text class="f-remark-t">{{ finishNote }}</text>
        </view>

        <view v-if="beforePhotos.length" class="f-sec">
          <text class="f-sec-t">到场照 · {{ beforePhotos.length }} 张</text>
          <view class="f-grid">
            <image
              v-for="(p, i) in beforePhotos"
              :key="'b' + i"
              class="f-img"
              :src="p.localPath"
              mode="aspectFill"
              @click="previewPhoto(beforeUrls, i)"
            />
          </view>
        </view>

        <view v-if="afterPhotos.length" class="f-sec">
          <text class="f-sec-t">完工照 · {{ afterPhotos.length }} 张</text>
          <view class="f-grid">
            <image
              v-for="(p, i) in afterPhotos"
              :key="'a' + i"
              class="f-img"
              :src="p.localPath"
              mode="aspectFill"
              @click="previewPhoto(afterUrls, i)"
            />
          </view>
        </view>

        <text v-if="!finishNote && !finishPhotos.length" class="f-empty">本次完工未填写说明或照片</text>
        <text v-else-if="!finishNote" class="f-empty">处理说明由上报人本机保存（后端工单暂无该字段），换设备不可见</text>
      </view>

      <view class="pad" :style="{ height: (safeBottom + 150) + 'px' }"></view>

      <!-- 底部操作：主按钮在拇指区 -->
      <view class="cta" :style="{ paddingBottom: (safeBottom + 20) + 'px' }">
        <view class="ghost-btn" hover-class="press" :hover-stay-time="60" @click="goGis">
          <text>管网定位</text>
        </view>
        <view v-if="o.orderStatus === 2" class="done-btn"><text>工单已完成</text></view>
        <view v-else-if="!canAct" class="done-btn"><text>{{ lockHint }}</text></view>
        <view v-else class="primary-btn" :class="{ busy: busy }" hover-class="press" :hover-stay-time="60" @click="onPrimary">
          <text>{{ busy ? '处理中…' : (o.orderStatus === 0 ? '接单并开始处理' : '标记完工') }}</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
import { ref, computed } from 'vue'
import { onLoad, onShow } from '@dcloudio/uni-app'
import {
  fetchOrderDetail,
  updateOrderStatus,
  fetchGisOverview,
  fetchOrderPhotos,
  fetchOrderPhotoLocalPath,
  getLocalFinishNote,
} from '@/common/api.js'
import { loadMe as loadAuth, has } from '@/common/auth.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
const orderId = ref('')
const o = ref(null)
const err = ref('')
const busy = ref(false)

/** 完工留痕照片 [{ photoStage, localPath }] 与处理说明（说明来自本机缓存） */
const finishPhotos = ref([])
const finishNote = ref('')

/**
 * 现场位置：工单本身不带坐标（后端 pipe_device 无经纬度字段），
 * 但设备编号 = 管段 pipe_topology.node_start / node_end，
 * 因此从「管网一张图」接口的管段端点反解坐标 —— 与地图同源，保证工单与地图位置一致。
 */
const site = ref(null)

onLoad((opt) => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }
  orderId.value = (opt && opt.id) || ''
  if (!orderId.value) {
    err.value = '缺少工单参数'
    return
  }
  // 先取权限（决定底部按钮是否可用），再取工单，避免出现"按钮闪一下才变可用"
  loadAuth().then(loadDetail)
})

// 从「完工上报」页返回后，重新拉取以展示留痕（说明 + 照片）
onShow(() => {
  if (orderId.value && o.value) loadDetail()
})

async function loadDetail() {
  try {
    o.value = await fetchOrderDetail(orderId.value)
    err.value = ''
    loadSite()
    loadFinish()
  } catch (e) {
    err.value = e.message || '工单加载失败'
    uni.showToast({ title: err.value, icon: 'none' })
  }
}

/**
 * 加载完工留痕。
 *
 * ⚠️ 不能用 RepairOrderResponse 里的字段 —— 该 DTO **只有**
 *    orderId/deviceId/zoneName/leakLevel/orderStatus/assignUserName/createTime/finishTime 等，
 *    **没有 finishRemark、没有 finishPhotos**（实测 dto/response/RepairOrderResponse.java）。
 *    所以：
 *      · 照片 → 走照片接口 GET /api/order/{orderId}/photos，再逐张换本地路径；
 *      · 说明 → 后端无处可存，只能读本机缓存（上报人在 finish.vue 里写的）。
 */
async function loadFinish() {
  const d = o.value
  if (!d || d.orderStatus !== 2) {
    finishPhotos.value = []
    finishNote.value = ''
    return
  }
  // ⚠️ 主键字段是 orderId，不是 id
  const id = d.orderId || orderId.value
  finishNote.value = getLocalFinishNote(id)

  if (!has('api:order:photo-view')) {
    finishPhotos.value = []
    return
  }
  try {
    const list = (await fetchOrderPhotos(id)) || []
    const rows = []
    for (let i = 0; i < list.length; i++) {
      try {
        const localPath = await fetchOrderPhotoLocalPath(id, list[i].photoId)
        rows.push({ photoStage: list[i].photoStage, localPath })
      } catch (e) { /* 单张失败只跳过这一张 */ }
    }
    finishPhotos.value = rows
  } catch (e) {
    finishPhotos.value = []
  }
}

/** 反解现场坐标：deviceId ↔ 管段端点节点名（node_start / node_end） */
async function loadSite() {
  const d = o.value
  if (!d || !d.deviceId) return
  try {
    const ov = await fetchGisOverview()
    const anchor = {}
    const touch = {}
    const segs = (ov && ov.pipeSegments) || []
    for (let i = 0; i < segs.length; i++) {
      const s = segs[i]
      if (s.fromNode) {
        anchor[s.fromNode] = [s.fromLng, s.fromLat]
        ;(touch[s.fromNode] = touch[s.fromNode] || []).push(s)
      }
      if (s.toNode) {
        anchor[s.toNode] = [s.toLng, s.toLat]
        ;(touch[s.toNode] = touch[s.toNode] || []).push(s)
      }
    }
    const p = anchor[d.deviceId]
    if (!p || p[0] == null || p[1] == null) { site.value = null; return }
    const own = touch[d.deviceId] || []
    const peers = []
    for (let i = 0; i < own.length; i++) {
      const s = own[i]
      const other = s.fromNode === d.deviceId ? s.toNode : s.fromNode
      if (other && peers.indexOf(other) < 0) peers.push(other)
    }
    const pipeIds = own.map((s) => s.pipeId).filter(Boolean)
    site.value = {
      lng: p[0],
      lat: p[1],
      lngText: Number(p[0]).toFixed(6),
      latText: Number(p[1]).toFixed(6),
      pipeText: pipeIds.length
        ? '管段 ' + pipeIds.join(' / ') + (peers.length ? ' · 相邻节点 ' + peers.join(' / ') : '')
        : '',
    }
  } catch (e) {
    site.value = null
  }
}

/* ── 展示派生 ───────────────────────────── */

const stName = computed(() => {
  const d = o.value
  if (!d) return ''
  if (d.orderStatus === 2) return '已完成'
  if (d.orderStatus === 1) return '处理中'
  return d.assignUserId == null ? '待派单' : '待接单'
})
const stCls = computed(() => {
  const d = o.value
  if (!d) return ''
  if (d.orderStatus === 2) return 'ok'
  if (d.orderStatus === 1) return 'doing'
  return d.assignUserId == null ? 'off' : 'todo'
})

/**
 * 后端状态机单向：待处理(0) → 处理中(1) → 已完成(2)。
 * 此处再叠加**操作级权限码** `api:order:update-status`：
 * 没有该权限时按钮直接禁用并说明原因，而不是让用户点了才收到 403。
 */
const canAct = computed(() => {
  const d = o.value
  if (!d) return false
  if (!has('api:order:update-status')) return false
  if (d.orderStatus === 0) return d.assignUserId != null
  return d.orderStatus === 1
})
const lockHint = computed(() => {
  const d = o.value
  if (!d) return '不可操作'
  if (!has('api:order:update-status')) return '当前账号无操作权限'
  if (d.orderStatus === 0 && d.assignUserId == null) return '等待调度派单'
  return '不可操作'
})

const steps = computed(() => {
  const d = o.value
  const st = d ? d.orderStatus : 0
  const accepted = st >= 1
  const done = st === 2
  return [
    { title: '已生成', sub: 'AI 预警自动建单 · ' + fmtTime(d && d.createTime), state: 'done' },
    {
      title: accepted ? '已接单' : '待接单',
      sub: accepted
        ? '维修工人已确认接单'
        : d && d.assignUserId == null
          ? '等待调度派单'
          : '等待你确认接单',
      state: accepted ? 'done' : 'cur',
    },
    {
      title: done ? '已完工' : '待完工',
      sub: done ? '完工上报 · ' + fmtTime(d && d.finishTime) : '现场处理完成后上报',
      state: done ? 'done' : accepted ? 'cur' : 'wait',
    },
  ]
})

function lvlCls(l) {
  return l === 3 ? 'lv3' : l === 2 ? 'lv2' : 'lv1'
}

/** 按阶段拆分，模板里分「到场照 / 完工照」两组渲染 */
const beforePhotos = computed(() => finishPhotos.value.filter((p) => p.photoStage === 'BEFORE'))
const afterPhotos = computed(() => finishPhotos.value.filter((p) => p.photoStage === 'AFTER'))
const beforeUrls = computed(() => beforePhotos.value.map((p) => p.localPath))
const afterUrls = computed(() => afterPhotos.value.map((p) => p.localPath))

function previewPhoto(urls, i) {
  if (!urls || !urls.length) return
  uni.previewImage({ current: i, urls })
}
function fmtTime(t) {
  if (!t) return '—'
  const s = String(t).replace('T', ' ')
  return s.length >= 16 ? s.slice(5, 16) : s
}

/* ── 交互 ───────────────────────────────── */

function back() {
  uni.navigateBack()
}

/**
 * 跳到「管网定位」页：带设备号与坐标，地图会居中并高亮该点。
 * 用 navigateTo 而非 switchTab —— switchTab 会清空页面栈，返回键回不到本页。
 */
function goGis() {
  const d = o.value
  if (!d) return
  const q = ['id=' + encodeURIComponent(d.deviceId || '')]
  if (site.value) {
    q.push('lng=' + site.value.lng)
    q.push('lat=' + site.value.lat)
  }
  if (d.zoneName) q.push('zone=' + encodeURIComponent(d.zoneName))
  uni.navigateTo({
    url: '/pages/gis/focus?' + q.join('&'),
    fail: (e) => {
      console.error('[order] navigateTo /pages/gis/focus fail', e)
      uni.showToast({ title: '定位页未就绪：请在 HBuilderX 停止后重新运行', icon: 'none', duration: 2600 })
    },
  })
}

function onPrimary() {
  if (busy.value) return
  const d = o.value
  if (!d) return
  if (d.orderStatus === 0) return doAccept()
  if (d.orderStatus === 1) return goFinish()
}

async function doAccept() {
  busy.value = true
  try {
    await updateOrderStatus(orderId.value, 1)
    uni.showToast({ title: '已接单，开始处理', icon: 'success' })
    await loadDetail()
  } catch (e) {
    uni.showToast({ title: e.message || '接单失败', icon: 'none' })
  } finally {
    busy.value = false
  }
}

/**
 * 跳「完工上报」页填写留痕（处理说明 + 现场照片）。
 * 不再在本页直接 PUT status=2 —— 那样无法携带说明与照片，留痕功能等于没做。
 */
function goFinish() {
  const d = o.value
  if (!d) return
  // ⚠️ 主键字段是 orderId（DTO 里没有 id），原先取 d.id 恒为 undefined，
  //    只是靠 || orderId.value 兜底才没出问题
  uni.navigateTo({
    url: '/pages/order/finish?id=' + encodeURIComponent(d.orderId || orderId.value),
    fail: (e) => {
      console.error('[order] navigateTo /pages/order/finish fail', e)
      uni.showToast({ title: '上报页未就绪：请在 HBuilderX 停止后重新运行', icon: 'none', duration: 2600 })
    },
  })
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .7; }

.nav { display: flex; align-items: center; justify-content: space-between; padding: 12rpx 0 20rpx; }
.back { width: 72rpx; height: 72rpx; border-radius: 24rpx; background: $surface; display: flex; align-items: center; justify-content: center; font-size: 30rpx; color: $ink; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.06); }
.back.ghost { background: transparent; box-shadow: none; }
.nav-t { font-size: 32rpx; font-weight: 700; color: $ink; }

.hint { text-align: center; padding: 120rpx 0; }
.hint-t { font-size: 26rpx; color: $ink-3; }

/* 状态头 */
.hero { background: $surface; border-radius: $r-card; padding: 32rpx; box-shadow: 0 2rpx 20rpx rgba(42,36,29,.06); }
.hero-top { display: flex; align-items: center; justify-content: space-between; }
.lvl { font-size: 22rpx; padding: 6rpx 18rpx; border-radius: 14rpx; font-weight: 700; }
.lvl.lv3 { background: $error-soft; color: #D13B2B; }
.lvl.lv2 { background: #FBF1E2; color: #C77B1E; }
.lvl.lv1 { background: $surface-2; color: $ink-2; }
.st { font-size: 23rpx; font-weight: 700; padding: 6rpx 20rpx; border-radius: $r-pill; }
.st.todo { background: $error-soft; color: #D13B2B; }
.st.doing { background: #FBF1E2; color: #C77B1E; }
.st.ok { background: $success-soft; color: $success; }
.st.off { background: $surface-2; color: $ink-3; }
.hero-zone { font-size: 46rpx; font-weight: 800; color: $ink; margin: 22rpx 0 8rpx; display: block; }
.hero-dev { font-size: 24rpx; color: $ink-3; display: block; }

/* 定位卡 */
.mapcard { display: flex; align-items: center; gap: 18rpx; margin-top: 20rpx; background: $brand-primary-soft; border-radius: $r-card; padding: 28rpx; }
.pin { width: 68rpx; height: 68rpx; border-radius: 50%; background: $brand-primary; color: #fff; display: flex; align-items: center; justify-content: center; font-size: 30rpx; flex-shrink: 0; }
.mapcard-l { flex: 1; }
.mapcard-t { font-size: 26rpx; font-weight: 700; color: $brand-primary-deep; display: block; }
.mapcard-coord { font-size: 26rpx; font-weight: 800; color: $ink; margin-top: 10rpx; display: block; font-variant-numeric: tabular-nums; letter-spacing: .4rpx; }
.mapcard-coord.pending { font-weight: 400; font-size: 22rpx; color: $ink-3; letter-spacing: 0; }
.mapcard-s { font-size: 22rpx; color: $ink-2; margin-top: 6rpx; display: block; }
.mapcard-a { font-size: 26rpx; color: $brand-primary-deep; }

/* 卡片 */
.card { background: $surface; border-radius: $r-card; padding: 30rpx; margin-top: 20rpx; box-shadow: 0 2rpx 20rpx rgba(42,36,29,.05); }
.card-h { font-size: 24rpx; font-weight: 700; color: $ink-3; display: block; margin-bottom: 20rpx; }
.row { display: flex; justify-content: space-between; align-items: center; padding: 14rpx 0; }
.k { font-size: 25rpx; color: $ink-3; }
.v { font-size: 26rpx; color: $ink; font-weight: 600; max-width: 60%; text-align: right; }
.v.strong { font-weight: 800; }
.v.red { color: #D13B2B; }
.v.mono { font-variant-numeric: tabular-nums; }
.loc { font-size: 25rpx; color: $ink-2; line-height: 1.6; display: block; }

/* 完工留痕 */
.finish { border: 1rpx solid rgba(30,142,90,.3); }
.f-remark { display: flex; align-items: flex-start; gap: 14rpx; background: $success-soft; border-radius: $r-input; padding: 22rpx; }
.f-remark-ic { font-size: 26rpx; color: $success; margin-top: 2rpx; flex-shrink: 0; }
.f-remark-t { font-size: 26rpx; color: $ink; line-height: 1.6; font-weight: 500; }
.f-grid { display: flex; flex-wrap: wrap; gap: 16rpx; margin-top: 20rpx; }
.f-img { width: 200rpx; height: 200rpx; border-radius: $r-input; background: $surface-2; }
.f-sec { margin-top: 22rpx; }
.f-sec-t { font-size: 22rpx; font-weight: 700; color: $ink-3; display: block; }
.f-empty { font-size: 22rpx; color: $ink-3; display: block; }

/* 时间线 */
.tl { padding-left: 6rpx; }
/* z-index:1 让 .tl-item 形成层叠上下文，把子级 .tl-dot 的 z-index:2 约束在节点内部，
   否则该 2 会直接参与页面根层级、盖住 z-index:auto 的固定底栏 */
.tl-item { position: relative; z-index: 1; display: flex; align-items: flex-start; padding-bottom: 34rpx; }
.tl-item:last-child { padding-bottom: 0; }
.tl-dot { width: 28rpx; height: 28rpx; border-radius: 50%; background: $border; flex-shrink: 0; display: flex; align-items: center; justify-content: center; font-size: 16rpx; color: #fff; margin-top: 4rpx; z-index: 2; }
.tl-dot.done { background: $success; }
.tl-dot.cur { background: $brand-primary; box-shadow: 0 0 0 8rpx rgba(201,68,31,.14); }
.tl-line { position: absolute; left: 13rpx; top: 26rpx; width: 2rpx; height: 100%; background: $border; }
.tl-line.done { background: $success; }
.tl-body { margin-left: 22rpx; flex: 1; }
.tl-t { font-size: 26rpx; font-weight: 700; color: $ink-2; display: block; }
.tl-t.cur { color: $brand-primary-deep; }
.tl-s { font-size: 22rpx; color: $ink-3; margin-top: 6rpx; display: block; }

.pad { width: 100%; }

/* 底部操作 */
/* z-index 必须显式给：固定定位元素若为 auto，会被页面内带 z-index 的子元素压住；
   背景改实色，避免半透明时滚动内容透出残影 */
.cta { position: fixed; left: 0; right: 0; bottom: 0; z-index: 60; display: flex; gap: 18rpx; padding: 20rpx 32rpx 0; background: $bg; border-top: 1rpx solid $border; }
.ghost-btn { width: 220rpx; height: 96rpx; border-radius: $r-pill; background: $brand-primary-soft; color: $brand-primary-deep; display: flex; align-items: center; justify-content: center; font-size: 28rpx; font-weight: 700; }
.primary-btn { flex: 1; height: 96rpx; border-radius: $r-pill; background: $brand-primary; color: #fff; display: flex; align-items: center; justify-content: center; font-size: 30rpx; font-weight: 700; }
.primary-btn.busy { opacity: .6; }
.done-btn { flex: 1; height: 96rpx; border-radius: $r-pill; background: $surface-2; color: $ink-3; display: flex; align-items: center; justify-content: center; font-size: 28rpx; font-weight: 700; }
</style>
