<script setup lang="ts">
/**
 * 数字孪生大屏的三维场景层。
 *
 * 职责（**纯只读展示，不参与任何业务计算**）：
 *  1. 历史管网（离线烘焙 503 段 / 504 节点，来自真实 `PipeLine.dxf` + `PipePoint.csv`）
 *     以 3D Tiles 形式整体放大后落到宁波，埋深 -15m —— 它是本页的**管网本体**。
 *
 *  2. 业务管段（`/api/gis/overview` 返回的 15 段）**沿历史管网走线**绘制：
 *     两端设备都挂在历史管网节点上（映射见 `public/models/3dtiles/device_nodes.json`，
 *     由 `tools/bake-device-nodes.mjs` 烘焙），而历史管网是一棵树、路径唯一，
 *     所以每条管段都能精确地贴着真实管道画出来，而不是两点之间的直线。
 *
 *  3. 天地图底图（NASG 天地图，在合规白名单内）。未配置 VITE_TIANDITU_KEY 时
 *     不加载任何影像，降级为深色地面 —— 绝不会去请求 Bing / OSM 等非合规瓦片。
 *  4. 地面透明度：把地面（球面 + 影像层）整体调透，露出埋在地下的管网。
 *     调到 0 时地面完全消失，只剩彩色管网悬在深色背景上。
 *  5. 叠加 waternet 的业务要素：设备点位（按压力着色）、声波漏点误差圆。
 *     设备是**装在管道上的传感器**（压力计/噪声仪/阀门/流量计），每台设备
 *     都落在历史管网的某个节点上，并随管道一起埋在地下 15m ——
 *     需要调透地面才看得见。
 *
 * 关于「管道在地底下」：管段高程统一取 -15m，整片管网位于椭球面以下 15m，
 * 不是贴在地表面的装饰线。
 */
import { onMounted, onUnmounted, ref, watch } from 'vue'
import * as Cesium from 'cesium'
import 'cesium/Build/Cesium/Widgets/widgets.css'
import type { DeviceResponse } from '@/types/device'
import type { BurstSimulateResponse } from '@/types/emergency'
import type { GisPipeSegment, LeakPoint } from '@/types/gis'
import type { BaseMapKind } from '@/types/pipe'
import type { DeviceReading } from '@/types/zmq'
import { isReadingStale, allReadingsStale } from '@/utils/freshness'
import { pressureColorCss } from '@/utils/pressureColor'
import {
  DEFAULT_MAP_CENTER,
  OLD_PIPE_ANCHOR,
  PIPE_NET_SCALE,
  resolveDeviceCoordinate,
  transformOldPipeCoord,
} from '@/utils/geo'
import {
  deviceRoute,
  loadDeviceNodes,
  loadPipeGraph,
  nearestNode,
  resolveDevicePlacement,
  resolveSegmentEnds,
} from '@/utils/pipeGraph'

const props = withDefaults(
  defineProps<{
    /** 地面不透明度 0~1。1=实体地面，0=地面完全消失 */
    groundAlpha?: number
    devices?: DeviceResponse[]
    telemetry?: DeviceReading[]
    leakPoints?: LeakPoint[]
    /** 业务管段（/api/gis/overview 的 pipeSegments），沿历史管网走线绘制 */
    pipeSegments?: GisPipeSegment[]
    /**
     * 爆管推演结果（/api/emergency/active 的 simulation）。
     * 有值时叠加应急管段图层，并把业务管段压暗成背景。
     */
    emergency?: BurstSimulateResponse | null
    /** 底图类型：img 影像 / vec 矢量（看城市建筑）/ grid 程序化网格 */
    baseMap?: BaseMapKind
    showDevices?: boolean
    showLeaks?: boolean
    showPipes?: boolean
    /** 是否自动巡航（缓慢环绕） */
    autoRotate?: boolean
    /** 管道埋深（米，负值表示椭球面以下） */
    pipeDepthM?: number
    /**
     * 管段接口是否请求失败（后端未启动 / 网络异常）。
     * 用于把"后端挂了取不到"和"接口通了但库里确实没数据"两种情况区分开，
     * 否则两者都会显示成"暂未取到管段数据"，排查时容易被误导。
     */
    pipeLoadFailed?: boolean
  }>(),
  {
    groundAlpha: 1,
    devices: () => [],
    telemetry: () => [],
    leakPoints: () => [],
    pipeSegments: () => [],
    emergency: null,
    baseMap: 'img',
    showDevices: true,
    showLeaks: true,
    showPipes: true,
    autoRotate: false,
    pipeDepthM: -15,
    pipeLoadFailed: false,
  },
)

const emit = defineEmits<{
  (e: 'status', payload: { level: 'info' | 'ok' | 'error'; text: string }): void
  /** 历史管网规模（加载完成后报给父组件，用于场景条 / 图例文案） */
  (e: 'network', payload: { segments: number; nodes: number }): void
}>()

const containerRef = ref<HTMLDivElement | null>(null)

let viewer: Cesium.Viewer | null = null
let rotateTimer: ReturnType<typeof setInterval> | null = null

/** 漏点标注层（每次数据变化整体重建 —— 数量少、且不带高频读数） */
let leakEntities: Cesium.Entity[] = []
/**
 * 设备点位槽位：deviceId → 三个实体（地面标记 / 立管 / 管点锚点）。
 *
 * 与 pipeSlots 同一套思路：读数每几秒推一次，若整层删了重建，Cesium 的异步几何
 * 会让点位周期性闪烁；这里只在落点变化时重建实体，其余情况只更新颜色与读数文字。
 */
const deviceSlots = new globalThis.Map<string, {
  marker: Cesium.Entity
  stem: Cesium.Entity
  anchor: Cesium.Entity
  posKey: string
}>()
/**
 * 业务管段实体槽位：pipeId → { entity, geomKey }。
 *
 * **复用**而不是"每次清空重建"：Cesium 实体几何是异步批处理生成的，
 * 遥测每推送一次就 remove+add 一遍，管线会周期性闪一下（详见 rebuildPipeOverlay）。
 * geomKey 记录生成该实体时的走线指纹，指纹不变就只换材质颜色。
 */
const pipeSlots = new globalThis.Map<string, { entity: Cesium.Entity; geomKey: string }>()
/**
 * 业务管段编号 → 实际绘制走线（pipeId → [经度, 纬度][]）。
 *
 * 每次 `rebuildPipeOverlay()` 重建：走线由两端设备在历史管网树上的唯一路径算出来，
 * 算完就丢会导致「预警面板点一条管段」时没法把相机飞过去 —— 光有 pipeId 没有几何。
 * 存下来后 focusSegment() 直接复用**已经画在场景里的那条线**，不重复算路径。
 */
const segmentLines = new globalThis.Map<string, [number, number][]>()
/** 应急管段（爆管推演结果，同样沿历史管网走线） */
let emergencyEntities: Cesium.Entity[] = []
/** 离线历史管网（503 段，放大后落到宁波） */
let tileset: Cesium.Cesium3DTileset | null = null

const TD_KEY = (import.meta.env.VITE_TIANDITU_KEY ?? '').trim()

/**
 * 漏点误差圆贴地绘制的高度（略抬 0.5m 避免与球面 z-fighting）。
 * 漏点是"声波定位结果"，语义上属于地面测点，所以不跟着埋到地下。
 */
const OVERLAY_HEIGHT = 0

/**
 * 传感器标记的离地高度（米）。
 *
 * 为什么标记不放在管道中心线上：管道本身有 1~2 m 管径，把标记放在中心线上会被
 * 埋进管体里、被深度测试剔掉（实测就是完全看不见）。所以标记抬到地面之上，
 * 再用一根立管连回管点 —— 既保证读数任何视角都能看到，
 * 又能一眼看清这台传感器接在哪根管子上。
 */
const DEVICE_MARKER_HEIGHT = 2

Cesium.Ion.defaultAccessToken = '' // 不使用任何 Cesium Ion 资源，避免引入非合规底图

/** 天地图 WMTS 地址模板（{s} 由 Cesium 按 subdomains 替换） */
const TD_BASE = 'https://t{s}.tianditu.gov.cn'
function tdUrl(layer: string) {
  return (
    `${TD_BASE}/${layer}_w/wmts?service=wmts&request=GetTile&version=1.0.0` +
    `&LAYER=${layer}&tileMatrixSet=w&TileMatrix={TileMatrix}&TileRow={TileRow}` +
    `&TileCol={TileCol}&style=default&format=tiles&tk=${TD_KEY}`
  )
}

function tdImagery(layer: 'img' | 'cia' | 'vec' | 'cva') {
  return new Cesium.WebMapTileServiceImageryProvider({
    url: tdUrl(layer),
    layer,
    style: 'default',
    format: 'tiles',
    tileMatrixSetID: 'w',
    subdomains: ['0', '1', '2', '3', '4', '5', '6', '7'],
    maximumLevel: 18,
  })
}

/**
 * 没配 key / 用户主动选"网格"时的兜底底图：程序化经纬网格。
 *
 * 为什么不是"就留一块纯黑"：那样地面不透明时整个场景是一片死黑，
 * 看起来像"地图没加载出来"，也没法判断管网落在哪。网格提供空间参照，
 * 且完全离线、零合规风险。
 */
function gridImagery() {
  return new Cesium.GridImageryProvider({
    cells: 6,
    color: Cesium.Color.fromCssColorString('#2E6FA8'),
    glowColor: Cesium.Color.fromCssColorString('#0B1A2B').withAlpha(0.35),
    glowWidth: 3,
    backgroundColor: Cesium.Color.fromCssColorString('#07182B'),
  })
}

/**
 * 压力 → 颜色。**标定统一收在 `utils/pressureColor.ts`**：2D 一张图（OlMapView）
 * 与 3D 大屏共用同一套色带，不再各自抄一份。
 *
 * 改之前这里（以及 2D 那份）都是 `t = press / 1.6` 三档，而本数据集压力只在
 * 0.18~0.55 MPa —— t 全落在 0.11~0.34，整片管网只有最低色档 `#313695` 深蓝，
 * 深蓝压在深色底图上等于隐形，看起来就是"一片深蓝、颜色没信息"。
 */
function pressureColor(press: number | null | undefined): Cesium.Color {
  return Cesium.Color.fromCssColorString(pressureColorCss(press))
}

function deviceBaseColor(type: number): Cesium.Color {
  const map: Record<number, string> = { 1: '#1677ff', 2: '#722ed1', 3: '#fa8c16', 4: '#52c41a' }
  return Cesium.Color.fromCssColorString(map[type] ?? '#8c8c8c')
}

// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// 历史管网：离线烘焙数据集（503 段 / 504 管点），放大并搬到宁波演示区
//
// 这份数据来自真实 DXF 图纸，形状远比数据库里那 15 段合成拓扑真实。
// 它烘培在北京（见 geo.ts 的 OLD_PIPE_ANCHOR），跨度约 596m × 287m，
// 通过 tileset.modelMatrix 整体放大 PIPE_NET_SCALE 倍后落到宁波中心。
// ---------------------------------------------------------------------------

/** 离线 3D Tiles 描述文件（管道几何本体） */
const OLD_PIPE_TILESET_URL = '/models/3dtiles/tileset_color.json'
/** 离线管点 / 管线 JSON（相机定位用；管点同时供 utils/pipeGraph 建图） */
const OLD_PIPE_WEB_URL = '/models/3dtiles/pipes_web.json'

/** 离线管网的管点（已换算到宁波经纬度，用于包围盒 / 规模统计） */
let pipeNodes: [number, number][] = []
/** 离线管网规模统计，用于界面文案 */
let pipeStats = { segments: 0, nodes: 0 }

/**
 * 加载离线管点并换算到宁波（供相机定位），随后把**管网图**与
 * **设备 → 节点映射**也拉起来 —— 设备落点与管段走线都依赖这两份数据。
 * 与 2D 一张图共用 `utils/pipeGraph`，保证两处落点、走线完全一致。
 */
async function loadPipeNodes() {
  try {
    const res = await fetch(OLD_PIPE_WEB_URL)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const json = (await res.json()) as {
      nodes?: { lng: number; lat: number }[]
      stats?: { segments?: number; nodes?: number }
    }
    pipeNodes = (json.nodes ?? [])
      .filter((n) => Number.isFinite(n?.lng) && Number.isFinite(n?.lat))
      .map((n) => transformOldPipeCoord(n.lng, n.lat))
    pipeStats = {
      segments: json.stats?.segments ?? 0,
      nodes: json.stats?.nodes ?? pipeNodes.length,
    }
    emit('network', { segments: pipeStats.segments, nodes: pipeStats.nodes })
  } catch (err) {
    console.warn('[PipeScene] 离线管点加载失败，设备将回退到分区推算落点', err)
    pipeNodes = []
    pipeStats = { segments: 0, nodes: 0 }
    emit('network', { segments: 0, nodes: 0 })
  }
  await Promise.all([loadPipeGraph(), loadDeviceNodes()])
}

/**
 * 把离线管网放大并搬到宁波。
 *
 * tileset 自带的 `root.transform` 已经是 ENU(北京锚点)，所以在它左边再乘一个修正矩阵：
 *   modelMatrix = ENU(宁波) × T(0, 0, depth×(1−S)) × Scale(S) × ENU(北京锚点)⁻¹
 *
 * z 向那个平移用来抵消缩放对埋深的影响：原始几何中心线在 z = depth，
 * 放大 S 倍后变成 depth×S，再平移 depth×(1−S) 正好把它拉回 depth。
 */
async function loadPipeNetwork() {
  if (!viewer) return
  if (tileset) {
    viewer.scene.primitives.remove(tileset)
    tileset = null
  }
  const S = PIPE_NET_SCALE
  const depth = props.pipeDepthM
  try {
    const t = await Cesium.Cesium3DTileset.fromUrl(OLD_PIPE_TILESET_URL)
    const anchorENU = Cesium.Transforms.eastNorthUpToFixedFrame(
      Cesium.Cartesian3.fromDegrees(OLD_PIPE_ANCHOR[0], OLD_PIPE_ANCHOR[1], 0),
    )
    const ningboENU = Cesium.Transforms.eastNorthUpToFixedFrame(
      Cesium.Cartesian3.fromDegrees(DEFAULT_MAP_CENTER[0], DEFAULT_MAP_CENTER[1], 0),
    )
    const scaleM = Cesium.Matrix4.fromScale(new Cesium.Cartesian3(S, S, S))
    const liftM = Cesium.Matrix4.fromTranslation(new Cesium.Cartesian3(0, 0, depth * (1 - S)))
    const inner = Cesium.Matrix4.multiply(
      ningboENU,
      Cesium.Matrix4.multiply(liftM, scaleM, new Cesium.Matrix4()),
      new Cesium.Matrix4(),
    )
    t.modelMatrix = Cesium.Matrix4.multiply(
      inner,
      Cesium.Matrix4.inverse(anchorENU, new Cesium.Matrix4()),
      new Cesium.Matrix4(),
    )
    t.show = props.showPipes
    viewer.scene.primitives.add(t)
    tileset = t
  } catch (err) {
    console.error('[PipeScene] 历史管网加载失败', err)
    emit('status', {
      level: 'error',
      text: `历史管网加载失败：${(err as Error)?.message ?? err}`,
    })
  }
}

/** 历史管网包围球：用于相机定位与"重置视角" */
function computePipeBounds(): { center: Cesium.Cartesian3; radius: number } | null {
  if (!pipeNodes.length) return null

  let minLng = Number.POSITIVE_INFINITY
  let maxLng = Number.NEGATIVE_INFINITY
  let minLat = Number.POSITIVE_INFINITY
  let maxLat = Number.NEGATIVE_INFINITY
  for (const [lng, lat] of pipeNodes) {
    minLng = Math.min(minLng, lng)
    maxLng = Math.max(maxLng, lng)
    minLat = Math.min(minLat, lat)
    maxLat = Math.max(maxLat, lat)
  }

  const center = Cesium.Cartesian3.fromDegrees((minLng + maxLng) / 2, (minLat + maxLat) / 2, 0)
  const corners = [
    Cesium.Cartesian3.fromDegrees(minLng, minLat, 0),
    Cesium.Cartesian3.fromDegrees(maxLng, minLat, 0),
    Cesium.Cartesian3.fromDegrees(minLng, maxLat, 0),
    Cesium.Cartesian3.fromDegrees(maxLng, maxLat, 0),
  ]
  const radius = Math.max(...corners.map((c) => Cesium.Cartesian3.distance(center, c)))
  return { center, radius }
}

// ---------------------------------------------------------------------------
// 设备落点：直接落到它在 pipe_topology 里的真实管点上
// ---------------------------------------------------------------------------

/** 应用地面透明度：球面 + 影像层一起调，0 时彻底关掉球体 */
function applyGroundAlpha(a: number) {
  if (!viewer) return
  const globe = viewer.scene.globe
  const base = Cesium.Color.fromCssColorString('#0B1A2B')

  if (a <= 0.02) {
    // 地面完全消失：球体关掉，管道直接悬在深色背景上
    globe.show = false
    viewer.scene.backgroundColor = Cesium.Color.fromCssColorString('#04101E')
    return
  }

  globe.show = true
  viewer.scene.backgroundColor = Cesium.Color.fromCssColorString('#04101E')
  globe.baseColor = Cesium.Color.fromAlpha(base, a)

  // 影像层（若接了天地图）跟着一起透
  for (let i = 0; i < viewer.imageryLayers.length; i++) {
    viewer.imageryLayers.get(i).alpha = a
  }

  // 球面半透明：这就是"地面透明、露出地下管网"的关键
  globe.translucency.enabled = a < 0.995
  globe.translucency.frontFaceAlpha = a
}

/**
 * 切换底图图层。会清空现有影像层后重新加载。
 *
 * 天地图三选一（都需要 VITE_TIANDITU_KEY）：
 *   img  影像底图 + 影像注记 —— 看真实楼顶/地表
 *   vec  矢量底图 + 矢量注记 —— 看建筑轮廓与路网，深色大屏更清晰
 *   grid 程序化经纬网格 —— 无需 key，完全离线
 *
 * 没有 key 时无论选哪个都会退到网格，并提示去配 key。
 */
function applyBaseMap(kind: string) {
  if (!viewer) return
  viewer.imageryLayers.removeAll()

  const wantGrid = kind === 'grid' || !TD_KEY
  if (wantGrid) {
    viewer.imageryLayers.addImageryProvider(gridImagery())
    emit('status', {
      level: 'info',
      text: TD_KEY
        ? '当前底图：程序化经纬网格'
        : '底图未接入：当前为程序化经纬网格（配置 VITE_TIANDITU_KEY 后切换为天地图）',
    })
    applyGroundAlpha(props.groundAlpha)
    return
  }

  try {
    const [base, label] = kind === 'vec' ? (['vec', 'cva'] as const) : (['img', 'cia'] as const)
    const baseLayer = viewer.imageryLayers.addImageryProvider(tdImagery(base))
    viewer.imageryLayers.addImageryProvider(tdImagery(label))
    // 压暗 + 降饱和：卫星影像是很亮的，不压暗的话前方深色数据面板会"发灰"、
    // 文字对比度掉下来（实测过 0.82 仍然偏亮，这里再压一档）
    baseLayer.brightness = 0.7
    baseLayer.saturation = 0.85
    emit('status', {
      level: 'ok',
      text: kind === 'vec' ? '天地图矢量底图已接入（建筑轮廓 + 路网）' : '天地图影像底图已接入',
    })
  } catch (err) {
    emit('status', { level: 'error', text: `天地图加载失败：${(err as Error)?.message ?? err}` })
    viewer.imageryLayers.addImageryProvider(gridImagery())
  }

  // imageryLayers.removeAll() 会把之前设置的 alpha 一起清掉，必须重放透明度
  applyGroundAlpha(props.groundAlpha)
}

function clearOverlays(list: Cesium.Entity[]) {
  if (!viewer) return
  for (const e of list) viewer.entities.remove(e)
  list.length = 0
}

/** 匹配设备号（DC01-IN / XC02-TA / NC03-NO 这类） */
const DEVICE_ID_RE = /[A-Z]{2}\d{2}-[A-Z]{2}/g

/**
 * 业务/应急管段用「套管」形式绘制（polylineVolume），而不是 polyline。
 *
 * 为什么不用 polyline：它的 `width` 依赖 GPU 的 ALIASED_LINE_WIDTH_RANGE ——
 * 实测无头 SwiftShader 环境下只有 [1,1]，线被降级成 1px，再被半透明地面一冲就看不见；
 * 而且贴地细线还有深度精度问题。改用半径 5m 的实体套管（历史管网的实体管半径约 4m，
 * 见 pipes_web.json 的 style.pipeRadius=1.25 × PIPE_NET_SCALE 3.2），
 * 套在管网外面：宽度由几何决定，任何渲染环境下都稳定可见，
 * 埋深与管网一致 —— 地面不透明时同样被遮住，调透地面才看得见。
 */
const OVERLAY_TUBE_RADIUS_M = 5

/** 套管截面：半径 radiusM 的正十二边形 */
function tubeShape(radiusM: number): Cesium.Cartesian2[] {
  const points: Cesium.Cartesian2[] = []
  const sides = 12
  for (let i = 0; i < sides; i++) {
    const angle = (i / sides) * Math.PI * 2
    points.push(new Cesium.Cartesian2(Math.cos(angle) * radiusM, Math.sin(angle) * radiusM))
  }
  return points
}

/**
 * 漏点落点 —— 与 2D 一张图的 `leakCoord` 同一套算法。
 *
 * 后端是按**旧的**设备逻辑坐标插值算出 `leakPoint.lng/lat` 的；设备改挂
 * 管网节点后这些坐标已失效。这里把漏点在旧 A-B 连线上的投影比例 t 求出来，
 * 再套用到 A、B 两台设备**新**的节点位置上，保住「漏点落在两台噪声仪之间」
 * 这个语义，避免红圈跑到管网边缘去。
 */
function leakCoord(p: LeakPoint): [number, number] {
  const ids = [...new Set(`${p.leakId ?? ''} ${p.pipeSegment ?? ''}`.match(DEVICE_ID_RE) ?? [])]
  const byId = new globalThis.Map(props.devices.map((d) => [d.deviceId, d]))
  const anchored = ids
    .map((id) => byId.get(id))
    .filter((d): d is DeviceResponse => !!d)
    .map((d) => ({
      now: resolveDevicePlacement(d.zoneId, d.deviceId),
      old: resolveDeviceCoordinate(d.zoneId, d.deviceId),
    }))
  if (anchored.length === 0) return nearestNode(p.lng, p.lat) ?? [p.lng, p.lat]
  if (anchored.length === 1) return anchored[0].now

  const [a, b] = anchored
  const dx = b.old[0] - a.old[0]
  const dy = b.old[1] - a.old[1]
  const span = dx * dx + dy * dy
  let t = 0.5
  if (span > 1e-18) {
    t = Math.min(1, Math.max(0, ((p.lng - a.old[0]) * dx + (p.lat - a.old[1]) * dy) / span))
  }
  return [a.now[0] + (b.now[0] - a.now[0]) * t, a.now[1] + (b.now[1] - a.now[1]) * t]
}

/**
 * 重建业务管段图层（沿历史管网走线的折线）。
 *
 * 走线取两端设备在历史管网树上的唯一路径（与 2D 同一套算法），拿不到映射时
 * 退回两端直线。埋深与历史管网一致（pipeDepthM），所以地面不透明时同样被
 * 遮住 —— 调透地面才看得见，与"管道埋在地下"的物理直觉一致。
 *
 * ⚠ **不要改成"整体删了重建"**：Cesium 的实体几何是异步批处理的
 * （GeometryVisualizer 排队生成），`remove()` + `add()` 之后新几何要过几帧才建好。
 * 而本函数被遥测推送（每几秒一次）反复触发，整体重建的表现就是
 * **整片管段每隔几秒闪一下**（之前"一片蓝色闪烁"的成因之一）。
 * 现在按 pipeId 复用实体：只有走线本身变了才重建几何，颜色变化只换材质，即时生效。
 */
function rebuildPipeOverlay() {
  if (!viewer) return

  const dropAll = () => {
    for (const slot of pipeSlots.values()) viewer?.entities.remove(slot.entity)
    pipeSlots.clear()
    segmentLines.clear()
  }
  if (!props.showPipes || !props.pipeSegments.length) {
    dropAll()
    return
  }

  const readings = new globalThis.Map<string, DeviceReading>()
  for (const r of props.telemetry) readings.set(r.deviceId, r)

  // 推演进行中 → 业务管段压暗成背景，把视觉重心让给应急着色
  // （应急的红 #dc2626 / 琥珀 #d97706 与业务管段压力色带的高压端 #E74C3C / 黄端 #F1C40F
  //   很接近，两层同时高饱和就分不出哪条是爆管了。2D 一张图是同一套处理。）
  // 采集整体停摆（读数全部过期）时同样压暗：否则三维管线会继续显示**冻结的压力配色**，
  // 看起来像数据还在流动。
  const muted = !!props.emergency
    || allReadingsStale((props.devices ?? []).map((d) => d.deviceId), readings)

  const alive = new Set<string>()

  for (const seg of props.pipeSegments) {
    const route = deviceRoute(seg.fromNode, seg.toNode)
    const line: [number, number][] = route.length >= 2
      ? route
      : (() => {
          const ends = resolveSegmentEnds(
            seg.fromNode,
            seg.toNode,
            [seg.fromLng, seg.fromLat],
            [seg.toLng, seg.toLat],
          )
          return [ends.from, ends.to]
        })()
    if (line.length < 2) continue

    alive.add(seg.pipeId)
    // 记下走线：预警面板点击时按 pipeId 直接复用这条线去定位（见 focusSegment）
    segmentLines.set(seg.pipeId, line)

    const fromReading = readings.get(seg.fromNode)
    const toReading = readings.get(seg.toNode)
    const press = seg.avgPress ?? fromReading?.avgPress ?? toReading?.avgPress ?? null
    const color = muted
      ? Cesium.Color.fromCssColorString('#788498').withAlpha(0.5)
      : pressureColor(press)

    // 几何指纹：两端节点 + 埋深不变 ⇒ 走线不变，没必要重建几何
    const geomKey = `${seg.fromNode}>${seg.toNode}@${props.pipeDepthM}`
    const slot = pipeSlots.get(seg.pipeId)

    if (slot && slot.geomKey === geomKey) {
      // 只换颜色：不碰几何，管线不会闪
      if (slot.entity.polylineVolume) {
        slot.entity.polylineVolume.material = new Cesium.ColorMaterialProperty(color)
      }
      continue
    }

    if (slot) viewer.entities.remove(slot.entity)
    const entity = viewer.entities.add({
      polylineVolume: {
        positions: Cesium.Cartesian3.fromDegreesArrayHeights(
          line.flatMap(([lng, lat]) => [lng, lat, props.pipeDepthM]),
        ),
        shape: tubeShape(OVERLAY_TUBE_RADIUS_M),
        material: color,
      },
    })
    pipeSlots.set(seg.pipeId, { entity, geomKey })
  }

  // 清掉这一轮已经不存在的管段（后端删了 / 换了分区）
  for (const [id, slot] of [...pipeSlots]) {
    if (alive.has(id)) continue
    viewer.entities.remove(slot.entity)
    pipeSlots.delete(id)
  }
}

/**
 * 重建应急管段图层（爆管推演结果）。
 *
 * 与 2D 一张图同一套语义：
 *   BURST    红色粗实线 —— 爆管损坏管段
 *   OUTAGE   琥珀虚线   —— 停水管段（两端都断水）
 *   ISOLATED 灰蓝虚线   —— 关阀隔离管段
 * 走线同样取两端设备在历史管网树上的唯一路径，埋深与管网一致，
 * 所以地面不透明时会被正常遮住 —— 调透地面才看得见。
 */
function rebuildEmergencyOverlay() {
  if (!viewer) return
  clearOverlays(emergencyEntities)
  const result = props.emergency
  if (!props.showPipes || !result?.affectedSegments?.length) return

  for (const seg of result.affectedSegments) {
    // 虚拟水源管段（SYN-SRC-*）不画：它是 NetworkTopologyLoader 加载时合成的、
    // 不在 pipe_topology 里，落到地图上只能拿分区中心兜底，画出来是一条位置没有
    // 意义的短线。「进水总阀已关」这条信息由抽屉里的关阀清单承载。
    if (seg.fromNode.toUpperCase().startsWith('SRC-')
        || seg.toNode.toUpperCase().startsWith('SRC-')) {
      continue
    }

    const route = deviceRoute(seg.fromNode, seg.toNode)
    const line: [number, number][] = route.length >= 2
      ? route
      : (() => {
          const ends = resolveSegmentEnds(
            seg.fromNode,
            seg.toNode,
            resolveDevicePlacement(seg.zoneId, seg.fromNode),
            resolveDevicePlacement(seg.zoneId, seg.toNode),
          )
          return [ends.from, ends.to]
        })()
    if (line.length < 2) continue

    // 三种状态靠颜色区分：爆管=红 / 停水=琥珀 / 关阀隔离=灰蓝。
    // 这里不能用虚线材质 —— PolylineDashMaterialProperty 需要 v_polylineAngle varying，
    // 而 polylineVolume 不生成它，套上去会直接让着色器链接失败、整个场景报错停渲染。
    let color = Cesium.Color.fromCssColorString('#d97706')
    if (seg.status === 'BURST') {
      color = Cesium.Color.fromCssColorString('#dc2626')
    } else if (seg.status === 'ISOLATED') {
      color = Cesium.Color.fromCssColorString('#64748b')
    }

    emergencyEntities.push(
      viewer.entities.add({
        polylineVolume: {
          positions: Cesium.Cartesian3.fromDegreesArrayHeights(
            line.flatMap(([lng, lat]) => [lng, lat, props.pipeDepthM]),
          ),
          // 爆管段套管略粗一圈，与停水/隔离段拉开层次
          shape: tubeShape(seg.status === 'BURST'
            ? OVERLAY_TUBE_RADIUS_M + 2
            : OVERLAY_TUBE_RADIUS_M),
          material: color,
        },
      }),
    )
  }
}

/**
 * 重建设备点位。
 *
 * 落点规则：设备挂在历史管网的**节点**上（映射见 device_nodes.json），
 * 与 2D 一张图完全一致 —— 不会再出现"逻辑位置落在管网外、被夹到边缘"的问题。
 * 管网图未就绪时退回「逻辑坐标 + 吸附」，保证界面不空。
 */
function rebuildDeviceOverlay() {
  if (!viewer) return

  const dropAll = () => {
    for (const s of deviceSlots.values()) {
      viewer?.entities.remove(s.marker)
      viewer?.entities.remove(s.stem)
      viewer?.entities.remove(s.anchor)
    }
    deviceSlots.clear()
  }
  if (!props.showDevices) {
    dropAll()
    return
  }

  const readings = new globalThis.Map<string, DeviceReading>()
  for (const r of props.telemetry) readings.set(r.deviceId, r)

  const alive = new Set<string>()

  for (const d of props.devices) {
    const [lng, lat] = resolveDevicePlacement(d.zoneId, d.deviceId)
    alive.add(d.deviceId)

    const reading = readings.get(d.deviceId)
    const online = !!d.deviceStatus
    // 读数过期（采集停了）→ 显示成"离线"：压成灰、不再显示冻结的压力值和压力配色。
    // 前端按 collectTime 自算，理由见 utils/freshness.ts（WS 停了就不推，靠后端标志会永远停在 false）。
    const stale = isReadingStale(reading)
    const active = online && !stale
    const color = active
      ? deviceBaseColor(d.deviceType)
      : Cesium.Color.fromCssColorString('#8c8c8c')
    const stroke = !stale && reading?.avgPress != null
      ? pressureColor(reading.avgPress)
      : Cesium.Color.WHITE
    const labelText = stale
      ? '离'
      : reading?.avgPress != null ? reading.avgPress.toFixed(2) : (d.deviceTypeName?.charAt(0) ?? '设')

    // 位置指纹：落点由「分区 + 设备号」决定，正常不会变；变了才重建实体。
    // 读数每几秒就推一次，若每次删了重建，Cesium 的异步几何会让点位周期性闪 ——
    // 所以这里只更新颜色 / 文字这些**属性**（即时生效），几何仍是原来那三个实体。
    const posKey = `${lng},${lat},${props.pipeDepthM},${DEVICE_MARKER_HEIGHT}`
    let slot = deviceSlots.get(d.deviceId)

    if (!slot || slot.posKey !== posKey) {
      if (slot) {
        viewer.entities.remove(slot.marker)
        viewer.entities.remove(slot.stem)
        viewer.entities.remove(slot.anchor)
      }

      // ---- 传感器标记：立在地面之上，任何视角、任何地面透明度下都能读到读数 ----
      const marker = viewer.entities.add({
        position: Cesium.Cartesian3.fromDegrees(lng, lat, DEVICE_MARKER_HEIGHT),
        point: {
          pixelSize: active ? 13 : 10,
          color,
          outlineColor: stroke,
          outlineWidth: 3,
        },
        label: {
          text: labelText,
          font: '600 12px sans-serif',
          fillColor: Cesium.Color.WHITE,
          outlineColor: Cesium.Color.fromCssColorString('#04101E'),
          outlineWidth: 3,
          style: Cesium.LabelStyle.FILL_AND_OUTLINE,
          pixelOffset: new Cesium.Cartesian2(0, -18),
          // 标签豁免深度测试：大屏的核心信息是"哪台设备读多少"，不该被任何几何挡住
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
      })

      // ---- 立管：从传感器垂直下到管点，一眼看清这台设备接在哪根管子上。
      //      管道埋在地下 15m，地面不透明时立管会被正常遮住（符合物理直觉）。
      //      所以再在管点处放一个小锚球（椭球），地面半透/全透时一眼能看见。----
      const stem = viewer.entities.add({
        polyline: {
          positions: Cesium.Cartesian3.fromDegreesArrayHeights([
            lng, lat, DEVICE_MARKER_HEIGHT,
            lng, lat, props.pipeDepthM,
          ]),
          // 加宽 + 实体线 + 满不透明度：默认地面下管线不可见，立管是唯一能看见的"连接"
          width: 2.5,
          material: color.withAlpha(0.95),
        },
      })

      // ---- 锚点：管点处的实心圆点 + 颜色描边。depthTest 关掉 → 地面再厚也透得出来。
      //      让"设备挂在管道上"在任何视角、任何地面透明度下都能一眼看到。----
      const anchor = viewer.entities.add({
        position: Cesium.Cartesian3.fromDegrees(lng, lat, props.pipeDepthM),
        point: {
          pixelSize: 12,
          color: color.withAlpha(0.85),
          outlineColor: Cesium.Color.fromCssColorString('#ffffff'),
          outlineWidth: 2,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
      })

      slot = { marker, stem, anchor, posKey }
      deviceSlots.set(d.deviceId, slot)
      continue
    }

    // 落点没变 → 只改颜色 / 读数文字
    if (slot.marker.point) {
      slot.marker.point.pixelSize = new Cesium.ConstantProperty(active ? 13 : 10)
      slot.marker.point.color = new Cesium.ConstantProperty(color)
      slot.marker.point.outlineColor = new Cesium.ConstantProperty(stroke)
    }
    if (slot.marker.label) {
      slot.marker.label.text = new Cesium.ConstantProperty(labelText)
    }
    if (slot.stem.polyline) {
      slot.stem.polyline.material = new Cesium.ColorMaterialProperty(color.withAlpha(0.95))
    }
    if (slot.anchor.point) {
      slot.anchor.point.color = new Cesium.ConstantProperty(color.withAlpha(0.85))
    }
  }

  for (const [id, slot] of [...deviceSlots]) {
    if (alive.has(id)) continue
    viewer.entities.remove(slot.marker)
    viewer.entities.remove(slot.stem)
    viewer.entities.remove(slot.anchor)
    deviceSlots.delete(id)
  }
}

function rebuildLeakOverlay() {
  if (!viewer) return
  clearOverlays(leakEntities)
  if (!props.showLeaks) return

  for (const p of props.leakPoints) {
    // 漏点落点见 leakCoord：把后端按旧坐标算出的插值比例，套用到两台设备
    // 新的节点位置上，与吸附后的设备/管段保持一致
    const [lng, lat] = leakCoord(p)
    leakEntities.push(
      viewer.entities.add({
        position: Cesium.Cartesian3.fromDegrees(lng, lat, OVERLAY_HEIGHT),
        ellipse: {
          semiMajorAxis: Math.max(p.errorRadiusM, 1),
          semiMinorAxis: Math.max(p.errorRadiusM, 1),
          material: Cesium.Color.fromCssColorString('#ff4d4f').withAlpha(0.22),
          outline: true,
          outlineColor: Cesium.Color.fromCssColorString('#ff4d4f'),
          outlineWidth: 2,
          height: 0.5,
        },
      }),
    )
    leakEntities.push(
      viewer.entities.add({
        position: Cesium.Cartesian3.fromDegrees(lng, lat, OVERLAY_HEIGHT),
        point: {
          pixelSize: 13,
          color: Cesium.Color.fromCssColorString('#ff4d4f'),
          outlineColor: Cesium.Color.WHITE,
          outlineWidth: 2,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
        label: {
          text: '漏',
          font: '500 11px sans-serif',
          fillColor: Cesium.Color.WHITE,
          style: Cesium.LabelStyle.FILL,
          pixelOffset: new Cesium.Cartesian2(0, 0),
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
      }),
    )
  }
}

/** 自动巡航的轨道参数：绕管网包围球中心做水平环绕 */
const orbit = {
  center: null as Cesium.Cartesian3 | null,
  heading: 0,
  pitch: Cesium.Math.toRadians(-48),
  range: 300,
}

/**
 * 巡航临时挂起。
 *
 * 巡航每 60ms 用 `camera.lookAt` 把相机摆回全景轨道，而「预警 → 定位」是 1.6s 的
 * `flyToBoundingSphere` —— 两者同时跑，lookAt 会每帧把相机拽回去，动画等于没发生。
 * 定位时置 true，点「复位视角」时恢复（见 resetView）。
 */
let orbitPaused = false

/** 按当前轨道参数把相机放到位（lookAt 是以某点为中心的环绕，正好适合巡航） */
function applyOrbit() {
  if (!viewer || !orbit.center) return
  viewer.camera.lookAt(
    orbit.center,
    new Cesium.HeadingPitchRange(orbit.heading, orbit.pitch, orbit.range),
  )
}

/** 把相机对准管网包围球，并记下轨道参数供巡航/重置复用 */
function focusOnPipes(animated: boolean) {
  if (!viewer) return
  const bounds = computePipeBounds()

  if (bounds) {
    orbit.center = bounds.center
    orbit.range = Math.max(bounds.radius * 2.0, 500)
  } else {
    // 没有管段数据时退到演示区中心，底图与设备点位仍可用
    orbit.center = Cesium.Cartesian3.fromDegrees(DEFAULT_MAP_CENTER[0], DEFAULT_MAP_CENTER[1], 0)
    orbit.range = 1500
  }
  orbit.pitch = Cesium.Math.toRadians(-48)

  if (props.autoRotate) {
    applyOrbit()
    return
  }
  viewer.camera.lookAtTransform(Cesium.Matrix4.IDENTITY)
  viewer.camera.flyToBoundingSphere(new Cesium.BoundingSphere(orbit.center, orbit.range / 2), {
    duration: animated ? 1.8 : 0,
    offset: new Cesium.HeadingPitchRange(orbit.heading, orbit.pitch, orbit.range),
  })
}

function startRotate() {
  stopRotate()
  if (!viewer) return
  rotateTimer = setInterval(() => {
    // 定位飞行期间不抢相机（见 orbitPaused）
    if (!viewer || !orbit.center || orbitPaused) return
    orbit.heading += Cesium.Math.toRadians(0.09) // 约 1.5°/s，大屏常见的缓慢环绕
    applyOrbit()
  }, 60)
}

function stopRotate() {
  if (rotateTimer) {
    clearInterval(rotateTimer)
    rotateTimer = null
  }
  // 解除 lookAt 的参考点约束，否则用户没法自由拖动相机
  viewer?.camera.lookAtTransform(Cesium.Matrix4.IDENTITY)
}

/**
 * 把管网加载状态报给父组件。
 *
 * 注意：历史管网来自 `/models/3dtiles/` 下的**静态文件**，不依赖后端；
 * 后端只影响设备（设备列表来自接口）。所以两者要分开表述，
 * 否则后端一挂就会误报成"管网加载失败"。
 */
function emitPipeStatus() {
  const loaded = pipeStats.segments > 0
  const bounds = computePipeBounds()
  let level: 'info' | 'ok' | 'error' = 'ok'
  let text: string

  if (loaded) {
    const parts = [`${pipeStats.segments} 段`, `${pipeStats.nodes} 个管点`]
    if (props.devices.length) parts.push(`${props.devices.length} 个设备已挂载`)
    text =
      `历史管网已加载 · ${parts.join(' / ')}` +
      (bounds ? ` · 覆盖半径 ${Math.round(bounds.radius)} m` : '')
    if (props.pipeLoadFailed) {
      text += '（后端未响应，设备数据缺失）'
      level = 'error'
    }
  } else {
    text = '历史管网加载失败，请检查 /models/3dtiles/ 下的 tileset_color.json 与 pipes_web.json'
    level = 'error'
  }

  emit('status', { level, text })
}

onMounted(async () => {
  if (!containerRef.value) return
  emit('status', { level: 'info', text: '正在初始化三维场景…' })

  viewer = new Cesium.Viewer(containerRef.value, {
    infoBox: false,
    selectionIndicator: false,
    sceneModePicker: false,
    baseLayerPicker: false,
    navigationHelpButton: false,
    geocoder: false,
    homeButton: false,
    timeline: false,
    animation: false,
    fullscreenButton: false,
    vrButton: false,
    // 关地形：用椭球面，保证城市尺度的管网与底图对齐
    terrainProvider: new Cesium.EllipsoidTerrainProvider(),
    // 不加载任何默认底图（Cesium 默认会拉 Bing 影像，属合规红线；
    // 传 false = 不添加任何 imagery provider）
    baseLayer: false,
  })

  const scene = viewer.scene

  // 深色天幕
  if (scene.skyBox) scene.skyBox.show = false
  if (scene.skyAtmosphere) scene.skyAtmosphere.show = false
  scene.backgroundColor = Cesium.Color.fromCssColorString('#04101E')
  scene.globe.showGroundAtmosphere = false
  if (scene.sun) scene.sun.show = false
  if (scene.moon) scene.moon.show = false

  // 关键：让地面**真实遮挡**埋在地下 15m 的管网。
  //   true  → 地面不透明时管道被挡住，"地面透明度"滑块才有真实含义（剖开地面才看得见）
  //   false → 管道永远画在地面之上（原 cesium-digital-twin 的做法，透明与否都能看见）
  scene.globe.depthTestAgainstTerrain = true

  // 关掉 Cesium 自带版权条（天地图的署名由界面右下角单独给出）
  const credit = viewer.cesiumWidget.creditContainer as HTMLElement
  credit.style.display = 'none'

  applyBaseMap(props.baseMap)
  applyGroundAlpha(props.groundAlpha)

  // ---- 加载历史管网（来自 /models/3dtiles/ 静态文件，不依赖后端）----
  await loadPipeNodes()
  await loadPipeNetwork()
  focusOnPipes(true)

  emitPipeStatus()

  rebuildDeviceOverlay()
  rebuildPipeOverlay()
  rebuildEmergencyOverlay()
  rebuildLeakOverlay()
  if (props.autoRotate) startRotate()
})

onUnmounted(() => {
  stopRotate()
  viewer?.destroy()
  viewer = null
})

watch(() => props.groundAlpha, applyGroundAlpha)
watch(() => props.baseMap, (v) => applyBaseMap(v))
watch(() => props.showPipes, (v) => {
  if (tileset) tileset.show = v
  rebuildPipeOverlay()
  rebuildEmergencyOverlay()
})
watch(
  () => props.emergency,
  () => {
    // 推演开始/结束会改变业务管段要不要压暗，所以两层都要重建
    rebuildPipeOverlay()
    rebuildEmergencyOverlay()
  },
  { deep: true },
)
watch(
  () => [props.pipeSegments, props.telemetry],
  rebuildPipeOverlay,
  { deep: true },
)
watch(
  () => [props.devices, props.telemetry, props.showDevices],
  rebuildDeviceOverlay,
  { deep: true },
)
watch(
  () => props.pipeDepthM,
  async () => {
    await loadPipeNetwork()
    focusOnPipes(false)
    emitPipeStatus()
  },
)
watch(() => props.pipeLoadFailed, emitPipeStatus)
watch(() => [props.leakPoints, props.showLeaks], rebuildLeakOverlay, { deep: true })
watch(
  () => props.autoRotate,
  (v) => {
    if (v) startRotate()
    else stopRotate()
  },
)

/** 预警联动：当前高亮管段的实体（同一时间只有一条） */
let highlightEntities: Cesium.Entity[] = []

/**
 * 「预警 → 定位」高亮的配色与粗细。
 *
 * 颜色从原来的黄 `#FFC700` 换成**警示红**：压力色带在 0.38~0.45 这段正好是
 * "青绿 → 黄"，黄色高亮压在黄绿管段上基本分不出哪条被选中了（用户反馈
 * "跳转后的颜色和管网配色太像"）。红与青/绿/黄是互补关系，正常压力区间里不撞色。
 *
 * 与爆管推演的应急红 `#dc2626` 的区别：这个是更亮更纯的 `#FF2D2D`，且只在
 * 点击定位时出现一条、带编号标签 —— 推演的红是一整片受影响管段，语义不会混。
 *
 * 半径 5+4=9m，比业务管段（5m）粗近一倍：飞近后即使只剩一小段也认得出。
 */
const HIGHLIGHT_COLOR_CSS = '#FF2D2D'
/** 标签用略浅的红，深色底图上比纯红更易读 */
const HIGHLIGHT_LABEL_CSS = '#FF6B6B'
const HIGHLIGHT_TUBE_RADIUS_M = OVERLAY_TUBE_RADIUS_M + 4

/**
 * 定位到某条**业务管段**（编号如 P-2，即 `/api/gis/overview` 的 pipeSegments）。
 *
 * 这是「大屏右列实时预警 → 点击 → 跳到对应管道」的落点：预警里的
 * `candidatePipes[].pipeId` 就是这套编号，而这条管子本来就**已经画在场景里**
 * （rebuildPipeOverlay 的彩色套管），这里只负责套一圈红色高亮 + 打标签 + 相机飞过去，
 * 不新增任何管线、不改管网数据、不改配色。
 *
 * 失败返回 false 并在状态条说明原因（管网图层没加载完 / 编号不在清单里），
 * 而不是静默不动 —— 演示时"点了没反应"最难解释。
 */
function focusSegment(pipeId: string): boolean {
  const line = segmentLines.get(pipeId)
  if (!viewer || !line || line.length < 2) {
    emit('status', {
      level: 'error',
      text: `未找到管段 ${pipeId}：业务管段图层还没加载完，或该编号不在本次台账里`,
    })
    return false
  }

  clearOverlays(highlightEntities)
  // 定位期间挂起巡航：否则 60ms 一次的 lookAt 会把 1.6s 的飞行动画拽回全景
  orbitPaused = true

  // 抬 0.5m 套在管段外面：与管段同一条线，不抬高会 z-fighting 闪成虚线
  const positions = Cesium.Cartesian3.fromDegreesArrayHeights(
    line.flatMap(([lng, lat]) => [lng, lat, props.pipeDepthM + 0.5]),
  )
  highlightEntities.push(
    viewer.entities.add({
      polylineVolume: {
        positions,
        // 比业务管段（5m）粗近一倍，保证在彩色管段里一眼认出"就是这条"
        shape: tubeShape(HIGHLIGHT_TUBE_RADIUS_M),
        material: Cesium.Color.fromCssColorString(HIGHLIGHT_COLOR_CSS),
      },
    }),
  )

  // 标签挂在管段中点：预警管段往往很短，飞近后只剩一小截，没有编号的话
  // 演示时说不清"飞到的是哪条"
  const mid = line[Math.floor(line.length / 2)]
  highlightEntities.push(
    viewer.entities.add({
      position: Cesium.Cartesian3.fromDegrees(mid[0], mid[1], props.pipeDepthM + DEVICE_MARKER_HEIGHT),
      label: {
        text: `预警管段 ${pipeId}`,
        font: '600 13px sans-serif',
        fillColor: Cesium.Color.fromCssColorString(HIGHLIGHT_LABEL_CSS),
        outlineColor: Cesium.Color.fromCssColorString('#04101E'),
        outlineWidth: 3,
        style: Cesium.LabelStyle.FILL_AND_OUTLINE,
        pixelOffset: new Cesium.Cartesian2(0, -16),
        // 标签豁免深度测试：地面不透明时也必须能看见
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      },
    }),
  )

  const sphere = Cesium.BoundingSphere.fromPoints(positions)
  viewer.camera.flyToBoundingSphere(sphere, {
    duration: 1.6,
    // 下界留 500m：预警管段常常只有几十米，贴太近会看不到周围管网的走向，
    // 演示时反而说不清"这段管在整张网的什么位置"
    offset: new Cesium.HeadingPitchRange(0, Cesium.Math.toRadians(-45), Math.max(sphere.radius * 5, 500)),
  })

  emit('status', {
    level: 'ok',
    text: `已定位管段 ${pipeId} · 红色高亮，点「复位视角」返回全景`,
  })
  return true
}

/** 供父组件调用：把相机拉回管网全景（同时清掉预警高亮、恢复巡航） */
defineExpose({
  resetView() {
    orbitPaused = false
    clearOverlays(highlightEntities)
    focusOnPipes(true)
  },
  focusSegment,
})
</script>

<template>
  <div ref="containerRef" class="pipe-scene" />
</template>

<style scoped>
.pipe-scene {
  width: 100%;
  height: 100%;
  background: #04101e;
}

/* 关掉 Cesium 默认的版权条占位 */
.pipe-scene :deep(.cesium-widget-credits) {
  display: none !important;
}
</style>
