<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <!-- 导航 -->
    <view class="nav">
      <view class="nav-btn" hover-class="press" :hover-stay-time="60" @click="back"><text class="fas fa-chevron-left"></text></view>
      <text class="nav-title">用户管理</text>
      <view class="nav-btn" hover-class="press" :hover-stay-time="60" @click="openCreate"><text class="fas fa-plus"></text></view>
    </view>

    <view class="stat-bar">
      <text class="stat-n">{{ users.length }}</text>
      <text class="stat-t">个账号</text>
      <text class="stat-dot">·</text>
      <text class="stat-t">{{ enabledCount }} 个启用</text>
    </view>

    <view v-if="loading" class="empty">加载中…</view>
    <view v-else-if="!users.length" class="empty">暂无用户数据</view>

    <view v-else class="list">
      <view v-for="u in users" :key="u.userId" class="u-card" hover-class="card-press" :hover-stay-time="50" @click="onUserTap(u)">
        <view class="u-ava" :class="u.roleId === 0 ? 'ava-admin' : ''">{{ (u.username || 'U').slice(0, 1).toUpperCase() }}</view>
        <view class="u-main">
          <view class="u-line1">
            <text class="u-name">{{ u.username }}</text>
            <text class="u-role" :class="u.roleId === 0 ? 'role-admin' : ''">{{ u.roleName || roleName(u.roleId) }}</text>
          </view>
          <view class="u-line2">
            <text class="u-sub">{{ u.phone || '未绑定手机号' }}</text>
            <text v-if="u.userStatus === false" class="tag-off">已禁用</text>
            <text v-if="u.pendingRole !== null && u.pendingRole !== undefined" class="tag-pending">角色待生效</text>
          </view>
        </view>
        <text class="fas fa-ellipsis-h u-more"></text>
      </view>
    </view>

    <!-- ═════════ 新增 / 编辑 弹层 ═════════ -->
    <view v-if="form.show" class="mask" @click="form.show = false"></view>
    <view v-if="form.show" class="sheet">
      <view class="sheet-h">
        <text class="sheet-t">{{ form.mode === 'create' ? '新增用户' : '编辑资料' }}</text>
        <text class="sheet-x fas fa-times" @click="form.show = false"></text>
      </view>

      <view class="field">
        <text class="label">用户名</text>
        <view class="control" :class="{ err: formErr.username, dis: form.mode === 'edit' }">
          <input class="ipt" v-model="form.username" :disabled="form.mode === 'edit'" placeholder="登录账号，如 zhangsan" placeholder-class="ipt-ph" @input="formErr.username = ''" />
        </view>
        <view v-if="formErr.username" class="hint"><text class="warn">!</text><text>{{ formErr.username }}</text></view>
      </view>

      <view v-if="form.mode === 'create'" class="field">
        <text class="label">初始密码</text>
        <view class="control" :class="{ err: formErr.password }">
          <input class="ipt" v-model="form.password" placeholder="至少 6 位" placeholder-class="ipt-ph" @input="formErr.password = ''" />
        </view>
        <view v-if="formErr.password" class="hint"><text class="warn">!</text><text>{{ formErr.password }}</text></view>
      </view>

      <view class="field">
        <text class="label">角色</text>
        <view class="chips">
          <view v-for="r in roleOptions" :key="r.roleId" class="chip" :class="{ on: form.roleId === r.roleId }" @click="form.roleId = r.roleId">{{ r.roleName }}</view>
        </view>
      </view>

      <view class="field">
        <text class="label">手机号<span class="label-opt">（选填）</span></text>
        <view class="control" :class="{ err: formErr.phone }">
          <input class="ipt" v-model="form.phone" type="number" maxlength="11" placeholder="11 位手机号" placeholder-class="ipt-ph" @input="formErr.phone = ''" />
        </view>
        <view v-if="formErr.phone" class="hint"><text class="warn">!</text><text>{{ formErr.phone }}</text></view>
      </view>

      <view v-if="form.mode === 'edit'" class="field row">
        <text class="label" style="margin:0">账号状态</text>
        <switch :checked="form.userStatus" color="#C9441F" @change="form.userStatus = $event.detail.value" />
      </view>

      <view class="btn-primary" :class="{ loading: submitting }" hover-class="btn-press" :hover-stay-time="60" @click="submitForm">
        <view v-if="submitting" class="spin"></view>
        <text>{{ submitting ? '提交中...' : (form.mode === 'create' ? '创建账号' : '保存修改') }}</text>
      </view>
    </view>

    <!-- ═════════ 分配角色 弹层 ═════════ -->
    <view v-if="roleSheet.show" class="mask" @click="roleSheet.show = false"></view>
    <view v-if="roleSheet.show" class="sheet">
      <view class="sheet-h">
        <text class="sheet-t">分配角色</text>
        <text class="sheet-x fas fa-times" @click="roleSheet.show = false"></text>
      </view>
      <view class="target"><text class="target-t">目标账号</text><text class="target-n">{{ roleSheet.username }}</text></view>

      <view class="field">
        <text class="label">角色</text>
        <view class="chips">
          <view v-for="r in roleOptions" :key="r.roleId" class="chip" :class="{ on: roleSheet.roleId === r.roleId }" @click="roleSheet.roleId = r.roleId">{{ r.roleName }}</view>
        </view>
      </view>

      <view class="field">
        <text class="label">生效方式</text>
        <view class="chips">
          <view class="chip" :class="{ on: roleSheet.effectMode === 1 }" @click="roleSheet.effectMode = 1">即时生效</view>
          <view class="chip" :class="{ on: roleSheet.effectMode === 2 }" @click="roleSheet.effectMode = 2">下次登录生效</view>
        </view>
      </view>

      <view class="btn-primary" :class="{ loading: submitting }" hover-class="btn-press" :hover-stay-time="60" @click="submitRole">
        <view v-if="submitting" class="spin"></view>
        <text>{{ submitting ? '提交中...' : '确认分配' }}</text>
      </view>
    </view>

    <!-- ═════════ 重置密码 弹层 ═════════ -->
    <view v-if="pwdSheet.show" class="mask" @click="pwdSheet.show = false"></view>
    <view v-if="pwdSheet.show" class="sheet">
      <view class="sheet-h">
        <text class="sheet-t">重置密码</text>
        <text class="sheet-x fas fa-times" @click="pwdSheet.show = false"></text>
      </view>
      <view class="target"><text class="target-t">目标账号</text><text class="target-n">{{ pwdSheet.username }}</text></view>

      <view class="field">
        <text class="label">新密码</text>
        <view class="control" :class="{ err: pwdErr }">
          <input class="ipt" v-model="pwdSheet.newPassword" placeholder="至少 6 位" placeholder-class="ipt-ph" @input="pwdErr = ''" />
        </view>
        <view v-if="pwdErr" class="hint"><text class="warn">!</text><text>{{ pwdErr }}</text></view>
        <view class="note">重置后该用户下次登录需强制修改密码。</view>
      </view>

      <view class="btn-primary danger" :class="{ loading: submitting }" hover-class="btn-press" :hover-stay-time="60" @click="submitPwd">
        <view v-if="submitting" class="spin"></view>
        <text>{{ submitting ? '提交中...' : '确认重置' }}</text>
      </view>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 20) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import {
  fetchMe, fetchUsers, fetchRoles,
  createUser, updateUser, deleteUser, resetUserPassword, assignUserRole,
} from '@/common/api.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
const loading = ref(false)
const submitting = ref(false)

const users = ref([])
const roles = ref([])
const perms = ref([])

const canCreate = computed(() => perms.value.includes('api:user:create'))
const canUpdate = computed(() => perms.value.includes('api:user:update'))
const canDelete = computed(() => perms.value.includes('api:user:delete'))
const canReset = computed(() => perms.value.includes('api:user:reset-pwd'))
const canAssign = computed(() => perms.value.includes('api:user:assign-role'))

const enabledCount = computed(() => users.value.filter(u => u.userStatus !== false).length)

// 后端仅内置两种角色；拉取失败时用内置兜底
const roleOptions = computed(() => roles.value.length ? roles.value : [
  { roleId: 0, roleName: '超级管理员' },
  { roleId: 1, roleName: '普通用户' },
])

function roleName(id) { return id === 0 ? '超级管理员' : '普通用户' }

const form = reactive({ show: false, mode: 'create', userId: null, username: '', password: '', roleId: 1, phone: '', userStatus: true })
const formErr = reactive({ username: '', password: '', phone: '' })
const roleSheet = reactive({ show: false, userId: null, username: '', roleId: 1, effectMode: 1 })
const pwdSheet = reactive({ show: false, userId: null, username: '', newPassword: '' })
const pwdErr = ref('')

onMounted(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }
  load()
})

function back() { uni.navigateBack() }

async function load() {
  loading.value = true
  try {
    const [me, list] = await Promise.all([fetchMe(), fetchUsers()])
    perms.value = Array.isArray(me.permissions) ? me.permissions : []
    users.value = Array.isArray(list) ? list : []
  } catch (e) {
    uni.showToast({ title: e.message || '加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
  // 角色列表（有权限才有意义；失败静默，用内置兜底）
  try {
    const rs = await fetchRoles()
    if (Array.isArray(rs) && rs.length) roles.value = rs
  } catch (e) { /* 无 api:role:list 权限时忽略 */ }
}

/* ── 新增 / 编辑 ── */
function openCreate() {
  if (!canCreate.value) { uni.showToast({ title: '没有新增用户权限', icon: 'none' }); return }
  Object.assign(form, { show: true, mode: 'create', userId: null, username: '', password: '', roleId: roleOptions.value[1] ? roleOptions.value[1].roleId : 1, phone: '', userStatus: true })
  Object.assign(formErr, { username: '', password: '', phone: '' })
}
function openEdit(u) {
  if (!canUpdate.value) { uni.showToast({ title: '没有编辑用户权限', icon: 'none' }); return }
  Object.assign(form, { show: true, mode: 'edit', userId: u.userId, username: u.username, password: '', roleId: u.roleId, phone: u.phone || '', userStatus: u.userStatus !== false })
  Object.assign(formErr, { username: '', password: '', phone: '' })
}

function validateForm() {
  formErr.username = form.mode === 'create' && !form.username.trim() ? '请输入用户名' : ''
  formErr.password = form.mode === 'create' && (!form.password ? '请输入初始密码' : (form.password.length < 6 ? '密码至少 6 位' : '')) || ''
  formErr.phone = form.phone && !/^1[3-9]\d{9}$/.test(form.phone) ? '手机号格式不正确' : ''
  return !formErr.username && !formErr.password && !formErr.phone
}

async function submitForm() {
  if (submitting.value || !validateForm()) return
  submitting.value = true
  try {
    if (form.mode === 'create') {
      await createUser({ username: form.username.trim(), password: form.password, roleId: form.roleId, phone: form.phone || null })
      uni.showToast({ title: '账号已创建', icon: 'success' })
    } else {
      await updateUser(form.userId, { phone: form.phone || null, userStatus: form.userStatus })
      uni.showToast({ title: '已保存', icon: 'success' })
    }
    form.show = false
    await load()
  } catch (e) {
    uni.showToast({ title: e.message || '提交失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/* ── 分配角色 ── */
function openRole(u) {
  if (!canAssign.value) { uni.showToast({ title: '没有分配角色权限', icon: 'none' }); return }
  Object.assign(roleSheet, { show: true, userId: u.userId, username: u.username, roleId: u.roleId, effectMode: 1 })
}
async function submitRole() {
  if (submitting.value) return
  submitting.value = true
  try {
    await assignUserRole(roleSheet.userId, roleSheet.roleId, roleSheet.effectMode)
    uni.showToast({ title: '角色已分配', icon: 'success' })
    roleSheet.show = false
    await load()
  } catch (e) {
    uni.showToast({ title: e.message || '分配失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/* ── 重置密码 ── */
function openPwd(u) {
  if (!canReset.value) { uni.showToast({ title: '没有重置密码权限', icon: 'none' }); return }
  Object.assign(pwdSheet, { show: true, userId: u.userId, username: u.username, newPassword: '' })
  pwdErr.value = ''
}
async function submitPwd() {
  if (submitting.value) return
  if (!pwdSheet.newPassword || pwdSheet.newPassword.length < 6) { pwdErr.value = '密码至少 6 位'; return }
  submitting.value = true
  try {
    await resetUserPassword(pwdSheet.userId, pwdSheet.newPassword)
    uni.showToast({ title: '密码已重置', icon: 'success' })
    pwdSheet.show = false
  } catch (e) {
    uni.showToast({ title: e.message || '重置失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/* ── 删除 ── */
function confirmDelete(u) {
  if (!canDelete.value) { uni.showToast({ title: '没有删除用户权限', icon: 'none' }); return }
  uni.showModal({
    title: '删除账号',
    content: '确定删除「' + u.username + '」吗？该操作不可恢复。',
    confirmColor: '#D13B2B',
    success: async (res) => {
      if (!res.confirm) return
      try {
        await deleteUser(u.userId)
        uni.showToast({ title: '已删除', icon: 'success' })
        await load()
      } catch (e) {
        uni.showToast({ title: e.message || '删除失败', icon: 'none' })
      }
    }
  })
}

/* ── 点卡片：按权限弹出操作菜单 ── */
function onUserTap(u) {
  const items = []; const actions = []
  if (canUpdate.value) { items.push('编辑资料'); actions.push('edit') }
  if (canAssign.value) { items.push('分配角色'); actions.push('role') }
  if (canReset.value) { items.push('重置密码'); actions.push('reset') }
  if (canDelete.value) { items.push('删除账号'); actions.push('delete') }
  if (!items.length) { uni.showToast({ title: '当前账号无可用操作', icon: 'none' }); return }
  uni.showActionSheet({
    itemList: items,
    success: (res) => {
      const a = actions[res.tapIndex]
      if (a === 'edit') openEdit(u)
      else if (a === 'role') openRole(u)
      else if (a === 'reset') openPwd(u)
      else if (a === 'delete') confirmDelete(u)
    }
  })
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .6; }

.nav { display: flex; align-items: center; justify-content: space-between; padding: 16rpx 0 8rpx; }
.nav-btn { width: 64rpx; height: 64rpx; display: flex; align-items: center; justify-content: center; border-radius: 20rpx; color: $ink; font-size: 32rpx; }
.nav-title { font-size: 34rpx; font-weight: 800; color: $ink; }

.stat-bar { display: flex; align-items: baseline; gap: 8rpx; padding: 12rpx 6rpx 24rpx; }
.stat-n { font-size: 40rpx; font-weight: 800; color: $brand-primary; }
.stat-t { font-size: 24rpx; color: $ink-3; }
.stat-dot { color: $border; font-size: 24rpx; }

.empty { text-align: center; color: $ink-3; font-size: 26rpx; padding: 120rpx 0; }

.list { display: flex; flex-direction: column; gap: 18rpx; }
.u-card { display: flex; align-items: center; gap: 22rpx; background: $surface; border-radius: 28rpx; padding: 26rpx 28rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); }
.card-press { background: $surface-2; }
.u-ava { width: 80rpx; height: 80rpx; border-radius: 22rpx; background: $brand-primary-soft; color: $brand-primary; display: flex; align-items: center; justify-content: center; font-size: 34rpx; font-weight: 800; flex: none; }
.ava-admin { background: #2B2620; color: #fff; }
.u-main { flex: 1; min-width: 0; }
.u-line1 { display: flex; align-items: center; gap: 14rpx; }
.u-name { font-size: 30rpx; font-weight: 700; color: $ink; }
.u-role { font-size: 21rpx; color: $ink-2; background: $surface-2; padding: 4rpx 16rpx; border-radius: 16rpx; }
.role-admin { background: $brand-primary-soft; color: $brand-primary-deep; font-weight: 700; }
.u-line2 { display: flex; align-items: center; gap: 12rpx; margin-top: 10rpx; }
.u-sub { font-size: 24rpx; color: $ink-3; }
.tag-off { font-size: 20rpx; color: #D64545; background: #FBEAEA; padding: 3rpx 12rpx; border-radius: 12rpx; }
.tag-pending { font-size: 20rpx; color: #B26A00; background: #FCF1DC; padding: 3rpx 12rpx; border-radius: 12rpx; }
.u-more { color: #C8BFB2; font-size: 30rpx; padding: 0 6rpx; }

/* 弹层 */
.mask { position: fixed; inset: 0; background: rgba(42,36,29,.45); z-index: 50; }
.sheet { position: fixed; left: 0; right: 0; bottom: 0; z-index: 51; background: $surface; border-radius: 40rpx 40rpx 0 0; padding: 32rpx 36rpx 60rpx; max-height: 84vh; overflow-y: auto; box-shadow: 0 -8rpx 40rpx rgba(42,36,29,.18); }
.sheet-h { display: flex; align-items: center; justify-content: space-between; margin-bottom: 24rpx; }
.sheet-t { font-size: 34rpx; font-weight: 800; color: $ink; }
.sheet-x { color: $ink-3; font-size: 34rpx; padding: 8rpx; }

.target { display: flex; align-items: center; justify-content: space-between; background: $surface-2; border-radius: 20rpx; padding: 20rpx 26rpx; margin-bottom: 26rpx; }
.target-t { font-size: 24rpx; color: $ink-3; }
.target-n { font-size: 28rpx; font-weight: 700; color: $ink; }

.field { margin-bottom: 26rpx; }
.field.row { display: flex; align-items: center; justify-content: space-between; }
.label { display: block; font-size: 25rpx; font-weight: 700; color: $ink-2; margin-bottom: 14rpx; }
.label-opt { color: $ink-3; font-weight: 400; }
.control { position: relative; background: $surface-2; border: 3rpx solid $border; border-radius: $r-input; transition: border-color .2s, background .2s, box-shadow .2s; }
.control.err { border-color: $error; background: $error-soft; }
.control.dis { opacity: .6; }
.control:focus-within { background: $surface; border-color: $brand-primary; box-shadow: 0 0 0 8rpx rgba(201,68,31,.12); }
.ipt { width: 100%; height: 88rpx; padding: 0 28rpx; background: transparent; font-size: 29rpx; color: $ink; }
.ipt-ph { color: $ink-3; font-size: 28rpx; }
.hint { display: flex; align-items: center; gap: 10rpx; margin-top: 12rpx; font-size: 24rpx; color: $error; }
.warn { display: inline-flex; align-items: center; justify-content: center; width: 26rpx; height: 26rpx; border-radius: 50%; background: $error; color: #fff; font-size: 22rpx; font-weight: 800; line-height: 1; }
.note { margin-top: 14rpx; font-size: 23rpx; color: $ink-3; line-height: 1.6; }

.chips { display: flex; flex-wrap: wrap; gap: 16rpx; }
.chip { padding: 16rpx 30rpx; border-radius: $r-pill; background: $surface-2; border: 2rpx solid $border; font-size: 26rpx; color: $ink-2; }
.chip.on { background: $brand-primary-soft; border-color: $brand-primary; color: $brand-primary-deep; font-weight: 700; }

.btn-primary { width: 100%; height: 96rpx; margin-top: 8rpx; background: $brand-primary; color: #fff; border-radius: $r-input; font-size: 30rpx; font-weight: 700; display: flex; align-items: center; justify-content: center; gap: 14rpx; box-shadow: 0 20rpx 44rpx -16rpx rgba(201,68,31,.55); }
.btn-primary.danger { background: $error; box-shadow: 0 20rpx 44rpx -16rpx rgba(209,59,43,.5); }
.btn-press { opacity: .92; transform: translateY(2rpx); }
.spin { width: 32rpx; height: 32rpx; border: 4rpx solid rgba(255,255,255,.4); border-top-color: #fff; border-radius: 50%; animation: spin .7s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.bottom-safe { width: 100%; }
</style>
