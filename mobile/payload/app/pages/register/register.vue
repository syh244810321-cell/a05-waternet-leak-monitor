<template>
  <view class="page">
    <view class="status-spacer" :style="{ height: sbHeight + 'px' }"></view>

    <!-- 分段控件（第二段不再是"注册"，改成"获取账号"，与页面内容一致） -->
    <view class="seg">
      <view class="seg-thumb" :class="{ reg: true }"></view>
      <view class="seg-btn" hover-class="seg-press" :hover-stay-time="60" @click="goLogin">登录</view>
      <view class="seg-btn active">获取账号</view>
    </view>

    <!-- 品牌 -->
    <view class="brand">
      <view class="logo" aria-hidden="true">
        <view class="bar b1"></view>
        <view class="bar b2"></view>
        <view class="bar b3"></view>
      </view>
      <text class="h1">账号由管理员创建</text>
      <text class="sub">本系统不开放自助注册，请联系管理员开通</text>
    </view>

    <!-- 原因说明 -->
    <view class="card note">
      <text class="note-t">为什么不能自助注册？</text>
      <text class="note-b">
        本系统采用 RBAC 权限模型：每个账号的角色（普通用户 / 超级管理员）决定了能看到哪些数据。
        例如普通用户只能查看指派给自己的工单。若开放自助注册，任何人都能自行获取账号，
        后台的数据权限分级就形同虚设。
      </text>
    </view>

    <!-- 获取步骤 -->
    <view class="card">
      <text class="cap">获取账号的三个步骤</text>

      <view class="step">
        <view class="step-n"><text>1</text></view>
        <view class="step-b">
          <text class="step-t">联系管理员</text>
          <text class="step-s">向系统管理员（超级管理员）说明你的用途，申请开通账号</text>
        </view>
      </view>

      <view class="step">
        <view class="step-n"><text>2</text></view>
        <view class="step-b">
          <text class="step-t">管理员在 Web 端建号</text>
          <text class="step-s">路径：系统管理 → 用户管理 → 新增用户，设置用户名、初始密码与角色</text>
        </view>
      </view>

      <view class="step last">
        <view class="step-n"><text>3</text></view>
        <view class="step-b">
          <text class="step-t">回到本页登录</text>
          <text class="step-s">用管理员给的账号登录；系统会要求你首次登录后立即修改密码</text>
        </view>
      </view>
    </view>

    <!-- 密码规则（供管理员建号时参考，也方便用户核对） -->
    <view class="card">
      <text class="cap">密码规则</text>
      <text class="rule-line">8~32 位，且必须同时包含字母、数字、特殊字符（如 !@#$%）</text>
    </view>

    <!-- 按钮 -->
    <view class="btn-primary" hover-class="btn-press" :hover-stay-time="60" @click="goLogin">
      <text>返回登录</text>
      <text class="arr">→</text>
    </view>

    <view class="foot">
      <text>已有账号？</text>
      <text class="link" hover-class="link-press" @click="goLogin">去登录</text>
    </view>

    <view class="bottom-safe" :style="{ height: (safeBottom + 24) + 'px' }"></view>
  </view>
</template>

<script setup>
/**
 * 「获取账号」页。
 *
 * 背景：本页原先是一个自助注册表单，调 `POST /api/auth/register`。
 * 但后端**根本没有这个接口** —— 实测 AuthController 只有 6 个端点
 * （login / refresh / logout / logout-all / me / change-password），
 * 且 SecurityConfig 只放行 login 与 refresh 两个匿名端点：
 *     .requestMatchers("/api/auth/login", "/api/auth/refresh").permitAll()
 *     .anyRequest().authenticated()
 * 所以原注册流程必然 404（即便补上接口也会先被 401 拦掉）。
 *
 * 在"不改后端"的前提下，这里的正确做法不是伪造一个假成功，而是**如实引导**：
 * 账号本来就走"管理员在 Web 端用户管理里创建"（api:user:create），与权限模型一致。
 * 待后端将来提供注册接口，再恢复表单即可。
 */
import { ref, onMounted } from 'vue'

const sbHeight = ref(0)
const safeBottom = ref(0)

onMounted(() => {
  try {
    const info = uni.getSystemInfoSync()
    sbHeight.value = info.statusBarHeight || 0
    safeBottom.value = info.safeAreaInsets ? info.safeAreaInsets.bottom : 0
  } catch (e) { /* ignore */ }
})

function goLogin() {
  uni.navigateBack({ delta: 1, fail: () => uni.reLaunch({ url: '/pages/login/login' }) })
}
</script>

<style lang="scss" scoped>
.page {
  min-height: 100vh;
  background: $bg;
  padding: 0 48rpx;
  display: flex; flex-direction: column;
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Helvetica Neue", Arial, sans-serif;
}
.status-spacer { width: 100%; }

/* ============ 分段控件（第二段激活） ============ */
.seg {
  display: flex; background: $surface-2; border-radius: $r-pill;
  padding: 8rpx; margin: 40rpx 0 48rpx; position: relative;
}
.seg-thumb {
  position: absolute; top: 8rpx; bottom: 8rpx; left: 8rpx;
  width: calc(50% - 8rpx);
  background: $surface; border-radius: $r-pill;
  box-shadow: 0 2rpx 8rpx rgba(42, 36, 29, .12);
  transition: transform .32s cubic-bezier(.16, 1, .3, 1);
}
.seg-thumb.reg { transform: translateX(100%); }
.seg-btn {
  flex: 1; text-align: center;
  padding: 16rpx 0;
  font-size: 27rpx; font-weight: 600; color: $ink-3;
  position: relative; z-index: 1;
  transition: color .2s;
}
.seg-btn.active { color: $ink; font-weight: 700; }
.seg-press { opacity: .55; }

/* ============ 品牌 ============ */
.brand { margin-bottom: 40rpx; }
.logo {
  width: 92rpx; height: 92rpx;
  border-radius: 28rpx;
  background: linear-gradient(145deg, #E4572E, #C13B17);
  box-shadow: 0 16rpx 40rpx -12rpx rgba(201, 68, 31, .55);
  display: flex; align-items: flex-end; justify-content: center;
  padding: 20rpx 18rpx; gap: 8rpx; margin-bottom: 36rpx;
}
.logo .bar { width: 12rpx; background: #fff; border-radius: 4rpx; }
.logo .b1 { height: 22rpx; } .logo .b2 { height: 38rpx; } .logo .b3 { height: 54rpx; }
.h1 { display: block; font-size: 46rpx; font-weight: 800; letter-spacing: -.5rpx; line-height: 1.25; color: $ink; }
.sub { display: block; margin-top: 14rpx; font-size: 26rpx; color: $ink-2; line-height: 1.5; }

/* ============ 卡片 ============ */
.card {
  background: $surface; border-radius: $r-card;
  padding: 28rpx 30rpx; margin-bottom: 22rpx;
  box-shadow: 0 2rpx 16rpx rgba(42, 36, 29, .05);
}
.cap { display: block; font-size: 23rpx; font-weight: 700; color: $ink-3; margin-bottom: 20rpx; }

.note { background: $brand-primary-soft; box-shadow: none; }
.note-t { display: block; font-size: 26rpx; font-weight: 700; color: $brand-primary-deep; margin-bottom: 12rpx; }
.note-b { display: block; font-size: 24rpx; color: $ink-2; line-height: 1.7; }

/* ============ 步骤 ============ */
.step { display: flex; gap: 20rpx; padding: 18rpx 0; border-bottom: 1rpx solid $border; }
.step.last { border-bottom: none; padding-bottom: 0; }
.step-n {
  width: 48rpx; height: 48rpx; border-radius: 50%; flex: none;
  background: $brand-primary; color: #fff;
  display: flex; align-items: center; justify-content: center;
  font-size: 24rpx; font-weight: 800;
}
.step-b { flex: 1; min-width: 0; }
.step-t { display: block; font-size: 26rpx; font-weight: 700; color: $ink; }
.step-s { display: block; margin-top: 8rpx; font-size: 23rpx; color: $ink-3; line-height: 1.6; }

.rule-line { display: block; font-size: 24rpx; color: $ink-2; line-height: 1.6; }

/* ============ 主按钮 ============ */
.btn-primary {
  width: 100%; height: 96rpx;
  background: $brand-primary; color: #fff; border-radius: $r-input;
  font-size: 30rpx; font-weight: 700;
  display: flex; align-items: center; justify-content: center; gap: 14rpx;
  box-shadow: 0 20rpx 44rpx -16rpx rgba(201, 68, 31, .55);
  margin: 10rpx 0 34rpx;
  transition: background .2s;
}
.btn-press {
  background: $brand-primary-hover;
  transform: translateY(2rpx);
  box-shadow: 0 10rpx 24rpx -14rpx rgba(201, 68, 31, .5);
}
.btn-primary .arr { font-size: 30rpx; line-height: 1; }

/* ============ 底部 ============ */
.foot { text-align: center; font-size: 26rpx; color: $ink-2; }
.link { font-size: 26rpx; font-weight: 700; color: $brand-primary-deep; }
.link-press { opacity: .55; }
.bottom-safe { width: 100%; }
</style>
