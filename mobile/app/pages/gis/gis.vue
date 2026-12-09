<template>
  <view class="gis-page">
    <web-view :src="mapSrc"></web-view>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { apiBase } from '@/common/api.js'

// App 端「管网一张图」：用 web-view 加载 hybrid/html/gis-map.html（已单屏化、本地化 Leaflet），
// 并通过 ?base= 注入后端地址、?token= 注入**当前登录用户的令牌**。
//
// ⚠️ 以前页面内部硬编码 admin 账号自行登录，导致：① 越权取数；② 登录日志被 admin 记录污染；
//    ③ 管理员改密后管网页永久退化到快照。现在改为继承 App 的登录态，页面不再持有任何凭据。
// 后端不可达时页面自动回退到内置快照，演示永远可打开。
const mapSrc = ref('')
/** 已注入的 token，用于判断是否需要重建 web-view（换账号/重新登录后必须重建） */
let currentToken = ''

function build() {
  const token = uni.getStorageSync('access_token') || ''
  const q = ['base=' + encodeURIComponent(apiBase())]
  // #ifdef H5
  try {
    if (token) sessionStorage.setItem('a05_gis_token', token)
    else sessionStorage.removeItem('a05_gis_token')
  } catch (e) { /* ignore */ }
  // #endif
  // #ifndef H5
  if (token) q.push('token=' + encodeURIComponent(token))
  // #endif
  return '/hybrid/html/gis-map.html?' + q.join('&')
}

onShow(() => {
  const src = build()
  // 只有地址或令牌变化时才重新赋值，否则 web-view 会白白刷新一次（地图重画、体验差）
  const token = uni.getStorageSync('access_token') || ''
  if (src !== mapSrc.value || token !== currentToken) {
    mapSrc.value = src
    currentToken = token
  }
})
</script>

<style lang="scss" scoped>
.gis-page {
  width: 100%;
  height: 100vh;
  background: $bg;
  // web-view 是原生组件，铺满整屏（页面已 navigationStyle: custom）
  :deep(web-view) {
    width: 100%;
    height: 100%;
  }
}
</style>
