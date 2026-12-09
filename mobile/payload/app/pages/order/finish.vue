<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <!-- 导航 -->
    <view class="nav">
      <view class="back" hover-class="press" :hover-stay-time="60" @click="back">
        <text class="fas fa-chevron-left"></text>
      </view>
      <text class="nav-t">完工上报</text>
      <view class="back ghost"></view>
    </view>

    <view v-if="!o" class="hint"><text class="hint-t">{{ err || '加载中…' }}</text></view>

    <view v-else class="body">
      <!-- 回显工单，防止点错单 -->
      <view class="echo">
        <view class="echo-top">
          <text class="lvl" :class="lvlCls(o.leakLevel)">{{ o.leakLevelName || '—' }}漏损</text>
          <text class="echo-zone">{{ o.zoneName || '未知分区' }}</text>
        </view>
        <text class="echo-dev">{{ o.deviceId }} · {{ o.deviceTypeName || '设备' }}</text>
        <text class="echo-tip">请核对工单信息，上报后将不可修改</text>
      </view>

      <!-- 处理说明 -->
      <view class="card">
        <view class="card-h">
          <text>处理说明</text>
          <text class="counter" :class="{ warn: remarkLen > 0 && remarkLen < 5, over: remarkLen > 500 }">
            {{ remarkLen }}/500
          </text>
        </view>
        <textarea
          class="ta"
          :class="{ err: remarkLen > 0 && remarkLen < 5 }"
          v-model="remark"
          placeholder="描述现场处理过程，例如：开挖确认漏点、更换管段、试压合格等（不少于 5 字）"
          :maxlength="500"
          auto-height
        />
        <view class="chips">
          <view
            v-for="(p, i) in phrases"
            :key="i"
            class="chip"
            hover-class="press"
            :hover-stay-time="50"
            @click="usePhrase(p)"
          >{{ p }}</view>
        </view>
        <text v-if="remarkLen > 0 && remarkLen < 5" class="hint-err">处理说明至少需要 5 个字</text>
      </view>

      <!-- 到场照（BEFORE）—— 后端 RepairOrderManageService 完工硬性要求 -->
      <view class="card">
        <view class="card-h">
          <text>① 到场照</text>
          <text class="counter" :class="{ warn: !hasBefore }">{{ beforeTotal }}/3</text>
        </view>
        <view class="grid">
          <!-- 已上传到后端的（只读，不可在本页删除） -->
          <view v-for="(p, i) in beforeExisting" :key="'eb' + i" class="thumb">
            <image class="thumb-img" :src="p" mode="aspectFill" @click="previewArr(beforeShown, i)" />
            <view class="thumb-tag"><text>已上传</text></view>
          </view>
          <!-- 本机新选待上传的 -->
          <view v-for="(p, i) in picks.before" :key="'nb' + i" class="thumb">
            <image
              class="thumb-img"
              :src="p"
              mode="aspectFill"
              @click="previewArr(beforeShown, beforeExisting.length + i)"
            />
            <view class="thumb-del" hover-class="press" :hover-stay-time="50" @click="removePick('before', i)">
              <text class="fas fa-times"></text>
            </view>
          </view>
          <view
            v-if="beforeTotal < 3"
            class="add"
            hover-class="press"
            :hover-stay-time="60"
            @click="choosePhoto('before')"
          >
            <text class="fas fa-camera add-ic"></text>
            <text class="add-t">拍照 / 相册</text>
          </view>
        </view>
        <text v-if="!hasBefore" class="hint-err">后端要求完工前必须有一张到场照，请先拍摄</text>
        <text v-else class="card-s">到场时拍摄的现场照片，最多 3 张</text>
      </view>

      <!-- 完工照（AFTER）—— 后端完工硬性要求 -->
      <view class="card">
        <view class="card-h">
          <text>② 完工照</text>
          <text class="counter" :class="{ warn: !hasAfter }">{{ afterTotal }}/3</text>
        </view>
        <view class="grid">
          <view v-for="(p, i) in afterExisting" :key="'ea' + i" class="thumb">
            <image class="thumb-img" :src="p" mode="aspectFill" @click="previewArr(afterShown, i)" />
            <view class="thumb-tag"><text>已上传</text></view>
          </view>
          <view v-for="(p, i) in picks.after" :key="'na' + i" class="thumb">
            <image
              class="thumb-img"
              :src="p"
              mode="aspectFill"
              @click="previewArr(afterShown, afterExisting.length + i)"
            />
            <view class="thumb-del" hover-class="press" :hover-stay-time="50" @click="removePick('after', i)">
              <text class="fas fa-times"></text>
            </view>
          </view>
          <view
            v-if="afterTotal < 3"
            class="add"
            hover-class="press"
            :hover-stay-time="60"
            @click="choosePhoto('after')"
          >
            <text class="fas fa-camera add-ic"></text>
            <text class="add-t">拍照 / 相册</text>
          </view>
        </view>
        <text v-if="!hasAfter" class="hint-err">后端要求完工前必须有一张完工照，请先拍摄</text>
        <text v-else class="card-s">处理完成后拍摄的现场照片，最多 3 张</text>
      </view>

      <text class="card-s tip-line">
        照片会自动压缩到 1MB 以内再上传（后端 Spring 默认上限 1MB）。
        说明文字与照片都会在本机留痕；照片同时入库，换设备也能看到。
      </text>

      <view class="pad" :style="{ height: (safeBottom + 150) + 'px' }"></view>

      <!-- 底部操作 -->
      <view class="cta" :style="{ paddingBottom: (safeBottom + 20) + 'px' }">
        <view class="primary-btn" :class="{ busy: busy }" hover-class="press" :hover-stay-time="60" @click="onSubmit">
          <text>{{ busy ? '上报中…' : '确认完工并上报' }}</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
import { ref, reactive, computed } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import {
  fetchOrderDetail,
  updateOrderStatus,
  uploadOrderPhoto,
  fetchOrderPhotos,
  fetchOrderPhotoLocalPath,
  setLocalFinishNote,
  PHOTO_STAGE,
} from '@/common/api.js'
import { loadMe as loadAuth, has } from '@/common/auth.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
const orderId = ref('')
const o = ref(null)
const err = ref('')

const remark = ref('')
/** 本机新选、待上传的临时路径（uni.chooseImage 返回），按阶段分组 */
const picks = reactive({ before: [], after: [] })
/** 后端已存在的照片：[{ photoStage, localPath }]，localPath 靠带 Bearer 的 content 接口换回 */
const existing = ref([])
const busy = ref(false)

const remarkLen = computed(() => (remark.value || '').trim().length)
const phrases = [
  '已开挖确认漏点，更换破损管段并回填',
  '现场焊接补漏，试压合格恢复供水',
  '阀门紧固后无渗漏，运行正常',
  '更换密封圈，经巡检无异常',
]

/**
 * 后端 hasValidStage 的判定口径：photo_stage 匹配，且
 * quality_status ≠ REJECT、review_status ≠ REJECT。
 * 这里用同一口径过滤，避免把后端已判废的照片算成"有效"，到提交时才发现不够。
 */
function isValid(p) {
  return p && p.qualityStatus !== 'REJECT' && p.reviewStatus !== 'REJECT'
}
const existingBefore = computed(() => existing.value.filter((p) => p.photoStage === 'BEFORE' && isValid(p)))
const existingAfter = computed(() => existing.value.filter((p) => p.photoStage === 'AFTER' && isValid(p)))

/** 展示顺序：已上传的在前（只读），本机新选的在后（可删） */
const beforeExisting = computed(() => existingBefore.value.map((p) => p.localPath))
const afterExisting = computed(() => existingAfter.value.map((p) => p.localPath))
const beforeShown = computed(() => beforeExisting.value.concat(picks.before))
const afterShown = computed(() => afterExisting.value.concat(picks.after))

/** 受 3 张上限约束的是"本机新选 + 已上传"的总量 */
const beforeTotal = computed(() => beforeExisting.value.length + picks.before.length)
const afterTotal = computed(() => afterExisting.value.length + picks.after.length)
/** 满足后端完工前置条件（至少各一张有效照片） */
const hasBefore = computed(() => beforeTotal.value > 0)
const hasAfter = computed(() => afterTotal.value > 0)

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
  // 先取权限，再取工单；无操作权限直接拦在入口
  loadAuth().then(loadDetail).catch(() => loadDetail())
})

async function loadDetail() {
  try {
    const d = await fetchOrderDetail(orderId.value)
    // 仅「处理中」可完工；已完成/未接单跳转进来无意义
    if (d.orderStatus !== 1) {
      err.value = d.orderStatus === 2 ? '该工单已完工' : '该工单尚未接单，无法上报'
      o.value = d
      return
    }
    if (!has('api:order:update-status')) {
      err.value = '当前账号无操作权限'
      o.value = d
      return
    }
    o.value = d
    err.value = ''
    await loadExisting()
  } catch (e) {
    err.value = e.message || '工单加载失败'
  }
}

/**
 * 拉取后端已上传的照片，并换成本地临时路径用于 <image>。
 *
 * 为什么要换：content 接口需要 Bearer 鉴权，而 <image src> 带不了请求头，
 * 直接用 URL 渲染只会得到 401 灰图。
 */
async function loadExisting() {
  try {
    const list = (await fetchOrderPhotos(orderId.value)) || []
    const valid = list.filter(isValid)
    const rows = []
    for (let i = 0; i < valid.length; i++) {
      try {
        const localPath = await fetchOrderPhotoLocalPath(orderId.value, valid[i].photoId)
        rows.push({
          photoStage: valid[i].photoStage,
          qualityStatus: valid[i].qualityStatus,
          reviewStatus: valid[i].reviewStatus,
          localPath,
        })
      } catch (e) { /* 单张读取失败只跳过这一张，不影响整页 */ }
    }
    existing.value = rows
  } catch (e) {
    existing.value = []
  }
}

function usePhrase(p) {
  remark.value = remark.value ? remark.value + '；' + p : p
}

/** @param {'before'|'after'} stage 拍哪一组 */
function choosePhoto(stage) {
  const picked = picks[stage]
  const existingCount = stage === 'before' ? beforeExisting.value.length : afterExisting.value.length
  const left = 3 - existingCount - picked.length
  if (left <= 0) return
  uni.chooseImage({
    count: left,
    sizeType: ['compressed'],
    sourceType: ['camera', 'album'],
    success: (r) => {
      picks[stage] = picked.concat((r.tempFilePaths || []).slice(0, left))
    },
    fail: (e) => {
      if (e && e.errMsg && e.errMsg.indexOf('cancel') >= 0) return
      uni.showToast({ title: '选择照片失败', icon: 'none' })
    },
  })
}

function removePick(stage, i) {
  picks[stage].splice(i, 1)
}

/** @param {string[]} urls @param {number} i */
function previewArr(urls, i) {
  if (!urls || !urls.length) return
  uni.previewImage({ current: i, urls })
}

function lvlCls(l) {
  return l === 3 ? 'lv3' : l === 2 ? 'lv2' : 'lv1'
}

function back() {
  uni.navigateBack()
}

/* ── 提交 ──────────────────────────────── */

function onSubmit() {
  if (busy.value) return
  if (!hasBefore.value) {
    uni.showToast({ title: '请先拍摄到场照', icon: 'none' })
    return
  }
  if (!hasAfter.value) {
    uni.showToast({ title: '请先拍摄完工照', icon: 'none' })
    return
  }
  if (remarkLen.value < 5) {
    uni.showToast({ title: '处理说明至少 5 个字', icon: 'none' })
    return
  }
  uni.showModal({
    title: '确认完工',
    content: '工单状态不可回退，上报后将记录处理说明与现场照片。请确认现场已处理完毕。',
    confirmText: '确认完工',
    confirmColor: '#C9441F',
    success: (r) => { if (r.confirm) doSubmit() },
  })
}

async function doSubmit() {
  if (busy.value) return
  busy.value = true
  try {
    // ① 先按阶段传图。顺序不能颠倒：后端 updateStatus 在目标状态为"已完成"时
    //    会校验 BEFORE/AFTER 两类照片都已存在（hasValidStage），缺一类就抛 PHOTO_REQUIRED。
    for (let i = 0; i < picks.before.length; i++) {
      await uploadOrderPhoto(orderId.value, PHOTO_STAGE.BEFORE, picks.before[i])
    }
    for (let i = 0; i < picks.after.length; i++) {
      await uploadOrderPhoto(orderId.value, PHOTO_STAGE.AFTER, picks.after[i])
    }
    // ② 照片齐了再改状态。后端 DTO 只认 orderStatus，多传字段会被静默丢弃。
    await updateOrderStatus(orderId.value, 2)
    // ③ 处理说明后端无处可存，退一步在本机留痕，详情页从同一份缓存读回
    setLocalFinishNote(orderId.value, remark.value.trim())
    uni.showToast({ title: '已完工并上报', icon: 'success' })
    // 返回详情页：详情页 onShow 会重新拉取，展示留痕
    setTimeout(() => uni.navigateBack(), 700)
  } catch (e) {
    const msg = e.message || '上报失败'
    // PHOTO_REQUIRED 之类的后端拒绝，配上可执行动作再提示
    uni.showModal({
      title: '上报失败',
      content: msg + (/照片|PHOTO/i.test(msg) ? '\n\n请确认到场照与完工照各有至少一张、且未被系统判为废片。' : ''),
      showCancel: false,
      confirmText: '知道了',
    })
  } finally {
    busy.value = false
  }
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

/* 回显卡 */
.echo { background: $surface; border-radius: $r-card; padding: 30rpx; margin-top: 8rpx; box-shadow: 0 2rpx 20rpx rgba(42,36,29,.06); }
.echo-top { display: flex; align-items: center; justify-content: space-between; }
.lvl { font-size: 22rpx; padding: 6rpx 18rpx; border-radius: 14rpx; font-weight: 700; }
.lvl.lv3 { background: $error-soft; color: #D13B2B; }
.lvl.lv2 { background: #FBF1E2; color: #C77B1E; }
.lvl.lv1 { background: $surface-2; color: $ink-2; }
.echo-zone { font-size: 28rpx; font-weight: 700; color: $ink; }
.echo-dev { font-size: 24rpx; color: $ink-3; display: block; margin-top: 12rpx; }
.echo-tip { font-size: 22rpx; color: $brand-primary-deep; display: block; margin-top: 10rpx; }

/* 卡片 */
.card { background: $surface; border-radius: $r-card; padding: 30rpx; margin-top: 20rpx; box-shadow: 0 2rpx 20rpx rgba(42,36,29,.05); }
.card-h { font-size: 24rpx; font-weight: 700; color: $ink-3; display: flex; justify-content: space-between; align-items: center; margin-bottom: 18rpx; }
.counter { font-size: 22rpx; color: $ink-3; font-variant-numeric: tabular-nums; }
.counter.warn { color: #C77B1E; }
.counter.over { color: $error; }

.ta { width: 100%; min-height: 160rpx; background: $surface-2; border-radius: $r-input; padding: 22rpx; font-size: 26rpx; color: $ink; line-height: 1.6; box-sizing: border-box; }
.ta.err { background: $error-soft; }

.chips { display: flex; flex-wrap: wrap; gap: 14rpx; margin-top: 18rpx; }
.chip { font-size: 22rpx; color: $brand-primary-deep; background: $brand-primary-soft; border-radius: $r-pill; padding: 12rpx 22rpx; }
.hint-err { font-size: 22rpx; color: $error; display: block; margin-top: 12rpx; }

/* 照片网格 */
.grid { display: flex; flex-wrap: wrap; gap: 18rpx; }
.thumb { position: relative; width: 200rpx; height: 200rpx; border-radius: $r-input; overflow: hidden; background: $surface-2; }
.thumb-img { width: 100%; height: 100%; }
.thumb-del { position: absolute; top: 6rpx; right: 6rpx; width: 44rpx; height: 44rpx; border-radius: 50%; background: rgba(42,36,29,.62); color: #fff; display: flex; align-items: center; justify-content: center; font-size: 22rpx; }
.thumb-tag { position: absolute; left: 0; right: 0; bottom: 0; background: rgba(42,36,29,.55); color: #fff; font-size: 20rpx; text-align: center; padding: 4rpx 0; }
.tip-line { margin: 20rpx 8rpx 0; line-height: 1.6; }
.add { width: 200rpx; height: 200rpx; border-radius: $r-input; border: 2rpx dashed $border; background: $surface-2; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12rpx; }
.add-ic { font-size: 40rpx; color: $ink-3; }
.add-t { font-size: 22rpx; color: $ink-3; }
.card-s { font-size: 22rpx; color: $ink-3; display: block; margin-top: 16rpx; }

.pad { width: 100%; }

/* 底部操作：实色背景 + 显式 z-index，避免被时间线圆点压住（见 detail.vue 同款约束） */
.cta { position: fixed; left: 0; right: 0; bottom: 0; z-index: 60; padding: 20rpx 32rpx 0; background: $bg; border-top: 1rpx solid $border; }
.primary-btn { height: 96rpx; border-radius: $r-pill; background: $brand-primary; color: #fff; display: flex; align-items: center; justify-content: center; font-size: 30rpx; font-weight: 700; }
.primary-btn.busy { opacity: .6; }
</style>
