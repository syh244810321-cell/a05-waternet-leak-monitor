<template>
  <web-view :src="src"></web-view>
</template>

<script setup>
/**
 * 管网定位（二级页）—— 从工单详情带设备号与坐标进入，地图居中并高亮该设备。
 *
 * 为什么单独开一页而不用「管网」Tab：
 *   Tab 页只能用 uni.switchTab 跳转，而 switchTab 会清空非 Tab 页面栈，
 *   按返回键回不到工单详情（工人丢失上下文）。
 *   本页用 navigateTo 进入、原生导航栏自带返回键，返回即回到工单详情。
 *
 * 传给 HTML 的参数：
 *   base   后端地址（与 App 同一处 BASE_URL）
 *   token  当前登录令牌 —— 复用它取数，页面不再持有任何凭据
 *   embed  1 = 隐藏 HTML 自带顶栏（本页已有原生导航栏，避免双标题）
 *   focus  1 = 定位模式
 *   id / lng / lat / zone  定位目标设备
 */
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { apiBase } from '@/common/api.js'

const src = ref('')

function title(t) {
  try { uni.setNavigationBarTitle({ title: t }) } catch (e) { /* ignore */ }
}

function build(params) {
  const q = ['base=' + encodeURIComponent(apiBase()), 'embed=1']
  // 带上当前登录令牌：HTML 优先用它取数，页面内不保存任何账号密码
  const token = uni.getStorageSync('access_token')
  // #ifdef H5
  try {
    if (token) sessionStorage.setItem('a05_gis_token', token)
    else sessionStorage.removeItem('a05_gis_token')
  } catch (e) { /* ignore */ }
  // #endif
  // #ifndef H5
  if (token) q.push('token=' + encodeURIComponent(token))
  // #endif
  if (params && params.id) {
    q.push('focus=1')
    q.push('id=' + encodeURIComponent(params.id))
    if (params.lng && params.lat) {
      q.push('lng=' + params.lng)
      q.push('lat=' + params.lat)
    }
    if (params.zone) q.push('zone=' + encodeURIComponent(params.zone))
    title(params.id + ' · 管网定位')
  } else {
    title('管网定位')
  }
  return '/hybrid/html/gis-map.html?' + q.join('&')
}

onLoad((opt) => {
  src.value = build(opt)
})
</script>

<style>
page { background: #F7F2EA; }
</style>
