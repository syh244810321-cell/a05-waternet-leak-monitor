/**
 * 当前登录用户与权限的统一入口。
 *
 * 背景：App 端此前没有"按权限渲染"的统一机制——「我的」页各写一份 fetchMe，
 * 其余页面干脆不判权限，导致管网页绕过身份、按钮鉴权零散。
 *
 * 设计要点：
 *  1. **只消费 `/api/auth/me` 的 `permissions` 扁平数组**（实测 77 条，已含 9 条 `menu:*` 码），
 *     不碰 `menus` 树——它的 `routePath` 全是网站路由（/dashboard、/system/user…），
 *     App 用不上，也不需要任何 `Tab ↔ menu code` 映射表。
 *  2. **单例 + 响应式**：`perms` 是 ref，`has()` 同步可直接在模板/computed 里用，
 *     权限加载完成后界面自动更新，不需要每个页面各自刷新。
 *  3. **失败保留上次结果**：网络抖动时不清空权限，否则所有入口会瞬间消失——
 *     这是演示现场最忌讳的"看起来系统坏了"。
 *  4. 权限的**真正拦截在后端**（`@RequirePermission`），本模块只负责"看不看得见"。
 */
import { ref } from 'vue'
import { fetchMe } from './api.js'

/** 权限码数组（响应式） */
const perms = ref([])
/** 当前用户资料（响应式） */
const profile = ref(null)
/** 是否已成功加载过一次 */
const ready = ref(false)

let inflight = null

/**
 * 加载当前用户信息与权限。
 * @param {boolean} force 是否强制刷新（登录成功、切回前台时用）
 * @returns {Promise<object|null>}
 */
export function loadMe(force) {
  if (ready.value && !force) return Promise.resolve(profile.value)
  if (inflight) return inflight

  inflight = fetchMe()
    .then(function (d) {
      profile.value = d || null
      perms.value = (d && d.permissions) || []
      ready.value = true
      inflight = null
      return profile.value
    })
    .catch(function (e) {
      inflight = null
      // ⚠️ 失败时保留上一次结果，不清空
      return profile.value
    })
  return inflight
}

/**
 * 是否持有某个权限码（同步，可直接在模板里用）。
 * @param {string} code 权限码；**传空/undefined 视为不限制**（返回 true）
 */
export function has(code) {
  if (!code) return true
  return perms.value.indexOf(code) >= 0
}

/** 是否已加载完成（用于避免权限未到时的按钮闪烁） */
export function isReady() {
  return ready.value
}

/** 登出/切换账号时清空，下次自动重新拉取 */
export function resetMe() {
  perms.value = []
  profile.value = null
  ready.value = false
  inflight = null
}

/** 当前用户资料（响应式） */
export function useProfile() {
  return profile
}

/** 权限码数组（响应式，只读用途） */
export function usePerms() {
  return perms
}
