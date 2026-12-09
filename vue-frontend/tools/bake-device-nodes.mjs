#!/usr/bin/env node
/**
 * 烘焙「设备 → 历史管网节点」映射。
 *
 * 背景：18 台演示设备原本按「分区中心 + 固定偏移」生成逻辑坐标，再吸附到历史
 * 管网最近点。但历史管网（503 段 / 504 节点，来自真实 PipeLine.dxf）在缩放
 * 3.2 倍搬到宁波后跨度只有 1895 × 910 m，且不以演示中心为中心，导致 10 / 18 台
 * 设备的逻辑位置落在管网范围之外，被 clamp 到最近端点（最大偏移 459 m），
 * 多台还会塌到同一条边上。
 *
 * 本脚本改为「设备直接落在管网节点上」：把管网按方位切成鄞州 / 海曙 / 奉化三片，
 * 每片为 IN / TA / TB / PA / PB / NO 挑 6 个空间上尽量分散的节点，输出
 * deviceId → nodeId 的静态映射，供 2D 一张图与 3D 大屏共用（保证两处落点一致）。
 *
 * 用法：node tools/bake-device-nodes.mjs
 * 输出：public/models/3dtiles/device_nodes.json
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const publicDir = join(here, '..', 'public', 'models', '3dtiles')
const SRC = join(publicDir, 'pipes_web.json')
const OUT = join(publicDir, 'device_nodes.json')

/** 与 src/utils/geo.ts 保持一致的坐标变换参数（改一处必须同步改另一处） */
const DEMO_CENTER = [121.5504, 29.8746]
const ANCHOR = [116.397428, 39.90923]
const SCALE = 3.2
const METERS_PER_DEG_LAT = 110850
const metersPerDegLng = (lat) => 111320 * Math.cos((lat * Math.PI) / 180)

/** 每片的最小设备间距（米）：太近会让地图标注叠在一起 */
const MIN_SEP = 70
/**
 * 相对 IN 的最大**树上**距离（米）。
 *
 * 用树上距离而不是直线距离来约束：管网是树，欧氏空间上挨着的两个节点
 * 在树上可能绕很远。早期版本按直线距离选点，挑出过 1744 m / 40 跳的管段，
 * 一条支管横穿整个管网，视觉上完全不像一条 DMA 支管。
 */
const TREE_R = 330
/** PB / NO 相对 TA / TB 的最大树上距离（米），保证末梢表挂在各自分支上 */
const TREE_R_LEAF = 200

/** 分区 → 设备前缀 / 名称 / 选点锚点（相对演示中心的米，东正北正） */
const ZONES = [
  { zoneId: 1, prefix: 'DC01', label: '鄞州', anchor: [700, 0] },
  { zoneId: 2, prefix: 'XC02', label: '海曙', anchor: [-700, 0] },
  { zoneId: 3, prefix: 'NC03', label: '奉化', anchor: [0, -380] },
]
const SUFFIXES = ['IN', 'TA', 'TB', 'PA', 'PB', 'NO']

const json = JSON.parse(readFileSync(SRC, 'utf8'))

/** 原始经纬度 → 相对演示中心的平面米坐标（东, 北） */
function toMeters(lng, lat) {
  const eastM = (lng - ANCHOR[0]) * metersPerDegLng(ANCHOR[1]) * SCALE
  const northM = (lat - ANCHOR[1]) * METERS_PER_DEG_LAT * SCALE
  return [eastM, northM]
}

const coord = new Map()
for (const n of json.nodes) coord.set(n.id, toMeters(n.lng, n.lat))

const coordKey = new Map()
for (const n of json.nodes) coordKey.set(`${n.lng.toFixed(9)},${n.lat.toFixed(9)}`, n.id)

const adj = new Map()
for (const id of coord.keys()) adj.set(id, new Set())
for (const run of json.runs ?? []) {
  for (const poly of run.segs ?? []) {
    for (let i = 0; i < poly.length - 1; i++) {
      const a = coordKey.get(`${poly[i][0].toFixed(9)},${poly[i][1].toFixed(9)}`)
      const b = coordKey.get(`${poly[i + 1][0].toFixed(9)},${poly[i + 1][1].toFixed(9)}`)
      if (a === undefined || b === undefined || a === b) continue
      adj.get(a).add(b)
      adj.get(b).add(a)
    }
  }
}

const dist = (a, b) => {
  const pa = coord.get(a)
  const pb = coord.get(b)
  return Math.hypot(pa[0] - pb[0], pa[1] - pb[1])
}

// ---- 把树挂到根上，供 LCA 路径查询 ----
const allIds = [...coord.keys()]
const parent = new Map()
const depth = new Map()
{
  const root = allIds[0]
  parent.set(root, root)
  depth.set(root, 0)
  const queue = [root]
  while (queue.length) {
    const cur = queue.shift()
    for (const nb of adj.get(cur)) {
      if (parent.has(nb)) continue
      parent.set(nb, cur)
      depth.set(nb, depth.get(cur) + 1)
      queue.push(nb)
    }
  }
}

/** 树上唯一路径（节点 id 序列，含两端） */
function pathBetween(a, b) {
  const up = []
  const down = []
  let x = a
  let y = b
  while (depth.get(x) > depth.get(y)) { up.push(x); x = parent.get(x) }
  while (depth.get(y) > depth.get(x)) { down.push(y); y = parent.get(y) }
  while (x !== y) {
    up.push(x); x = parent.get(x)
    down.push(y); y = parent.get(y)
  }
  up.push(x)
  return up.concat(down.reverse())
}

/** 从 source 出发，沿树到各节点的累积长度（米） */
function treeDistFrom(source) {
  const acc = new Map([[source, 0]])
  const stack = [source]
  while (stack.length) {
    const cur = stack.pop()
    for (const nb of adj.get(cur)) {
      if (acc.has(nb)) continue
      acc.set(nb, acc.get(cur) + dist(cur, nb))
      stack.push(nb)
    }
  }
  return acc
}

/** 树上路径的累积长度（米） */
function treeLen(a, b) {
  const p = pathBetween(a, b)
  let len = 0
  for (let i = 0; i < p.length - 1; i++) len += dist(p[i], p[i + 1])
  return len
}

// ---- 按方位把节点切成三片（互斥） ----
function zoneOfNode(id) {
  const [e, n] = coord.get(id)
  if (n < -100) return 3
  if (e > 100) return 1
  return 2
}

const zonePool = new Map([[1, []], [2, []], [3, []]])
for (const id of allIds) zonePool.get(zoneOfNode(id)).push(id)

const used = new Set()
const assignment = {}
const report = []

/** 在给定约束下为一片管网选 6 个节点；选不出来返回 null */
function selectZone(pool, anchor, treeR, leafR, minSep) {
  const dAnchor = (id) => Math.hypot(coord.get(id)[0] - anchor[0], coord.get(id)[1] - anchor[1])

  // IN：离本片锚点最近的节点（相当于这片管网的入口）
  const IN = pool.reduce((best, id) => (dAnchor(id) < dAnchor(best) ? id : best), pool[0])
  const chosen = [IN]

  // 候选 = 树上离 IN 不超过 treeR 的节点，保证本片不会沿着树摊到别的片去
  const tFromIN = treeDistFrom(IN)
  const candidates = pool.filter((id) => id !== IN && tFromIN.has(id) && tFromIN.get(id) <= treeR)
  if (candidates.length < 5) return null

  const free = () => candidates.filter((id) => !chosen.includes(id))
  const minSepTo = (id) => Math.min(...chosen.map((c) => dist(id, c)))

  /** 挑一个「离已选集合空间上尽量远」的节点 */
  const pickFarthest = () => {
    let best = null
    let bestScore = -1
    for (const id of free()) {
      const score = minSepTo(id)
      if (score > bestScore) { bestScore = score; best = id }
    }
    return best
  }

  for (let i = 0; i < 3; i++) {
    const id = pickFarthest()
    if (id === null) return null
    chosen.push(id)
  }

  /**
   * PB / NO 要「贴着」TA / TB 挂在各自分支上（对应业务拓扑 TA-PB / TB-NO），
   * 所以限制在 TA / TB 的 TREE_R_LEAF 邻域内，同时满足最小间距。
   */
  const pickNear = (anchorNode) => {
    const tFromAnchor = treeDistFrom(anchorNode)
    let best = null
    let bestD = Infinity
    for (const id of free()) {
      const td = tFromAnchor.get(id)
      if (td === undefined || td > leafR) continue
      if (minSepTo(id) < minSep) continue
      if (td < bestD) { bestD = td; best = id }
    }
    return best
  }

  const PB = pickNear(chosen[1])
  if (PB === null) return null
  chosen.push(PB)
  const NO = pickNear(chosen[2])
  if (NO === null) return null
  chosen.push(NO)

  return { IN, TA: chosen[1], TB: chosen[2], PA: chosen[3], PB, NO }
}

/**
 * 仪表节点（N1 / N2 / PC / PD / PE）—— 与管网节点分开处理。
 *
 * <h3>为什么不能按真实位置画</h3>
 * 这 5 台是**装在已有管段上、或与已有节点同一座阀门井里**的仪表，
 * 与宿主的真实距离只有 10~15 m（`GeoCoordinateResolver` 里那点偏移是为了
 * 避免标记完全重合）。而 `MIN_SEP = 70 m` 这条约束本来就是为了防止标注叠在一起 ——
 * 直接按真实坐标画，地图上必然糊成一团。
 *
 * <h3>所以按同样的「代表节点」思路选</h3>
 * 与另外 18 台一致：挑一个历史管网节点代表它的位置，
 * 约束是「尽量贴着宿主所在的分支」+「满足最小间距」。
 * 两者冲突时**优先保证分得开**（图上分不开比位置略偏更糟）。
 *
 * <h3>必须落在「业务管段覆盖的节点」上（硬约束）</h3>
 * 业务管段只画 5 条：IN-TA / IN-TB / IN-PA / TA-PB / TB-NO。
 * 仪表如果落在别的分支上，**彩色业务管线不会经过它** —— 图上就成一个孤立点。
 * 早期版本把这条做成软约束（罚分 500），结果被「最小间距」罚分（最高 70000）
 * 压过去，15 台仪表里有 10 台跑到线外去了。所以这里改成**硬过滤**：
 * 只在 `allowed` 里挑，实在挑不出来才放宽。
 *
 * @param free     可用节点（已排除 used）
 * @param hostNode 宿主的节点 id（IN / TA / TB / NO）
 * @param allowed  允许的节点集合（业务管段覆盖的节点）；null 表示不限
 * @param targetTreeDist 期望的树上距离（米）；null 表示「离宿主越近越好」
 * @param chosenAll 已占用的全部节点，用于算间距
 */
function pickInstrument(free, hostNode, { allowed, targetTreeDist, chosenAll, treeR }) {
  const tFromHost = treeDistFrom(hostNode)
  let best = null
  let bestScore = Infinity
  for (const id of free) {
    if (allowed && !allowed.has(id)) continue         // ★ 硬约束：必须在线内
    const td = tFromHost.get(id)
    if (td === undefined) continue                    // 与宿主不在同一棵树上
    if (treeR !== undefined && td > treeR) continue

    const sep = Math.min(...chosenAll.map((c) => dist(id, c)))
    // 不满足最小间距的排到后面；差得越多罚得越重
    const penalty = sep < MIN_SEP ? (MIN_SEP - sep) * 1000 : 0
    const distScore = targetTreeDist === null ? td : Math.abs(td - targetTreeDist)

    const score = penalty + distScore
    if (score < bestScore) { bestScore = score; best = id }
  }
  return best
}

/** 业务管段（决定图上哪些节点会被彩色管线经过） */
const BUSINESS_SEGMENTS = [['IN', 'TA'], ['IN', 'TB'], ['IN', 'PA'], ['TA', 'PB'], ['TB', 'NO']]

/** 仪表后缀 → 选点策略（宿主在 selectZone 的结果里取） */
const INSTRUMENT_SPECS = [
  // 相关仪对：物理上在主管段 IN→TA 上，靠两端各内缩 10 m
  { suf: 'N1', host: 'IN', path: ['IN', 'TA'], at: 0.33 },
  { suf: 'N2', host: 'TA', path: ['IN', 'TA'], at: 0.67 },
  // 追加压力计：与 TA / TB / NO 同一座阀门井
  { suf: 'PC', host: 'TA', path: null, at: null },
  { suf: 'PD', host: 'TB', path: null, at: null },
  { suf: 'PE', host: 'NO', path: null, at: null },
]

for (const zone of ZONES) {
  const { zoneId, prefix, label, anchor } = zone
  const pool = zonePool.get(zoneId).filter((id) => !used.has(id))
  if (pool.length < SUFFIXES.length) throw new Error(`分区 ${zoneId} 可用节点不足: ${pool.length}`)

  // 约束太紧时逐步放宽：先放树上半径，再放末梢半径，最后降最小间距
  let map = null
  let applied = null
  outer:
  for (const treeR of [TREE_R, TREE_R * 1.4, TREE_R * 1.9, TREE_R * 2.5]) {
    for (const leafR of [TREE_R_LEAF, TREE_R_LEAF * 1.5, TREE_R_LEAF * 2.2]) {
      for (const minSep of [MIN_SEP, 55, 40]) {
        const picked = selectZone(pool, anchor, treeR, leafR, minSep)
        if (picked) { map = picked; applied = { treeR, leafR, minSep }; break outer }
      }
    }
  }
  if (!map) throw new Error(`分区 ${zoneId} 放宽全部约束后仍选不出 6 个节点`)
  zone.applied = applied

  for (const suf of SUFFIXES) {
    used.add(map[suf])
    assignment[`${prefix}-${suf}`] = map[suf]
  }

  // ── 追加 5 台仪表 ──────────────────────────────────────────
  // 必须在 6 个管网节点**全部选定之后**再做：这些选点是确定性的，
  // 只要池子里还有空位，原有 18 台的位置就完全不变（改这里不会动到老图）。
  const chosenAll = SUFFIXES.map((suf) => map[suf])

  // 业务管段覆盖的节点集合 —— 仪表只能落在这里面，否则图上是个孤立点
  const coveredNodes = new Set()
  for (const [from, to] of BUSINESS_SEGMENTS) {
    for (const id of pathBetween(map[from], map[to])) coveredNodes.add(id)
  }

  const instrumentApplied = {}
  for (const spec of INSTRUMENT_SPECS) {
    const hostNode = map[spec.host]
    const specPath = spec.path
      ? pathBetween(map[spec.path[0]], map[spec.path[1]])
      : null
    // N1/N2 物理上就在 IN→TA 这条管段上，进一步收窄到该路径
    const allowed = specPath ? new Set(specPath) : coveredNodes
    let targetTreeDist = null
    if (specPath && spec.at !== null) {
      let total = 0
      for (let i = 0; i < specPath.length - 1; i++) total += dist(specPath[i], specPath[i + 1])
      targetTreeDist = total * spec.at
    }

    let picked = null
    let applied = null
    // 逐步放宽：先收紧树上半径；实在不行才放开「必须在线内」这条硬约束
    for (const treeR of [TREE_R_LEAF, TREE_R_LEAF * 1.6, TREE_R_LEAF * 2.4, TREE_R * 1.5, Infinity]) {
      const free = zonePool.get(zoneId).filter((id) => !used.has(id) && !chosenAll.includes(id))
      picked = pickInstrument(free, hostNode, {
        allowed, targetTreeDist, chosenAll, treeR,
      })
      if (picked !== null) { applied = { treeR: Math.round(treeR) }; break }
    }
    if (picked === null) {
      // 最后兜底：放开硬约束，至少保证能选出点来（会在报告里标出来）
      const free = zonePool.get(zoneId).filter((id) => !used.has(id) && !chosenAll.includes(id))
      picked = pickInstrument(free, hostNode, { allowed: null, targetTreeDist, chosenAll })
      applied = { relaxed: 'off-pipe' }
    }
    if (picked === null) {
      throw new Error(`分区 ${zoneId} 选不出仪表节点 ${spec.suf}（可用节点耗尽）`)
    }
    used.add(picked)
    chosenAll.push(picked)
    assignment[`${prefix}-${spec.suf}`] = picked
    instrumentApplied[spec.suf] = { id: picked, ...applied }
  }

  const nodes = SUFFIXES.map((suf) => ({ suf, id: map[suf], xy: coord.get(map[suf]) }))
  let minPair = Infinity
  for (let i = 0; i < nodes.length; i++) {
    for (let k = i + 1; k < nodes.length; k++) {
      minPair = Math.min(minPair, dist(nodes[i].id, nodes[k].id))
    }
  }

  const segs = [
    ['IN', 'TA'], ['IN', 'TB'], ['IN', 'PA'], ['TA', 'PB'], ['TB', 'NO'],
  ].map(([from, to]) => {
    const p = pathBetween(map[from], map[to])
    let len = 0
    for (let i = 0; i < p.length - 1; i++) len += dist(p[i], p[i + 1])
    return { from, to, hops: p.length - 1, lengthM: Math.round(len) }
  })

  const instruments = INSTRUMENT_SPECS.map((spec) => ({
    suf: spec.suf,
    host: spec.host,
    id: assignment[`${prefix}-${spec.suf}`],
    xy: coord.get(assignment[`${prefix}-${spec.suf}`]),
  }))
  report.push({
    zoneId, label, prefix, nodes, minPair: Math.round(minPair), segs, applied, instruments,
  })
}

// ---- 输出 ----
const out = {
  note: '由 tools/bake-device-nodes.mjs 生成：把 33 台演示设备挂到历史管网节点上。'
    + '前 18 台是管网节点（IN/TA/TB/PA/PB/NO），后 15 台是仪表'
    + '（N1/N2 声学相关仪对、PC/PD/PE 追加压力计），仪表按「贴近宿主分支 + 满足最小间距」选点。'
    + '改选点规则后请重跑脚本。',
  source: '/models/3dtiles/pipes_web.json',
  zones: ZONES.map((z) => ({ zoneId: z.zoneId, prefix: z.prefix, label: z.label, anchorM: z.anchor })),
  devices: assignment,
}
writeFileSync(OUT, `${JSON.stringify(out, null, 2)}\n`, 'utf8')

console.log(`已写出 ${OUT}\n`)
for (const r of report) {
  const a = r.applied
  console.log(`分区 ${r.zoneId} ${r.label} (${r.prefix})  树上半径 ${a.treeR.toFixed(0)} m / 末梢半径 ${a.leafR.toFixed(0)} m / 最小间距 ${a.minSep} m  实际两两最小间距 ${r.minPair} m`)
  for (const n of r.nodes) {
    console.log(`   ${r.prefix}-${n.suf.padEnd(2)}  节点 ${String(n.id).padStart(3)}   (东 ${n.xy[0].toFixed(0).padStart(5)}, 北 ${n.xy[1].toFixed(0).padStart(5)})`)
  }
  for (const s of r.segs) {
    console.log(`   管段 ${s.from}-${s.to}: ${s.hops} 跳 / ${s.lengthM} m`)
  }
  console.log('   ── 仪表（贴近宿主分支 + 满足最小间距）──')
  for (const n of r.instruments) {
    const d = dist(n.id, assignment[`${r.prefix}-${n.host}`])
    console.log(`   ${r.prefix}-${n.suf.padEnd(2)}  节点 ${String(n.id).padStart(3)}`
      + `   宿主 ${n.host.padEnd(2)} 距 ${d.toFixed(0).padStart(4)} m`
      + `   (东 ${n.xy[0].toFixed(0).padStart(5)}, 北 ${n.xy[1].toFixed(0).padStart(5)})`)
  }
  console.log('')
}
