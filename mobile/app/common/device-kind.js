/**
 * 设备分类 —— 全 App 的唯一事实源。
 *
 * 库表 `pipe_device.device_type` 只有 4 种取值，与后端 `DeviceType` 枚举一致：
 *   1 = 压力计（MQTT）      —— 只上报压力，**没有流量**
 *   2 = 噪声记录仪（MQTT）  —— 只上报噪声
 *   3 = 电动阀门            —— 目前 0 台，保留分支
 *   4 = 电磁流量计（Modbus）—— 流量 + 压力
 *
 * ⚠️ 为什么必须集中在这里，而不是各自写 if：
 *    设备编号后缀是极容易踩的坑。曾经用「排除 PA / PB」来判压力计，
 *    但同一批次的压力计是 PA~PE 五台 —— PC / PD / PE 被漏判成
 *    「Modbus 电磁流量计」，于是「海曙-压力D」顶着流量计的名字点进
 *    「实时流量压力」，实时流量却显示「不适用」，看着像数据丢了，
 *    实际是型号标错了。
 *    凡是要区分设备类型的地方，一律走本模块；不要新增后缀白名单。
 */

/** deviceType 数字 → 展示信息（名称与后端 /api/device/list 的 deviceTypeName 对齐） */
export const DEV_TYPE = {
  1: { name: '压力计', kind: 'press', unit: 'MPa', field: 'avgPress' },
  2: { name: '噪声记录仪', kind: 'noise', unit: 'dB', field: 'noiseDb' },
  3: { name: '电动阀门', kind: 'valve', unit: '', field: null },
  4: { name: '电磁流量计', kind: 'flow', unit: 'm³/h', field: 'avgFlow' },
}

/** 采集链路名称，用于设备副标题 */
const METER_NAME = {
  flow: 'Modbus 电磁流量计',
  press: 'MQTT 压力计',
  noise: 'MQTT 噪声记录仪',
  valve: '电动阀门',
}

/** 取编号后缀并大写：'XC02-PD' → 'PD' */
export function suffixOf(deviceId) {
  return (String(deviceId == null ? '' : deviceId).split('-').pop() || '').toUpperCase()
}

/**
 * 判定设备类别。
 *
 * 优先用后端下发的数字 `deviceType`；缺失时才回落到编号后缀
 * （`/api/iot/chart-devices` 目前不返回该字段，只有 deviceId / deviceName / zoneId）。
 *
 * @param {object} device 至少含 { deviceId }，可选 { deviceType }
 * @returns {'flow'|'press'|'noise'|'valve'|'unknown'}
 */
export function kindOf(device) {
  const t = Number(device && device.deviceType)
  if (DEV_TYPE[t]) return DEV_TYPE[t].kind

  const suf = suffixOf(device && device.deviceId)
  if (/^P[A-Z]$/.test(suf)) return 'press'          // PA … PE
  if (suf === 'NO' || /^N\d+$/.test(suf)) return 'noise'  // NO / N1 / N2
  if (suf === 'IN' || /^T[A-Z]$/.test(suf)) return 'flow' // IN / TA / TB
  return 'unknown'
}

/**
 * 该设备是否会上报流量。
 *
 * unknown **不武断否定** —— 交给时序数据自己说话
 * （页面上 `points.some(p => p.flowValue != null)` 才是最终判据），
 * 免得将来设备改名后被前端提前判死。
 */
export function hasFlowMeter(device) {
  const k = kindOf(device)
  return k !== 'press' && k !== 'noise' && k !== 'valve'
}

/** 设备类型中文名（设备台账页用） */
export function typeNameOf(device) {
  const t = DEV_TYPE[Number(device && device.deviceType)]
  return t ? t.name : '其它设备'
}

/** 采集链路名称（图表页副标题用） */
export function meterNameOf(device) {
  return METER_NAME[kindOf(device)] || '采集设备'
}
