<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <view class="nav">
      <view class="nav-btn" hover-class="press" :hover-stay-time="60" @click="back"><text class="fas fa-chevron-left"></text></view>
      <text class="nav-title">角色权限</text>
      <view class="nav-btn"></view>
    </view>

    <view class="tip">
      <text class="tip-i fas fa-info-circle"></text>
      <text class="tip-t">系统内置两种角色，权限继承自父级（超级管理员继承普通用户）。点「配置权限」调整该角色可访问的菜单与接口。</text>
    </view>

    <view v-if="loading" class="empty">加载中…</view>
    <view v-else-if="!roles.length" class="empty">暂无角色数据</view>

    <view v-else class="list">
      <view v-for="r in roles" :key="r.roleId" class="r-card">
        <view class="r-top">
          <view class="r-ava" :class="r.roleId === 0 ? 'ava-admin' : ''"><text class="fas" :class="r.roleId === 0 ? 'fa-crown' : 'fa-user'"></text></view>
          <view class="r-main">
            <view class="r-line1">
              <text class="r-name">{{ r.roleName }}</text>
              <text class="r-code">{{ r.roleCode }}</text>
            </view>
            <text class="r-remark">{{ r.roleRemark || '—' }}</text>
          </view>
        </view>
        <view class="r-actions">
          <view class="r-count" @click="openPerm(r)"><text class="r-count-n">{{ permCount[r.roleId] ?? '—' }}</text><text class="r-count-t">项权限</text></view>
          <view class="btn-sm" hover-class="btn-press" :hover-stay-time="60" @click="openPerm(r)">
            <text class="fas fa-sliders-h"></text><text>配置权限</text>
          </view>
        </view>
      </view>
    </view>

    <!-- ═════════ 权限配置面板 ═════════ -->
    <view v-if="panel.show" class="mask" @click="panel.show = false"></view>
    <view v-if="panel.show" class="panel">
      <view class="p-head">
        <view>
          <text class="p-title">{{ panel.roleName }}</text>
          <text class="p-sub">已选 {{ checkedCount }} 项</text>
        </view>
        <text class="sheet-x fas fa-times" @click="panel.show = false"></text>
      </view>

      <view v-if="panel.loading" class="empty">加载权限树…</view>
      <scroll-view v-else scroll-y class="p-body">
        <view v-for="node in tree" :key="node.id" class="group">
          <view class="g-row" :class="{ on: has(node.id) }">
            <view class="cbx" :class="{ on: has(node.id) }" @click="toggleNode(node, !has(node.id))"><text v-if="has(node.id)" class="ck fas fa-check"></text></view>
            <view class="g-main" @click="toggleExpand(node)">
              <text class="g-name">{{ node.name }}</text>
              <text class="g-code">{{ node.code }}</text>
            </view>
            <text v-if="node.children && node.children.length" class="g-arrow fas" :class="expanded.has(node.id) ? 'fa-chevron-down' : 'fa-chevron-right'" @click="toggleExpand(node)"></text>
          </view>
          <view v-if="node.children && node.children.length && expanded.has(node.id)" class="children">
            <view v-for="c in node.children" :key="c.id" class="c-row">
              <view class="cbx sm" :class="{ on: has(c.id) }" @click="toggleNode(c, !has(c.id))"><text v-if="has(c.id)" class="ck fas fa-check"></text></view>
              <text class="c-name">{{ c.name }}</text>
              <text class="c-code">{{ c.code }}</text>
            </view>
          </view>
        </view>
      </scroll-view>

      <view class="p-foot">
        <view class="btn-ghost" hover-class="btn-press" :hover-stay-time="60" @click="selectAll"><text>全选</text></view>
        <view class="btn-primary" :class="{ loading: panel.saving }" hover-class="btn-press" :hover-stay-time="60" @click="save">
          <view v-if="panel.saving" class="spin"></view>
          <text>{{ panel.saving ? '保存中...' : '保存' }}</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { fetchRoles, fetchRolePermissions, saveRolePermissions, fetchPermissions } from '@/common/api.js'

const sbHeight = ref(0)
const loading = ref(false)
const roles = ref([])
const permCount = reactive({})
const tree = ref([])

const checked = ref(new Set())
const expanded = ref(new Set())
const checkedCount = computed(() => checked.value.size)

const panel = reactive({ show: false, saving: false, loading: false, roleId: null, roleName: '' })

onMounted(() => {
  try { sbHeight.value = uni.getSystemInfoSync().statusBarHeight || 0 } catch (e) { /* ignore */ }
  load()
})

function back() { uni.navigateBack() }

async function load() {
  loading.value = true
  try {
    const rs = await fetchRoles()
    roles.value = Array.isArray(rs) ? rs : []
  } catch (e) {
    uni.showToast({ title: e.message || '加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
  // 预取每个角色的权限数量（失败静默）
  for (const r of roles.value) {
    try {
      const ids = await fetchRolePermissions(r.roleId)
      permCount[r.roleId] = Array.isArray(ids) ? ids.length : 0
    } catch (e) { permCount[r.roleId] = null }
  }
}

const has = (id) => checked.value.has(id)

function flatNodes(list, out = []) {
  for (const n of list) { out.push(n); if (n.children && n.children.length) flatNodes(n.children, out) }
  return out
}
function collectIds(node, out = []) {
  out.push(node.id)
  if (node.children) for (const c of node.children) collectIds(c, out)
  return out
}

function toggleNode(node, val) {
  const ids = collectIds(node)
  const next = new Set(checked.value)
  ids.forEach(i => val ? next.add(i) : next.delete(i))
  checked.value = next
}
function toggleExpand(node) {
  if (!node.children || !node.children.length) return
  const next = new Set(expanded.value)
  next.has(node.id) ? next.delete(node.id) : next.add(node.id)
  expanded.value = next
}
function selectAll() {
  const all = flatNodes(tree.value).map(n => n.id)
  checked.value = new Set(all)
}

async function openPerm(r) {
  Object.assign(panel, { show: true, roleId: r.roleId, roleName: r.roleName, loading: true })
  try {
    if (!tree.value.length) {
      const t = await fetchPermissions()
      tree.value = Array.isArray(t) ? t : []
    }
    const ids = await fetchRolePermissions(r.roleId)
    checked.value = new Set(Array.isArray(ids) ? ids : [])
    // 默认展开顶层分组
    expanded.value = new Set(tree.value.map(n => n.id))
  } catch (e) {
    uni.showToast({ title: e.message || '权限加载失败', icon: 'none' })
  } finally {
    panel.loading = false
  }
}

async function save() {
  if (panel.saving) return
  const ids = [...checked.value]
  if (!ids.length) { uni.showToast({ title: '至少保留一项权限', icon: 'none' }); return }
  panel.saving = true
  try {
    await saveRolePermissions(panel.roleId, ids)
    permCount[panel.roleId] = ids.length
    uni.showToast({ title: '权限已保存', icon: 'success' })
    panel.show = false
  } catch (e) {
    uni.showToast({ title: e.message || '保存失败', icon: 'none' })
  } finally {
    panel.saving = false
  }
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .6; }
.nav { display: flex; align-items: center; justify-content: space-between; padding: 16rpx 0 8rpx; }
.nav-btn { width: 64rpx; height: 64rpx; display: flex; align-items: center; justify-content: center; border-radius: 20rpx; color: $ink; font-size: 32rpx; }
.nav-title { font-size: 34rpx; font-weight: 800; color: $ink; }

.tip { display: flex; gap: 14rpx; background: $brand-primary-soft; border-radius: 20rpx; padding: 22rpx 24rpx; margin: 8rpx 0 26rpx; }
.tip-i { color: $brand-primary-deep; font-size: 28rpx; margin-top: 2rpx; }
.tip-t { flex: 1; font-size: 23rpx; color: $brand-primary-deep; line-height: 1.6; }

.empty { text-align: center; color: $ink-3; font-size: 26rpx; padding: 100rpx 0; }

.list { display: flex; flex-direction: column; gap: 20rpx; }
.r-card { background: $surface; border-radius: 28rpx; padding: 30rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); }
.r-top { display: flex; align-items: center; gap: 22rpx; }
.r-ava { width: 84rpx; height: 84rpx; border-radius: 24rpx; background: $brand-primary-soft; color: $brand-primary; display: flex; align-items: center; justify-content: center; font-size: 34rpx; flex: none; }
.ava-admin { background: #2B2620; color: #F0C36A; }
.r-main { flex: 1; min-width: 0; }
.r-line1 { display: flex; align-items: center; gap: 14rpx; }
.r-name { font-size: 32rpx; font-weight: 800; color: $ink; }
.r-code { font-size: 20rpx; color: $ink-3; background: $surface-2; padding: 4rpx 14rpx; border-radius: 12rpx; }
.r-remark { display: block; margin-top: 8rpx; font-size: 23rpx; color: $ink-3; line-height: 1.5; }
.r-actions { display: flex; align-items: center; justify-content: space-between; margin-top: 24rpx; padding-top: 24rpx; border-top: 1rpx solid $border; }
.r-count { display: flex; align-items: baseline; gap: 8rpx; }
.r-count-n { font-size: 34rpx; font-weight: 800; color: $brand-primary; }
.r-count-t { font-size: 22rpx; color: $ink-3; }
.btn-sm { display: flex; align-items: center; gap: 10rpx; background: $brand-primary; color: #fff; font-size: 25rpx; font-weight: 700; padding: 16rpx 28rpx; border-radius: $r-pill; }
.btn-press { opacity: .9; transform: translateY(2rpx); }

/* 权限面板 */
.mask { position: fixed; inset: 0; background: rgba(42,36,29,.45); z-index: 50; }
.panel { position: fixed; left: 0; right: 0; top: 8vh; bottom: 0; z-index: 51; background: $surface; border-radius: 40rpx 40rpx 0 0; display: flex; flex-direction: column; box-shadow: 0 -8rpx 40rpx rgba(42,36,29,.18); }
.p-head { display: flex; align-items: center; justify-content: space-between; padding: 32rpx 36rpx 18rpx; border-bottom: 1rpx solid $border; }
.p-title { display: block; font-size: 34rpx; font-weight: 800; color: $ink; }
.p-sub { display: block; margin-top: 6rpx; font-size: 23rpx; color: $ink-3; }
.sheet-x { color: $ink-3; font-size: 34rpx; padding: 8rpx; }
.p-body { flex: 1; padding: 12rpx 36rpx; }

.group { border-bottom: 1rpx solid $border; }
.g-row { display: flex; align-items: center; gap: 18rpx; padding: 22rpx 0; }
.g-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4rpx; }
.g-name { font-size: 27rpx; font-weight: 700; color: $ink; }
.g-code { font-size: 20rpx; color: $ink-3; }
.g-arrow { color: $ink-3; font-size: 24rpx; padding: 8rpx; }

.children { padding-left: 46rpx; padding-bottom: 12rpx; }
.c-row { display: flex; align-items: center; gap: 16rpx; padding: 14rpx 0; }
.c-name { font-size: 25rpx; color: $ink-2; flex: none; }
.c-code { font-size: 20rpx; color: $ink-3; }

.cbx { width: 42rpx; height: 42rpx; border-radius: 14rpx; border: 3rpx solid $border; background: $surface; display: flex; align-items: center; justify-content: center; flex: none; transition: all .16s; }
.cbx.sm { width: 36rpx; height: 36rpx; border-radius: 12rpx; }
.cbx.on { background: $brand-primary; border-color: $brand-primary; }
.ck { color: #fff; font-size: 22rpx; }

.p-foot { display: flex; gap: 20rpx; padding: 22rpx 36rpx 56rpx; border-top: 1rpx solid $border; }
.btn-ghost { width: 200rpx; height: 92rpx; display: flex; align-items: center; justify-content: center; background: $surface-2; color: $ink; border-radius: $r-input; font-size: 28rpx; font-weight: 700; }
.btn-primary { flex: 1; height: 92rpx; display: flex; align-items: center; justify-content: center; gap: 14rpx; background: $brand-primary; color: #fff; border-radius: $r-input; font-size: 29rpx; font-weight: 700; box-shadow: 0 16rpx 36rpx -16rpx rgba(201,68,31,.55); }
.spin { width: 30rpx; height: 30rpx; border: 4rpx solid rgba(255,255,255,.4); border-top-color: #fff; border-radius: 50%; animation: spin .7s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
</style>
