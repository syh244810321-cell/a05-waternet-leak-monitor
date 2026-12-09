<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <!-- 自绘导航（navigationStyle: custom） -->
    <view class="nav">
      <view class="nav-back" hover-class="press" :hover-stay-time="60" @click="back">
        <text class="fas fa-chevron-left"></text>
      </view>
      <text class="nav-title">修改密码</text>
      <view class="nav-holder"></view>
    </view>

    <view class="intro">
      <text class="intro-t">为保障账号安全</text>
      <text class="intro-s">修改成功后，其它设备上的登录不受影响；建议定期更换密码。</text>
    </view>

    <view class="card">
      <view class="field">
        <text class="label">当前密码</text>
        <view class="control" :class="{ err: errors.old }">
          <input v-if="!show.old" class="ipt" v-model="form.old" type="password" placeholder="请输入当前密码" placeholder-class="ipt-ph" @input="errors.old = ''" />
          <input v-else class="ipt" v-model="form.old" type="text" placeholder="请输入当前密码" placeholder-class="ipt-ph" @input="errors.old = ''" />
          <view class="eye" hover-class="eye-press" :hover-stay-time="50" @click="show.old = !show.old"><text :class="'fas ' + (show.old ? 'fa-eye-slash' : 'fa-eye')"></text></view>
        </view>
        <view v-if="errors.old" class="hint"><text class="warn">!</text><text>{{ errors.old }}</text></view>
      </view>

      <view class="field">
        <text class="label">新密码</text>
        <view class="control" :class="{ err: errors.next }">
          <input v-if="!show.next" class="ipt" v-model="form.next" type="password" placeholder="至少 6 位，建议字母+数字" placeholder-class="ipt-ph" @input="errors.next = ''" />
          <input v-else class="ipt" v-model="form.next" type="text" placeholder="至少 6 位，建议字母+数字" placeholder-class="ipt-ph" @input="errors.next = ''" />
          <view class="eye" hover-class="eye-press" :hover-stay-time="50" @click="show.next = !show.next"><text :class="'fas ' + (show.next ? 'fa-eye-slash' : 'fa-eye')"></text></view>
        </view>
        <view v-if="errors.next" class="hint"><text class="warn">!</text><text>{{ errors.next }}</text></view>
      </view>

      <view class="field">
        <text class="label">确认新密码</text>
        <view class="control" :class="{ err: errors.confirm }">
          <input v-if="!show.confirm" class="ipt" v-model="form.confirm" type="password" placeholder="请再次输入新密码" placeholder-class="ipt-ph" @input="errors.confirm = ''" />
          <input v-else class="ipt" v-model="form.confirm" type="text" placeholder="请再次输入新密码" placeholder-class="ipt-ph" @input="errors.confirm = ''" />
          <view class="eye" hover-class="eye-press" :hover-stay-time="50" @click="show.confirm = !show.confirm"><text :class="'fas ' + (show.confirm ? 'fa-eye-slash' : 'fa-eye')"></text></view>
        </view>
        <view v-if="errors.confirm" class="hint"><text class="warn">!</text><text>{{ errors.confirm }}</text></view>
      </view>
    </view>

    <view class="btn-primary" :class="{ loading }" hover-class="btn-press" :hover-stay-time="60" @click="onSubmit">
      <view v-if="loading" class="spin" aria-hidden="true"></view>
      <text>{{ loading ? '提交中...' : '确认修改' }}</text>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 30) + 'px' }"></view>
  </view>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { changePassword } from '@/common/api.js'

const sbHeight = ref(0)
const safeBottom = ref(0)
const loading = ref(false)
const form = reactive({ old: '', next: '', confirm: '' })
const show = reactive({ old: false, next: false, confirm: false })
const errors = reactive({ old: '', next: '', confirm: '' })

onMounted(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }
})

function back() { uni.navigateBack() }

function validate() {
  if (!form.old) errors.old = '请输入当前密码'
  else errors.old = ''

  if (!form.next) errors.next = '请输入新密码'
  else if (form.next.length < 6) errors.next = '新密码至少 6 位'
  else if (form.next === form.old) errors.next = '新密码不能与当前密码相同'
  else errors.next = ''

  if (!form.confirm) errors.confirm = '请再次输入新密码'
  else if (form.confirm !== form.next) errors.confirm = '两次输入的新密码不一致'
  else errors.confirm = ''

  return !errors.old && !errors.next && !errors.confirm
}

async function onSubmit() {
  if (loading.value) return
  if (!validate()) return
  loading.value = true
  try {
    await changePassword(form.old, form.next)
    uni.showToast({ title: '密码已修改', icon: 'success' })
    setTimeout(() => uni.navigateBack(), 800)
  } catch (e) {
    uni.showToast({ title: e.message || '修改失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}
</script>

<style lang="scss" scoped>
.page { min-height: 100vh; background: $bg; padding: 0 32rpx; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; }
.status-spacer { width: 100%; }
.press { opacity: .6; }

.nav { display: flex; align-items: center; justify-content: space-between; padding: 16rpx 0 24rpx; }
.nav-back, .nav-holder { width: 64rpx; height: 64rpx; display: flex; align-items: center; justify-content: center; }
.nav-back { border-radius: 20rpx; color: $ink; font-size: 32rpx; }
.nav-title { font-size: 34rpx; font-weight: 800; color: $ink; }

.intro { padding: 4rpx 6rpx 28rpx; }
.intro-t { display: block; font-size: 30rpx; font-weight: 700; color: $ink; }
.intro-s { display: block; margin-top: 10rpx; font-size: 24rpx; color: $ink-3; line-height: 1.6; }

.card { background: $surface; border-radius: 28rpx; padding: 32rpx 28rpx 12rpx; box-shadow: 0 2rpx 16rpx rgba(42,36,29,.05); margin-bottom: 36rpx; }
.field { margin-bottom: 28rpx; }
.label { display: block; font-size: 25rpx; font-weight: 700; color: $ink-2; margin-bottom: 14rpx; }
.control { position: relative; background: $surface-2; border: 3rpx solid $border; border-radius: $r-input; transition: border-color .2s, background .2s, box-shadow .2s; }
.control.err { border-color: $error; background: $error-soft; }
.control:focus-within { background: $surface; border-color: $brand-primary; box-shadow: 0 0 0 8rpx rgba(201,68,31,.12); }
.ipt { width: 100%; height: 88rpx; padding: 0 88rpx 0 28rpx; background: transparent; font-size: 29rpx; color: $ink; }
.ipt-ph { color: $ink-3; font-size: 28rpx; }
.eye { position: absolute; right: 8rpx; top: 50%; transform: translateY(-50%); width: 64rpx; height: 64rpx; display: flex; align-items: center; justify-content: center; color: $ink-3; font-size: 30rpx; }
.eye-press { background: rgba(42,36,29,.06); border-radius: 16rpx; }
.hint { display: flex; align-items: center; gap: 10rpx; margin-top: 12rpx; font-size: 24rpx; color: $error; }
.warn { display: inline-flex; align-items: center; justify-content: center; width: 26rpx; height: 26rpx; border-radius: 50%; background: $error; color: #fff; font-size: 22rpx; font-weight: 800; line-height: 1; }

.btn-primary { width: 100%; height: 96rpx; background: $brand-primary; color: #fff; border-radius: $r-input; font-size: 30rpx; font-weight: 700; display: flex; align-items: center; justify-content: center; gap: 14rpx; box-shadow: 0 20rpx 44rpx -16rpx rgba(201,68,31,.55); transition: background .2s; }
.btn-primary.loading { opacity: .9; }
.btn-press { background: $brand-primary-hover; transform: translateY(2rpx); }
.spin { width: 32rpx; height: 32rpx; border: 4rpx solid rgba(255,255,255,.4); border-top-color: #fff; border-radius: 50%; animation: spin .7s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.bottom-safe { width: 100%; }
</style>
