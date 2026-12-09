/**
 * 公共接口层 —— 统一 BASE_URL、token 注入、ApiResponse 解包。
 *
 * 后端：java-backend（Spring Boot），server.port = 8081（dev profile）
 * 数据源：PostgreSQL localhost:5432/waternet_monitor —— 与 Web 端**同一个后端、同一个库**，
 *         故 App 读写的就是 Web 看到的那份数据；App **不直连数据库**（直连会绕过后端
 *         的 JWT 鉴权、@RequirePermission 和行级数据权限 data:order:own）。
 *
 * ⚠️ 校园网是 DHCP，电脑 IP 变了会导致全 App 请求失败。两层兜底：
 *    1. 默认值 DEFAULT_BASE_URL（下面这一行）—— 改这里需要重新打包；
 *    2. **运行时可改**：登录页底部「服务器地址」，写进本地存储即生效，不用重新打包。
 *       这是首选手段——IP 变了不必再改代码。
 *    模拟器/真机不能用 localhost —— 那指的是设备自己。
 *    变更记录：127.0.0.1(9/14) → 127.0.0.1(9/15 上午) → 127.0.0.1(9/15 晚)
 *             → 127.0.0.1(9/16 上午) → 127.0.0.1(9/16 13:25) → 127.0.0.1(9/17)
 *             → 127.0.0.1(9/27，切到 waternet_9_25_v2 后端后实测 IP)
 */
let cloudBase = 'http://127.0.0.1:8080'
// #ifdef H5
// The mobile web build uses its own origin; Nginx proxies /api to A05.
cloudBase = window.location.origin
// #endif
export const DEFAULT_BASE_URL = cloudBase

/** 本地存储 key：运行时可改的服务器地址 */
export const BASE_URL_KEY = 'api_base_url'

/**
 * 取当前生效的后端地址。
 * 优先用运行时设置的（登录页可改），没有才回落到打包默认值。
 * @returns {string} 形如 http://127.0.0.1:8081（无尾斜杠）
 */
export function apiBase() {
  try {
    const v = uni.getStorageSync(BASE_URL_KEY)
    if (v) return String(v).replace(/\/+$/, '')
  } catch (e) { /* ignore */ }
  return DEFAULT_BASE_URL
}

/**
 * 运行时设置后端地址（登录页「服务器地址」用）。
 * @param {string} url 传空字符串 = 恢复默认
 * @returns {string} 设置后生效的地址
 */
export function setApiBase(url) {
  const v = String(url || '').trim().replace(/\/+$/, '')
  try {
    if (v) uni.setStorageSync(BASE_URL_KEY, v)
    else uni.removeStorageSync(BASE_URL_KEY)
  } catch (e) { /* ignore */ }
  return apiBase()
}

/**
 * 兼容旧引用：仍导出 BASE_URL，但它是**打包时的默认值**，不含运行时覆盖。
 * 需要"当前生效地址"请用 `apiBase()`。
 */
export const BASE_URL = DEFAULT_BASE_URL

/** 登录态失效时是否自动跳登录页（避免多请求并发时反复跳转） */
let redirecting = false

/**
 * 吸收后端下发的续期令牌（响应头 `X-New-Access-Token`）。
 *
 * ⚠️ 不接这个头会**必然掉线**，不是可选项：
 *    后端 `JwtAuthenticationFilter` 是「单设备登录」模型，每个请求都要求
 *    Access Token 的 `jti` 与当前活跃会话的 `access_jti` 完全一致；
 *    而 `JwtTokenProvider.shouldRenew` 判定「剩余有效期 ≤ 30 分钟」时会签发新令牌，
 *    **同时把会话的 access_jti 换成新令牌的 jti**，再用这个响应头下发。
 *    所以客户端必须立刻换用新令牌 —— 否则旧令牌的 jti 立马对不上，
 *    下一次请求就 401（表现为用着用着突然被踢回登录页）。
 *
 * 触发时机：Access Token 总有效期 2 小时（`access-token-expire-hours: 2`），
 *          续期阈值 30 分钟（`renew-threshold-minutes: 30`）
 *          → 大约连续使用 90 分钟后开始触发。
 *
 * Web 端 `utils/request.ts` 早有此处理（`response.headers['x-new-access-token']`），
 * App 端此前漏了，这里补上。
 *
 * @param {object} header uni.request / uni.uploadFile 返回的 res.header
 */
function absorbNewToken(header) {
  if (!header || typeof header !== 'object') return
  let v = header['X-New-Access-Token'] || header['x-new-access-token']
  if (!v) {
    // 兜底：各平台对 header 名大小写的处理不一致，做一次不区分大小写的查找
    const key = Object.keys(header).find((n) => String(n).toLowerCase() === 'x-new-access-token')
    if (key) v = header[key]
  }
  if (v && typeof v === 'string' && v.length > 20) {
    try { uni.setStorageSync('access_token', v) } catch (e) { /* ignore */ }
  }
}

/**
 * 统一请求。
 * 后端响应体固定为 { code, message, data }，code === 0 视为成功。
 * @param {string} path  以 / 开头的接口路径
 * @returns {Promise<any>} 直接 resolve 出 data 部分
 */
export function request(path, { method = 'GET', data, auth = true, timeout = 15000 } = {}) {
  return new Promise((resolve, reject) => {
    const header = { 'Content-Type': 'application/json' }
    if (auth) {
      const token = uni.getStorageSync('access_token')
      if (token) header.Authorization = 'Bearer ' + token
    }

    uni.request({
      url: apiBase() + path,
      method,
      data,
      header,
      timeout,
      success: (res) => {
        // 先接续期令牌：后端一旦续期，旧令牌马上失效，晚一步就 401
        absorbNewToken(res.header)
        const body = res.data || {}
        if (body.code === 0) {
          resolve(body.data)
          return
        }
        // 401 = 未登录或令牌无效 → 清登录态回登录页
        if (res.statusCode === 401 || body.code === 401) {
          if (!redirecting) {
            redirecting = true
            const hadToken = !!uni.getStorageSync('access_token')
            uni.removeStorageSync('access_token')
            uni.showToast({
              title: hadToken ? '登录已过期，请重新登录' : '登录状态丢失，请重新登录',
              icon: 'none',
            })
            setTimeout(() => {
              redirecting = false
              uni.reLaunch({ url: '/pages/login/login' })
            }, 900)
          }
          reject(new Error('unauthorized'))
          return
        }

        // 403 = 权限不足：只提示，**不踢出登录**
        if (res.statusCode === 403 || body.code === 403) {
          reject(new Error(body.message || '当前账号没有该操作权限'))
          return
        }
        reject(new Error(body.message || ('请求失败（' + res.statusCode + '）')))
      },
      fail: (err) => {
        // 连不上多半是电脑 IP 变了（校园网 DHCP）：引导去登录页改「服务器地址」
        const raw = (err && err.errMsg) || ''
        const hint = /timeout/i.test(raw)
          ? '连接超时：请检查网络及服务器地址'
          : '网络异常：请检查后端是否启动，或到登录页改「服务器地址」'
        reject(new Error(hint))
      },
    })
  })
}

/* ══════════════ IoT 时序相关接口 ══════════════ */

/** 取图表可选设备列表（实测返回 15 台：3 分区 × 5 台） */
export function fetchChartDevices() {
  return request('/api/iot/chart-devices')
}

/**
 * 取某台设备的近 N 分钟时序。
 * 返回 { deviceId, deviceName, zoneId, zoneName, points: [{collectTime, flowValue, pressValue}] }
 */
export function fetchTimeseries(deviceId, minutes = 10) {
  return request(`/api/iot/timeseries?deviceId=${encodeURIComponent(deviceId)}&minutes=${minutes}`)
}

/* ══════════════ 认证 / 当前用户 ══════════════ */

/** 当前登录用户信息（含 permissions 权限 code 列表与 menus 菜单树），用于「我的」页与按钮级鉴权 */
export function fetchMe() {
  return request('/api/auth/me')
}

/** 修改当前用户密码 { oldPassword, newPassword } */
export function changePassword(oldPassword, newPassword) {
  return request('/api/auth/change-password', { method: 'POST', data: { oldPassword, newPassword } })
}

/**
 * 登出。
 *
 * ⚠️ 纠正一处旧注释（原写"单端登出：只销毁当前端会话，其它端不受影响"，与实现不符）：
 *    后端 `TokenSessionService.logoutCurrent` 内部调用的是
 *    `userSessionMapper.deactivateAllByUserId(userId)` —— 即把该用户**所有**会话一并置为失效。
 *    不过本系统是「单设备登录」模型，同一用户同时只可能有一个活跃会话
 *    （DB 上有部分唯一索引 `UNIQUE (user_id) WHERE is_active = true`，
 *    且 `createSession` 会先 `deactivateAllByUserId`），所以两者实际效果一致。
 */
export function logoutApi() {
  return request('/api/auth/logout', { method: 'POST' })
}

/* ══════════════ 用户管理（管理员）══════════════ */

/** 用户列表 */
export function fetchUsers() {
  return request('/api/users')
}

/** 用户详情 */
export function fetchUser(id) {
  return request(`/api/users/${id}`)
}

/** 新增用户 { username, password, roleId, phone } */
export function createUser(data) {
  return request('/api/users', { method: 'POST', data })
}

/** 更新用户 { phone, userStatus } */
export function updateUser(id, data) {
  return request(`/api/users/${id}`, { method: 'PUT', data })
}

/** 删除用户 */
export function deleteUser(id) {
  return request(`/api/users/${id}`, { method: 'DELETE' })
}

/** 管理员重置某用户密码 { newPassword } */
export function resetUserPassword(id, newPassword) {
  return request(`/api/users/${id}/reset-password`, { method: 'POST', data: { newPassword } })
}

/** 给用户分配角色 { roleId, effectMode }（1=即时生效 2=下次登录生效） */
export function assignUserRole(id, roleId, effectMode = 1) {
  return request(`/api/users/${id}/role`, { method: 'PUT', data: { roleId, effectMode } })
}

/* ══════════════ 角色 / 权限（管理员）══════════════ */

/** 角色列表 */
export function fetchRoles() {
  return request('/api/roles')
}

/** 某角色已授权的权限 id 列表 */
export function fetchRolePermissions(id) {
  return request(`/api/roles/${id}/permissions`)
}

/** 保存角色权限（后端 @NotEmpty：权限 id 列表不能为空） */
export function saveRolePermissions(id, permissionIds) {
  return request(`/api/roles/${id}/permissions`, { method: 'PUT', data: { permissionIds } })
}

/** 全部权限树（菜单/按钮/接口三层） */
export function fetchPermissions() {
  return request('/api/permissions')
}

/* ══════════════ 审计日志（管理员）══════════════ */

/** 登录日志 */
export function fetchLoginLogs(limit = 50) {
  return request(`/api/login-logs?limit=${limit}`)
}

/** 角色变更日志 */
export function fetchRoleChangeLogs(limit = 50) {
  return request(`/api/role-change-logs?limit=${limit}`)
}

/* ══════════════ 首页 / 看板数据 ══════════════ */

/** 设备数量统计 { total, online, offline } */
export function fetchDeviceStats() {
  return request('/api/device/statistics')
}

/** 工单数量统计 { total, pending, inProgress, completed } */
export function fetchOrderStats() {
  return request('/api/order/statistics')
}

/** DMA 分区列表 [{ zoneId, zoneName, zoneCode, adminUserId, zoneRemark }] */
export function fetchDmaZones() {
  return request('/api/dma/list')
}

/**
 * 管网一张图聚合数据：
 * { pipeSegments, deviceReadings, leakPoints, balanceRecords }
 * 首页 KPI / 分区状态 / 实时告警 与 GIS 页共用同一数据源。
 */
export function fetchGisOverview() {
  return request('/api/gis/overview')
}

/** 实时看板快照 { deviceReadings, recentAlarms }（需 C++ 引擎推送，可能为空） */
export function fetchZmqDashboard() {
  return request('/api/zmq/dashboard')
}

/* ══════════════ 抢修工单 ══════════════ */

/**
 * 工单分页查询。
 * 数据权限自动生效：普通用户只返回「指派给自己」的工单（后端 data:order:own）。
 * @param {{page?:number,size?:number,orderStatus?:number,leakLevel?:number,deviceId?:string}} q
 * @returns {Promise<{records:Array,total:number,page:number,size:number}>}
 */
export function fetchOrderPage({ page = 1, size = 20, orderStatus, leakLevel, deviceId } = {}) {
  const qs = [`page=${page}`, `size=${size}`]
  if (orderStatus !== undefined && orderStatus !== null) qs.push(`orderStatus=${orderStatus}`)
  if (leakLevel !== undefined && leakLevel !== null) qs.push(`leakLevel=${leakLevel}`)
  if (deviceId) qs.push(`deviceId=${encodeURIComponent(deviceId)}`)
  return request('/api/order/page?' + qs.join('&'))
}

/** 工单详情（非本人 → 403） */
export function fetchOrderDetail(orderId) {
  return request(`/api/order/${encodeURIComponent(orderId)}`)
}

/**
 * 更新工单状态：1=接单开始处理，2=完工。状态单向不可回退（0→1→2），
 * 非超管只能操作指派给自己的工单。
 *
 * ⚠️ 后端 DTO `RepairOrderStatusUpdateRequest` **只有 orderStatus 一个字段**
 *    （实测 `java-backend/.../dto/request/RepairOrderStatusUpdateRequest.java`），
 *    全后端也没有 finish_remark / finishPhotos 的承载处。所以：
 *    - 不要再传 finishRemark / finishPhotos，会被 Jackson 静默丢弃（接口仍返回 200，假成功）；
 *    - 「处理说明 + 现场照片」的正确落地方式是 **照片接口**（见 uploadOrderPhoto），
 *      说明文字后端暂无处可存，本端只能本地留痕（见 pages/order/finish.vue）。
 *
 * ⚠️ 完工（orderStatus=2）有硬前置：后端 `RepairOrderManageService.updateStatus` 要求
 *    **同时存在 BEFORE(到场照) 与 AFTER(完工照) 各至少一张有效照片**
 *    （hasValidStage：photo_stage 匹配且 quality_status ≠ REJECT、review_status ≠ REJECT），
 *    否则抛 PHOTO_REQUIRED，状态不会变更。所以必须**先传照片再改状态**。
 *
 * @param {string} orderId
 * @param {number|{orderStatus:number}} payload 传数字或 { orderStatus }
 */
export function updateOrderStatus(orderId, payload) {
  const p = typeof payload === 'number' ? { orderStatus: payload } : (payload || {})
  return request(`/api/order/${encodeURIComponent(orderId)}/status`, {
    method: 'PUT',
    data: { orderStatus: p.orderStatus },
  })
}

/* ══════════════ 工单现场照片 ══════════════ */
/*
 * 后端契约（RepairOrderPhotoController，@RequestMapping("/api/order/{orderId}/photos")）：
 *   GET    /api/order/{orderId}/photos                     列出照片元数据（api:order:photo-view）
 *   POST   /api/order/{orderId}/photos                     multipart 上传（api:order:photo-upload）
 *          part: file（JPEG/PNG） · param: stage=BEFORE|AFTER（必填） · capturedAt/latitude/longitude/accuracy 选填
 *   GET    /api/order/{orderId}/photos/{photoId}/content   读取图片字节（api:order:photo-view）
 *   DELETE /api/order/{orderId}/photos/{photoId}           删除（api:order:photo-delete）
 *
 * ⚠️ 后端**故意不暴露静态图片目录**，content 接口走登录 + 工单权限校验且 no-store，
 *    所以照片没有可直接喂 <image> 的 URL —— 必须带 Bearer 换取本地临时路径。
 *
 * ⚠️ 两个体积极限，都在后端且**都没被 spring 配置放宽**：
 *    - Spring 默认 multipart max-file-size = 1MB（application.yml 未配置 multipart）
 *      → 超 1MB 在进入 Controller 之前就被拒，报的是通用上传错误；
 *    - Service 里 MAX_UPLOAD_BYTES = 8MB（`file.getSize() > MAX_UPLOAD_BYTES`）。
 *    实际瓶颈是 **1MB**，故 App 侧必须先压缩（见 shrinkImage）。
 */
const MAX_UPLOAD_BYTES = 1024 * 1024

/** 照片阶段：到场照 / 完工照 */
export const PHOTO_STAGE = { BEFORE: 'BEFORE', AFTER: 'AFTER' }

/** 读本地文件字节数；取不到返回 0（视为"无需压缩"，交给后端判） */
function fileSize(filePath) {
  return new Promise((resolve) => {
    try {
      uni.getFileInfo({
        filePath,
        success: (r) => resolve(r.size || 0),
        fail: () => resolve(0),
      })
    } catch (e) { resolve(0) }
  })
}

/**
 * 压缩到 1MB 以内。手机原图动辄 3~8MB，不压缩必然被 Spring 的 1MB multipart 上限拒掉。
 *
 * 策略：逐轮降质（70 → 55 → 40 → 30），每轮后重新量体积，达标即止。
 * 4 轮后仍超标也返回当前结果 —— 交给后端的 1MB 校验给出明确报错，而不是无限循环。
 *
 * 注意：uni.compressImage 在 App / 微信小程序可用，H5 不支持 —— 不支持时原样返回，
 * 由 chooseImage 的 compressed 兜底。
 *
 * @param {string} filePath 原始临时路径
 * @returns {Promise<string>} 压缩后的临时路径（失败时返回原路径，不阻断流程）
 */
export function shrinkImage(filePath) {
  return (async () => {
    const size = await fileSize(filePath)
    if (!size || size <= MAX_UPLOAD_BYTES) return filePath
    if (typeof uni.compressImage !== 'function') return filePath

    let cur = filePath
    let quality = 70
    for (let i = 0; i < 4; i++) {
      const next = await new Promise((resolve) => {
        uni.compressImage({
          src: cur,
          quality,
          success: (r) => resolve(r.tempFilePath || ''),
          fail: () => resolve(''),
        })
      })
      if (!next) break
      cur = next
      const s = await fileSize(cur)
      if (s && s <= MAX_UPLOAD_BYTES) return cur
      quality = Math.max(30, quality - 15)
    }
    return cur
  })()
}

/**
 * 上传一张现场照片。
 * 自动压缩到 1MB 以内后 POST 到 /api/order/{orderId}/photos。
 *
 * @param {string} orderId 工单 UUID
 * @param {string} stage   'BEFORE'(到场照) | 'AFTER'(完工照)，**必填**，后端只认这两个值
 * @param {string} filePath uni.chooseImage 返回的临时路径
 * @returns {Promise<{photoId:string, orderId:string, photoStage:string, qualityStatus:string}>}
 *          返回的是**元数据**，不含可访问 URL；渲染请用 fetchOrderPhotoLocalPath
 */
export function uploadOrderPhoto(orderId, stage, filePath) {
  return new Promise((resolve, reject) => {
    if (!orderId) return reject(new Error('缺少工单 ID，无法上传照片'))
    if (stage !== PHOTO_STAGE.BEFORE && stage !== PHOTO_STAGE.AFTER) {
      return reject(new Error('照片阶段只能是 BEFORE 或 AFTER'))
    }
    if (!filePath) return reject(new Error('请先选择照片'))

    shrinkImage(filePath).then((compressed) => {
      const token = uni.getStorageSync('access_token')
      uni.uploadFile({
        url: apiBase() + '/api/order/' + encodeURIComponent(orderId) + '/photos',
        filePath: compressed,
        name: 'file',
        // stage 是 @RequestParam 必填；capturedAt 供后端记录拍摄时间
        formData: { stage, capturedAt: new Date().toISOString() },
        header: token ? { Authorization: 'Bearer ' + token } : {},
        success: (res) => {
          absorbNewToken(res.header)
          let body = {}
          try { body = JSON.parse(res.data) } catch (e) { body = {} }
          if (res.statusCode === 200 && body.code === 0) {
            resolve(body.data || {})
            return
          }
          if (res.statusCode === 401) {
            uni.removeStorageSync('access_token')
            reject(new Error('登录已过期，请重新登录'))
            return
          }
          if (res.statusCode === 403) {
            reject(new Error(body.message || '当前账号无上传现场照片的权限'))
            return
          }
          // 413 / MaxUploadSizeExceeded：压缩后仍超限
          if (res.statusCode === 413) {
            reject(new Error('照片体积过大（后端上限 1MB），请重新拍摄或从相册选择较小的图片'))
            return
          }
          reject(new Error(body.message || ('上传失败（' + res.statusCode + '）')))
        },
        fail: (err) => reject(new Error((err && err.errMsg) || '上传失败，请检查网络')),
      })
    }).catch(() => reject(new Error('照片压缩失败，请重新选择')))
  })
}

/**
 * 查工单已上传的现场照片元数据。
 * 后端按 photoStage 区分到场照/完工照，可用于判断是否已满足完工前置条件。
 *
 * @param {string} orderId
 * @returns {Promise<Array<{photoId:string, photoStage:string, photoStageName:string,
 *   qualityStatus:string, reviewStatus:string, width:number, height:number}>>}
 */
export function fetchOrderPhotos(orderId) {
  return request(`/api/order/${encodeURIComponent(orderId)}/photos`)
}

/**
 * 取一张照片的**本地临时路径**，用于 <image> 渲染。
 *
 * 为什么不直接把 URL 给 <image>：content 接口需要 Bearer 鉴权，
 * 而 <image src> 无法携带请求头。故用 uni.downloadFile 带 header 换回本地文件。
 *
 * @param {string} orderId
 * @param {string} photoId
 * @returns {Promise<string>} 本地临时路径（app-plus 下形如 _doc/uniapp_temp_xxx/...jpg）
 */
export function fetchOrderPhotoLocalPath(orderId, photoId) {
  return new Promise((resolve, reject) => {
    const token = uni.getStorageSync('access_token')
    uni.downloadFile({
      url: apiBase() + '/api/order/' + encodeURIComponent(orderId)
           + '/photos/' + encodeURIComponent(photoId) + '/content',
      header: token ? { Authorization: 'Bearer ' + token } : {},
      success: (res) => {
        if (res.statusCode === 200 && res.tempFilePath) resolve(res.tempFilePath)
        else if (res.statusCode === 401) reject(new Error('登录已过期，请重新登录'))
        else reject(new Error('照片读取失败（' + res.statusCode + '）'))
      },
      fail: (err) => reject(new Error((err && err.errMsg) || '照片读取失败')),
    })
  })
}

/* ══════════════ 完工留痕本地缓存 ══════════════ */
/*
 * 后端工单表/照片表都没有"处理说明"的字段，DTO 也不接收 finishRemark，
 * 所以说明文字**无法入库**。这里退而求其次做本机留痕：按 orderId 存本地，
 * 详情页从同一份缓存读回，保证本机演示时"完工留痕"卡片是完整的。
 *
 * ⚠️ 局限必须清楚：换一台手机、或换账号登录，都读不到别人的说明。
 *    真正的多人可见留痕需要后端加字段，属于后端改动范围（本次不改）。
 */
const NOTE_KEY = 'order_finish_note'

/** 读取某工单本机记录的处理说明；无则返回 '' */
export function getLocalFinishNote(orderId) {
  try {
    const all = uni.getStorageSync(NOTE_KEY) || {}
    return (all && all[orderId]) || ''
  } catch (e) { return '' }
}

/** 写入某工单本机记录的处理说明 */
export function setLocalFinishNote(orderId, text) {
  if (!orderId) return
  try {
    const all = uni.getStorageSync(NOTE_KEY) || {}
    if (text) all[orderId] = text
    else delete all[orderId]
    uni.setStorageSync(NOTE_KEY, all)
  } catch (e) { /* ignore */ }
}

/** 指派处理人（管理员）。派单只记录处理人，不改状态，等待工人接单 */
export function assignOrder(orderId, assignUserId) {
  return request(`/api/order/${encodeURIComponent(orderId)}/assign`, {
    method: 'PUT',
    data: { assignUserId },
  })
}

/* ══════════════ 数据中心：DMA 漏损 / 压力调度 ══════════════ */

/**
 * DMA 分区产销差批量统计。
 * ⚠️ 必须带 period，且 StatPeriod 目前只认 'DAY'（TODAY/DAILY 会 500）。
 * @returns {Promise<{totalZones:number, overLimitCount:number, records:Array<{
 *   zoneId:number, zoneName:string, period:string, startTime:string, endTime:string,
 *   totalInflow:number, totalTerminal:number, balanceAmount:number,
 *   balanceRate:number|null, isOverLimit:boolean }>}>}
 *   balanceRate 为 null 表示该分区零进水（无计量数据），非 0。
 */
export function fetchDmaBalance(period = 'DAY') {
  return request(`/api/dma/balance/all?period=${period}`)
}

/**
 * 近 5 分钟实时产销差（与 Web 热力图/明细表同一条 SQL）。
 * records[].balanceRate 为 null 表示当前无完整采样窗口（采集停止或数据过期）。
 * 同时带出 totalInflow/totalTerminal/balanceAmount（近 5 分钟 m³），旧版后端可能缺省。
 */
export function fetchDmaRecent() {
  return request('/api/dma/balance/recent')
}

/**
 * DMA 统计配置：产销差超标阈值与夜间最小流量统计时段。
 * @returns {Promise<{statHourStart:number, statHourEnd:number,
 *   flowRiskThreshold:number, balanceRateThreshold:number, updateTime:string}>}
 */
export function fetchDmaStatConfig() {
  return request('/api/dma/config')
}

/** 全局压力参数 { globalUpper, globalLower, fluctuateTol }（单位 MPa） */
export function fetchPressureGlobal() {
  return request('/api/pressure/global')
}

/** 分区压力参数 [{ zoneId, zoneName, zoneUpper, zoneLower, zoneStatus }] */
export function fetchPressureZones(pageSize = 50) {
  return request(`/api/pressure/zone/list?pageNum=1&pageSize=${pageSize}`)
}

/**
 * 切换分区压力启用状态（**仅管理员**：api:pressure:status-update）。
 * ⚠️ status 走后端 @RequestParam，不是请求体。
 */
export function setPressureZoneStatus(zoneId, status) {
  return request(`/api/pressure/status/${zoneId}?status=${status}`, { method: 'PUT' })
}

/* ══════════════ 注册 ══════════════ */

/**
 * ⛔ 后端**没有**注册接口，本函数已停用。
 *
 * 实测 `AuthController`（@RequestMapping("/api/auth")）只有 6 个端点：
 *   POST /login  POST /refresh  POST /logout  POST /logout-all
 *   GET  /me     POST /change-password
 * 并且 `SecurityConfig` 只放行两个匿名端点：
 *   .requestMatchers("/api/auth/login", "/api/auth/refresh").permitAll()
 *   .anyRequest().authenticated()
 * 即 `POST /api/auth/register` 既不存在，即便存在也会先被 401 拦掉。
 *
 * 项目权限模型本来就是"管理员在「我的 → 用户管理」建号"（api:user:create），
 * 故 App 端注册入口已改为引导语（见 pages/register/register.vue），不走本函数。
 *
 * 保留函数仅为兼容引用，调用会立即失败并给出可读原因 —— 不要在新代码里用它。
 */
export function register() {
  return Promise.reject(new Error('后端未提供注册接口，请联系管理员创建账号'))
}

/** 登录，返回 { token:{accessToken,refreshToken}, user, mustChangePassword } */
export function login(username, password, deviceId = 'app-android-001') {
  return request('/api/auth/login', {
    method: 'POST',
    auth: false,
    data: { username, password, deviceId },
  })
}
