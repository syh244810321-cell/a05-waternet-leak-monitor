<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <view class="head">
      <text class="hi">我的</text>
      <!-- 副标题按实际渲染的分组动态生成：普通用户看不到"系统管理"，
           写死成「账户 · 系统管理」会指向一个不存在的入口 -->
      <text class="sub">{{ hasAnyAdmin ? '账户 · 系统管理' : '账户' }}</text>
    </view>

    <!-- 用户信息卡：数据来自 /api/auth/me -->
    <view class="me-card">
      <view class="ava">{{ avatarChar }}</view>
      <view class="me-info">
        <text class="me-name">{{ user.username || '未登录' }}</text>
        <view class="me-meta">
          <text v-if="user.roleName" class="me-role">{{ user.roleName }}</text>
          <text v-if="user.phone" class="me-phone">{{ user.phone }}</text>
        </view>
      </view>
      <view v-if="loading" class="me-spin" aria-hidden="true"></view>
    </view>

    <!-- 账户菜单 -->
    <view class="menu">
      <text class="cap">账户</text>
      <view class="mi" hover-class="press" :hover-stay-time="60" @click="go('/pages/me/password')">
        <view class="mi-ic"><text class="fas fa-lock"></text></view>
        <text class="mi-t">修改密码</text>
        <text class="mi-ar fas fa-chevron-right"></text>
      </view>
      <view class="mi" hover-class="press" :hover-stay-time="60" @click="go('/pages/me/about')">
        <view class="mi-ic"><text class="fas fa-info-circle"></text></view>
        <text class="mi-t">关于系统</text>
        <text class="mi-ar fas fa-chevron-right"></text>
      </view>
    </view>

    <!-- 系统管理菜单：按后端 permissions 显隐（普通用户不显示） -->
    <view v-if="hasAnyAdmin" class="menu">
      <text class="cap">系统管理（管理员）</text>
      <view v-if="canUsers" class="mi" hover-class="press" :hover-stay-time="60" @click="go('/pages/me/users')">
        <view class="mi-ic"><text class="fas fa-users"></text></view>
        <text class="mi-t">用户管理</text>
        <text class="mi-ar fas fa-chevron-right"></text>
      </view>
      <view v-if="canRoles" class="mi" hover-class="press" :hover-stay-time="60" @click="go('/pages/me/roles')">
        <view class="mi-ic"><text class="fas fa-key"></text></view>
        <text class="mi-t">角色权限</text>
        <text class="mi-ar fas fa-chevron-right"></text>
      </view>
      <view v-if="canLogs" class="mi" hover-class="press" :hover-stay-time="60" @click="go('/pages/me/logs')">
        <view class="mi-ic"><text class="fas fa-file-alt"></text></view>
        <text class="mi-t">登录日志</text>
        <text class="mi-ar fas fa-chevron-right"></text>
      </view>
    </view>

    <!-- 退出登录 -->
    <view class="menu">
      <view class="mi" hover-class="press" :hover-stay-time="60" @click="onLogout">
        <view class="mi-ic mi-ic-danger"><text class="fas fa-sign-out-alt"></text></view>
        <text class="mi-t mi-t-danger">退出登录</text>
        <text class="mi-ar fas fa-chevron-right"></text>
      </view>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 30) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { logoutApi } from '@/common/api.js'
import { loadMe as loadAuth, has, usePerms, resetMe } from '@/common/auth.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
const loading = ref(false)
const user = ref({ username: '', roleName: '', phone: '' })
// 统一走权限单例：与工单页/首页共用同一份权限，避免各页重复请求且口径不一
const perms = usePerms()

const avatarChar = computed(() => (user.value.username || 'U').slice(0, 1).toUpperCase())
const canUsers = computed(() => has('api:user:list'))
const canRoles = computed(() => has('api:role:list'))
const canLogs = computed(() => has('api:login-log:list'))
const hasAnyAdmin = computed(() => canUsers.value || canRoles.value || canLogs.value)

onMounted(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }
})

// 每次进入页面拉取最新用户信息（角色/权限可能被管理员改动）
onShow(() => { loadMe() })

async function loadMe() {
  loading.value = true
  try {
    // force=true：每次进入都拉最新的角色/权限（管理员可能刚改过）
    const me = await loadAuth(true)
    if (!me) throw new Error('用户信息为空')
    user.value = {
      username: me.username || '',
      roleName: me.roleName || '',
      phone: me.phone || '',
    }
    uni.setStorageSync('user', { username: me.username, roleName: me.roleName })
  } catch (e) {
    // 兜底：用本地缓存的用户信息展示（401 由 api 层统一跳登录）
    const cached = uni.getStorageSync('user') || {}
    user.value = {
      username: cached.username || cached.userName || '',
      roleName: cached.roleName || '',
      phone: cached.phone || '',
    }
    if (!perms.value.length) {
      uni.showToast({ title: e.message || '用户信息加载失败', icon: 'none' })
    }
  } finally {
    loading.value = false
  }
}

function go(url) {
  uni.navigateTo({ url })
}

function onLogout() {
  uni.showModal({
    title: '退出登录',
    content: '确定要退出当前账号吗？',
    success: async (res) => {
      if (!res.confirm) return
      try { await logoutApi() } catch (e) { /* 后端失败也照常本地登出 */ }
      // #ifdef H5
      try { sessionStorage.removeItem('a05_gis_token') } catch (e) { /* ignore */ }
      // #endif
      uni.removeStorageSync('access_token')
      uni.removeStorageSync('refresh_token')
      uni.removeStorageSync('user')
      // 清空权限缓存：否则换账号登录后仍沿用的是上一个账号的权限
      resetMe()
      uni.showToast({ title: '已退出登录', icon: 'none' })
      setTimeout(() => uni.reLaunch({ url: '/pages/login/login' }), 600)
    }
  })
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .6; }
.head { padding: 16rpx 4rpx 28rpx; }
.hi { font-size: 44rpx; font-weight: 800; color: $ink; display: block; }
.sub { font-size: 24rpx; color: $ink-3; margin-top: 8rpx; display: block; }

.me-card { position: relative; background: linear-gradient(135deg, #2B2620, #433A30); border-radius: 32rpx; padding: 36rpx; color: #fff; display: flex; align-items: center; gap: 26rpx; margin-bottom: 24rpx; }
.ava { width: 100rpx; height: 100rpx; border-radius: 28rpx; background: $brand-primary; display: flex; align-items: center; justify-content: center; font-size: 44rpx; font-weight: 800; flex: none; }
.me-info { flex: 1; min-width: 0; }
.me-name { font-size: 34rpx; font-weight: 800; display: block; }
.me-meta { display: flex; align-items: center; gap: 14rpx; margin-top: 12rpx; }
.me-role { display: inline-block; font-size: 22rpx; background: rgba(255,255,255,.16); padding: 6rpx 20rpx; border-radius: 20rpx; }
.me-phone { font-size: 22rpx; color: rgba(255,255,255,.7); }
.me-spin { width: 32rpx; height: 32rpx; border: 4rpx solid rgba(255,255,255,.3); border-top-color: #fff; border-radius: 50%; animation: spin .7s linear infinite; flex: none; }
@keyframes spin { to { transform: rotate(360deg); } }

.menu { background: $surface; border-radius: 28rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); overflow: hidden; margin-bottom: 22rpx; }
.cap { font-size: 22rpx; color: $ink-3; padding: 24rpx 30rpx 8rpx; font-weight: 700; display: block; }
.mi { display: flex; align-items: center; gap: 22rpx; padding: 28rpx 30rpx; border-bottom: 1rpx solid $border; }
.mi:last-child { border-bottom: none; }
.mi-ic { width: 62rpx; height: 62rpx; border-radius: 18rpx; background: $brand-primary-soft; color: $brand-primary; display: flex; align-items: center; justify-content: center; font-size: 28rpx; }
.mi-ic-danger { background: #FBEAEA; color: #D64545; }
.mi-t { flex: 1; font-size: 28rpx; color: $ink; font-weight: 600; }
.mi-t-danger { color: #D64545; }
.mi-ar { color: #C8BFB2; font-size: 28rpx; }
.bottom-safe { width: 100%; }
</style>
