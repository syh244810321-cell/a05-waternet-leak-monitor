<template>
  <view class="page">
    <!-- 状态栏占位（navigationStyle: custom） -->
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <!-- 分段控件：登录 / 注册（点击切到注册页） -->
    <view class="seg">
      <view class="seg-thumb"></view>
      <view class="seg-btn active">登录</view>
      <view class="seg-btn" hover-class="seg-press" :hover-stay-time="60" @click="goRegister">获取账号</view>
    </view>

    <!-- 品牌区 -->
    <view class="brand">
      <view class="logo" aria-hidden="true">
        <view class="bar b1"></view>
        <view class="bar b2"></view>
        <view class="bar b3"></view>
      </view>
      <text class="h1">欢迎回来</text>
      <text class="sub">登录你的账号，继续探索</text>
    </view>

    <!-- 表单 -->
    <view class="field">
      <text class="label">账号 / 用户名</text>
      <view class="control" :class="{ err: errors.account }">
        <input
          class="ipt"
          v-model="form.account"
          placeholder="请输入账号（默认 admin）"
          placeholder-class="ipt-ph"
          @blur="validate('account')"
          @input="clearErr('account')"
        />
      </view>
      <view v-if="errors.account" class="hint"><text class="warn">!</text><text>请输入账号</text></view>
    </view>

    <view class="field">
      <text class="label">密码</text>
      <view class="control" :class="{ err: errors.pw }">
        <!-- 密码框：用 v-if/v-else 切两个「固定 type」的 input，避开 App 端
             password 属性 / 动态 type 导致输入框无法聚焦的已知坑（账号框无此属性故正常） -->
        <input
          v-if="!showPw"
          class="ipt ipt-pw"
          v-model="form.pw"
          type="password"
          placeholder="请输入密码"
          placeholder-class="ipt-ph"
          @blur="validate('pw')"
          @input="clearErr('pw')"
        />
        <input
          v-else
          class="ipt ipt-pw"
          v-model="form.pw"
          type="text"
          placeholder="请输入密码"
          placeholder-class="ipt-ph"
          @blur="validate('pw')"
          @input="clearErr('pw')"
        />
        <view class="eye" hover-class="eye-press" :hover-stay-time="50" @click="showPw = !showPw">
          <!-- eye -->
          <svg v-if="!showPw" viewBox="0 0 24 24" width="36" height="36" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
            <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z"/>
            <circle cx="12" cy="12" r="3"/>
          </svg>
          <!-- eye-off -->
          <svg v-else viewBox="0 0 24 24" width="36" height="36" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 3l18 18"/>
            <path d="M10.6 5.1A9.8 9.8 0 0 1 12 5c6 0 9.5 7 9.5 7a17.5 17.5 0 0 1-3.2 4.2M6.6 6.6A16.5 16.5 0 0 0 2.5 12S6 18.5 12 18.5a9.8 9.8 0 0 0 4.2-.9"/>
            <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>
          </svg>
        </view>
      </view>
      <view v-if="errors.pw" class="hint"><text class="warn">!</text><text>密码至少 6 位</text></view>
    </view>

    <view class="row-between">
      <view class="check" hover-class="check-press" :hover-stay-time="50" @click="remember = !remember">
        <view class="box" :class="{ on: remember }"><text v-if="remember" class="ck">✓</text></view>
        <text>记住我</text>
      </view>
      <text class="link" hover-class="link-press" @click="onForgot">忘记密码？</text>
    </view>

    <!-- 登录按钮 -->
    <view
      class="btn-primary"
      :class="{ loading }"
      hover-class="btn-press"
      :hover-stay-time="60"
      @click="onLogin"
    >
      <view v-if="loading" class="spin" aria-hidden="true"></view>
      <text v-if="loading">登录中...</text>
      <text v-else>登录</text>
      <text v-if="!loading" class="arr">→</text>
    </view>

    <view class="foot">
      <text>还没有账号？</text>
      <text class="link" hover-class="link-press" @click="goRegister">联系管理员开通</text>
    </view>

    <!-- 服务器地址：校园网 DHCP，电脑 IP 变了要能就地改，不必重新打包。
         放在登录页而不是「我的 → 关于」——因为连不上时根本进不去「我的」。 -->
    <view class="server">
      <view class="server-row" hover-class="link-press" :hover-stay-time="50" @click="showServer = !showServer">
        <text class="server-l">服务器地址</text>
        <text class="server-v">{{ host }}</text>
        <text class="server-a">{{ showServer ? '收起' : '修改' }}</text>
      </view>
      <view v-if="showServer" class="server-panel">
        <input
          class="server-ipt"
          v-model="serverInput"
          type="text"
          placeholder="http://127.0.0.1:8080"
          placeholder-class="ipt-ph"
        />
        <view class="server-btns">
          <view class="sbtn ghost" hover-class="btn-press" :hover-stay-time="50" @click="onResetServer">恢复默认</view>
          <view class="sbtn ghost" hover-class="btn-press" :hover-stay-time="50" @click="onTestServer">
            {{ testing ? '测试中…' : '测试连接' }}
          </view>
          <view class="sbtn primary" hover-class="btn-press" :hover-stay-time="50" @click="onSaveServer">保存</view>
        </view>
        <text v-if="serverTip" class="server-tip">{{ serverTip }}</text>
        <text v-else class="server-tip">云端已配置，通常无需修改服务器地址</text>
      </view>
    </view>

    <!-- 底部安全区 -->
    <view class="bottom-safe" :style="{ height: (safeBottom + 24) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiBase, setApiBase } from '../../common/api.js'
import { resetMe } from '../../common/auth.js'

// ========== 状态栏与安全区 ==========
const sbHeight = ref(0)
const safeBottom = ref(0)
onMounted(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }
  // 注册成功后跳回登录页时预填用户名（便于直接登录）
  try {
    const pre = uni.getStorageSync('prefill_username')
    if (pre) {
      form.account = pre
      form.pw = ''
      uni.removeStorageSync('prefill_username')
    }
  } catch (e) { /* ignore */ }
})

// ========== 表单状态 ==========
// ⚠️ 不要预填账号密码：登录页是打进 App 包的，写死凭据等于把管理员口令随包分发
//    （演示时可用「记住我」省去重复输入，首次登录仍需手输）
const form = reactive({ account: '', pw: '' })
const errors = reactive({ account: false, pw: false })
const showPw = ref(false)
const remember = ref(true)
const loading = ref(false)

// ========== 服务器地址（运行时可就地改） ==========
// 为什么放在登录页：校园网 DHCP，电脑 IP 说变就变；IP 一错就连不上，
// 而「服务器地址」若只放在「我的 → 关于系统」，连不上时根本进不去那个页面。
const showServer = ref(false)
const serverInput = ref(apiBase())
const serverTip = ref('')
const testing = ref(false)
/** 只显示 host 部分，省得一长串挤破布局 */
const host = computed(() => apiBase().replace(/^https?:\/\//, ''))

function onSaveServer() {
  const v = serverInput.value.trim()
  // 补协议：用户常直接粘 IP，这里帮着补全，不报错打断
  const withProto = v && !/^https?:\/\//i.test(v) ? 'http://' + v : v
  const eff = setApiBase(withProto)
  serverInput.value = eff
  serverTip.value = '已保存：' + eff
  return eff
}
function onResetServer() {
  const eff = setApiBase('')
  serverInput.value = eff
  serverTip.value = '已恢复默认：' + eff
}
/** 探活：/api/iot/status 需登录 → 401 说明后端可达、地址填对了（这是最省事的判据） */
function onTestServer() {
  const eff = onSaveServer()
  testing.value = true
  serverTip.value = '测试中…'
  uni.request({
    url: eff + '/api/iot/status',
    method: 'GET',
    timeout: 6000,
    success: (res) => {
      testing.value = false
      if (res.statusCode === 200) serverTip.value = '连接正常，后端已响应'
      else if (res.statusCode === 401) serverTip.value = '后端可达（需登录才取数据）—— 地址没问题，可以直接登录'
      else serverTip.value = '后端可达，返回状态码 ' + res.statusCode
    },
    fail: (e) => {
      testing.value = false
      serverTip.value = '连不上：' + ((e && e.errMsg) || '未知错误')
        + '。请确认网络连接和服务器地址正确'
    },
  })
}

// ========== 校验 ==========
function validate(field) {
  if (field === 'account') errors.account = !form.account.trim()
  if (field === 'pw')      errors.pw      = form.pw.length < 6
  return !errors[field]
}
function clearErr(field) {
  if (errors[field]) errors[field] = false
}

// ========== 跳转 / 占位交互 ==========
function goRegister() {
  uni.navigateTo({ url: '/pages/register/register' })
}
function onForgot() {
  uni.showToast({ title: '找回密码（占位）', icon: 'none' })
}
// ========== 登录 ==========
// 后端地址存在本地存储里，登录页「服务器地址」可就地改 —— 校园网 IP 变了不必重新打包

function onLogin() {
  validate('account'); validate('pw')
  if (errors.account || errors.pw) {
    uni.showToast({ title: '请完善登录信息', icon: 'none' })
    return
  }
  loading.value = true

  uni.request({
    url: apiBase() + '/api/auth/login',
    method: 'POST',
    header: { 'Content-Type': 'application/json' },
    data: {
      username: form.account.trim(),
      password: form.pw,
      deviceId: 'app-android-001'
    },
    success: (res) => {
      loading.value = false
      const body = res.data || {}
      // 后端 ApiResponse 包装：{ code:0, message, data: LoginResponse }
      if (body.code === 0 && body.data) {
        // ⚠ 后端结构是 data.token.accessToken（多嵌套一层），不是 data.accessToken
        const tk = body.data.token || {}
        if (!tk.accessToken) {
          uni.showToast({ title: '登录返回异常：缺少令牌', icon: 'none' })
          return
        }
        uni.setStorageSync('access_token', tk.accessToken)
        uni.setStorageSync('refresh_token', tk.refreshToken || '')
        uni.setStorageSync('user', body.data.user || {})
        // 清空权限缓存：换账号登录必须重新拉取，否则首页/工单页会沿用上一个账号的权限
        resetMe()
        uni.showToast({ title: '登录成功', icon: 'success' })
        setTimeout(() => uni.reLaunch({ url: '/pages/home/home' }), 600)
      } else {
        uni.showToast({ title: body.message || '登录失败', icon: 'none' })
      }
    },
    fail: () => {
      loading.value = false
      serverTip.value = ''
      uni.showModal({
        title: '连接不上后端',
        content: '当前地址 ' + apiBase() + '\n'
          + '请确认网络连接和服务器地址正确。\n'
          + '可在下方「服务器地址」里改地址并点「测试连接」。',
        showCancel: false,
        confirmText: '知道了',
      })
    }
  })
}
</script>

<style lang="scss" scoped>
/* 全局令牌来自 uni.scss：$brand-primary / $ink / $bg / $r-input ... */

.page {
  min-height: 100vh;
  background: $bg;
  padding: 0 48rpx;
  display: flex;
  flex-direction: column;
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Helvetica Neue", Arial, sans-serif;
}
.status-spacer { width: 100%; }

/* ============ 分段控件 ============ */
.seg {
  display: flex;
  background: $surface-2;
  border-radius: $r-pill;
  padding: 8rpx;
  margin: 40rpx 0 56rpx;
  position: relative;
}
.seg-thumb {
  position: absolute; top: 8rpx; bottom: 8rpx; left: 8rpx;
  width: calc(50% - 8rpx);
  background: $surface;
  border-radius: $r-pill;
  box-shadow: 0 2rpx 8rpx rgba(42, 36, 29, .12);
  transition: transform .32s cubic-bezier(.16, 1, .3, 1);
}
.seg-btn {
  flex: 1; text-align: center;
  padding: 16rpx 0;
  font-size: 27rpx; font-weight: 600;
  color: $ink-3;
  position: relative; z-index: 1;
  transition: color .2s;
}
.seg-btn.active { color: $ink; font-weight: 700; }
.seg-press { opacity: .55; }

/* ============ 品牌 ============ */
.brand { margin-bottom: 56rpx; }
.logo {
  width: 92rpx; height: 92rpx;
  border-radius: 28rpx;
  background: linear-gradient(145deg, #E4572E, #C13B17);
  box-shadow: 0 16rpx 40rpx -12rpx rgba(201, 68, 31, .55);
  display: flex; align-items: flex-end; justify-content: center;
  padding: 20rpx 18rpx; gap: 8rpx;
  margin-bottom: 36rpx;
}
.logo .bar { width: 12rpx; background: #fff; border-radius: 4rpx; }
.logo .b1 { height: 22rpx; }
.logo .b2 { height: 38rpx; }
.logo .b3 { height: 54rpx; }

.h1 {
  display: block;
  font-size: 50rpx; font-weight: 800;
  letter-spacing: -.5rpx; line-height: 1.2;
  color: $ink;
}
.sub {
  display: block; margin-top: 14rpx;
  font-size: 27rpx; color: $ink-2;
}

/* ============ 表单字段 ============ */
.field { margin-bottom: 32rpx; }
.label {
  display: block;
  font-size: 25rpx; font-weight: 700; color: $ink-2;
  margin-bottom: 16rpx;
}
.control {
  position: relative;
  background: $surface-2;
  border: 3rpx solid $border;
  border-radius: $r-input;
  transition: border-color .2s, background .2s, box-shadow .2s;
}
.control.err {
  border-color: $error;
  background: $error-soft;
}
.control:focus-within {
  background: $surface;
  border-color: $brand-primary;
  box-shadow: 0 0 0 8rpx rgba(201, 68, 31, .12);
}
.ipt {
  width: 100%; height: 88rpx;
  padding: 0 28rpx;
  background: transparent;
  font-size: 29rpx; color: $ink;
}
.ipt-pw { padding-right: 88rpx; }
.ipt-ph { color: $ink-3; font-size: 29rpx; }
.eye {
  position: absolute; right: 8rpx; top: 50%; transform: translateY(-50%);
  width: 64rpx; height: 64rpx;
  display: flex; align-items: center; justify-content: center;
  color: $ink-3;
}
.eye-press { background: rgba(42, 36, 29, .06); border-radius: 16rpx; }
.eye svg { pointer-events: none; }

.hint {
  display: flex; align-items: center; gap: 10rpx;
  margin-top: 14rpx;
  font-size: 24rpx; color: $error;
}
.warn {
  display: inline-flex; align-items: center; justify-content: center;
  width: 26rpx; height: 26rpx; border-radius: 50%;
  background: $error; color: #fff; font-size: 22rpx; font-weight: 800;
  line-height: 1;
}

/* ============ 行内控件 ============ */
.row-between {
  display: flex; align-items: center; justify-content: space-between;
  margin: 6rpx 0 40rpx;
}
.check {
  display: flex; align-items: center; gap: 14rpx;
  font-size: 26rpx; color: $ink-2;
}
.check-press { opacity: .55; }
.check .box {
  width: 36rpx; height: 36rpx; border-radius: 12rpx;
  border: 3rpx solid $border; background: $surface;
  display: flex; align-items: center; justify-content: center;
  transition: all .18s;
}
.check .box.on {
  background: $brand-primary; border-color: $brand-primary;
}
.check .ck {
  color: #fff; font-size: 22rpx; font-weight: 800; line-height: 1;
}
.link {
  font-size: 26rpx; font-weight: 700; color: $brand-primary-deep;
}
.link-press { opacity: .55; }

/* ============ 按钮 ============ */
.btn-primary {
  width: 100%; height: 96rpx;
  background: $brand-primary; color: #fff;
  border-radius: $r-input;
  font-size: 30rpx; font-weight: 700;
  display: flex; align-items: center; justify-content: center; gap: 14rpx;
  box-shadow: 0 20rpx 44rpx -16rpx rgba(201, 68, 31, .55);
  margin-bottom: 44rpx;
  transition: background .2s;
}
.btn-primary.loading { opacity: .9; }
.btn-press {
  background: $brand-primary-hover;
  transform: translateY(2rpx);
  box-shadow: 0 10rpx 24rpx -14rpx rgba(201, 68, 31, .5);
}
.btn-primary .arr { font-size: 30rpx; line-height: 1; }

.spin {
  width: 32rpx; height: 32rpx;
  border: 4rpx solid rgba(255, 255, 255, .4);
  border-top-color: #fff;
  border-radius: 50%;
  animation: spin .7s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

/* ============ 分割线 ============ */
/* ============ 底部 ============ */
.foot {
  text-align: center;
  margin-top: 52rpx;
  font-size: 26rpx; color: $ink-2;
}
.bottom-safe { width: 100%; }

/* ============ 服务器地址 ============ */
.server { margin-top: 36rpx; }
.server-row {
  display: flex; align-items: center; gap: 14rpx;
  padding: 18rpx 24rpx;
  background: $surface-2; border-radius: $r-input;
}
.server-l { font-size: 24rpx; font-weight: 700; color: $ink-2; flex-shrink: 0; }
.server-v {
  flex: 1; text-align: right;
  font-size: 23rpx; color: $ink-3;
  font-variant-numeric: tabular-nums;
  overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
}
.server-a { font-size: 23rpx; font-weight: 700; color: $brand-primary-deep; flex-shrink: 0; }

.server-panel {
  margin-top: 16rpx; padding: 24rpx;
  background: $surface; border-radius: $r-input;
  border: 3rpx solid $border;
}
.server-ipt {
  width: 100%; height: 84rpx;
  padding: 0 24rpx;
  background: $surface-2;
  border-radius: 14rpx;
  font-size: 26rpx; color: $ink;
  box-sizing: border-box;
}
.server-btns { display: flex; gap: 16rpx; margin-top: 18rpx; }
.sbtn {
  flex: 1; height: 76rpx;
  display: flex; align-items: center; justify-content: center;
  border-radius: $r-input;
  font-size: 25rpx; font-weight: 700;
}
.sbtn.ghost { background: $surface-2; color: $ink-2; }
.sbtn.primary { background: $brand-primary; color: #fff; }
.server-tip {
  display: block; margin-top: 16rpx;
  font-size: 22rpx; color: $ink-3; line-height: 1.6;
}
</style>