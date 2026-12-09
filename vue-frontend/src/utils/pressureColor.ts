/**
 * 压力 → 颜色的**唯一标定**（2D 一张图 / 3D 大屏共用）。
 *
 * ── 为什么要这个文件 ──────────────────────────────────────────────
 * 这段配色此前在项目里有多份各自独立的拷贝（`components/screen/PipeScene.vue`、
 * `components/gis/OlMapView.vue` …），标定还不一致。旧口径是 `t = press / 1.6`
 * 三档（1.6 来自 `default-config.yml` 的 `global-upper` 管网压力**上限**），
 * 但本管网的实际运行压力只有 **0.38 ~ 0.45 MPa**：
 *   t = 0.38/1.6 = 0.24 ～ 0.45/1.6 = 0.28 → 全部 < 0.33
 *   → 100% 命中最低色档 `#313695` 深蓝。
 * 深蓝压在深色底图上几乎等于隐形，于是"整片管网一个颜色、颜色零信息"，
 * 看起来就像没上色。
 *
 * ── 现在怎么标定 ─────────────────────────────────────────────────
 * 用**运行工况区间**而不是设计上限（上限 1.6 MPa 是安全阀值，不是工作区间）：
 *
 *   0.32 MPa ────────── 0.40 MPa ────────── 0.48 MPa
 *   欠压/偏低              设计工作压力            偏高/超压
 *   蓝 → 青     →         绿        →     黄 →     红
 *
 * 0.40 是本管网的实测中心（业务管段 0.383~0.445），±0.08 覆盖正常运行波动；
 * 越界即落到色带两端：低于 `zone-lower 0.3`（后端欠压报警线）→ 深蓝，
 * 高于 0.48 → 深红。所以"颜色"与"报警口径"是一致的，不是各说各话。
 *
 * ⚠ 换数据集时只改这两个常量即可（真实管网压力普遍 0.3~0.5 也适用）；
 * 别再在页面里各抄一份 —— 这就是当初出现"一片深蓝"的根因。
 */

/** 色标的低端（MPa）：低于此值一律深蓝，对应后端 `zone-lower 0.3` 的欠压区间 */
export const PRESSURE_MIN_MPA = 0.32
/** 色标的高端（MPa）：高于此值一律深红 */
export const PRESSURE_MAX_MPA = 0.48
/** 设计工作压力（MPa），落在色带正中 = 绿 */
export const PRESSURE_DESIGN_MPA = 0.4

/** 五段色带：蓝（欠压）→ 青 → 绿（设计值）→ 黄 → 红（超压） */
const STOPS: Array<[number, number, number]> = [
  [45, 125, 235], // #2D7DEB 蓝
  [0, 196, 199], // #00C4C7 青
  [46, 204, 113], // #2ECC71 绿
  [241, 196, 15], // #F1C40F 黄
  [231, 76, 60], // #E74C3C 红
]

/** 压力归一化到 0~1（区间外的值夹到两端，不会越界） */
export function pressureT(press: number | null | undefined): number {
  if (press == null || !Number.isFinite(press)) return 0.5
  const t = (press - PRESSURE_MIN_MPA) / (PRESSURE_MAX_MPA - PRESSURE_MIN_MPA)
  return Math.min(1, Math.max(0, t))
}

/**
 * 压力 → CSS 颜色字符串（`#RRGGBB`）。
 *
 * 读数缺失（null / NaN）时给中性灰 `#8C8C8C`，而不是当成 0 MPa 压成深蓝 ——
 * "没数据"和"压力极低"是两件事，界面不该混为一谈。
 */
export function pressureColorCss(press: number | null | undefined): string {
  if (press == null || !Number.isFinite(press)) return '#8C8C8C'
  const t = pressureT(press)
  const pos = t * (STOPS.length - 1)
  const i = Math.min(STOPS.length - 2, Math.floor(pos))
  const f = pos - i
  const a = STOPS[i]
  const b = STOPS[i + 1]
  const mix = (x: number, y: number) => Math.round(x + (y - x) * f)
  const hex = (n: number) => n.toString(16).padStart(2, '0')
  return `#${hex(mix(a[0], b[0]))}${hex(mix(a[1], b[1]))}${hex(mix(a[2], b[2]))}`
}

/** 图例用：色带从低到高的取样点，供大屏 / 一张图直接渲染 */
export const PRESSURE_LEGEND = [0, 0.25, 0.5, 0.75, 1].map((t) => {
  const press = PRESSURE_MIN_MPA + t * (PRESSURE_MAX_MPA - PRESSURE_MIN_MPA)
  return { press: Math.round(press * 1000) / 1000, color: pressureColorCss(press) }
})
