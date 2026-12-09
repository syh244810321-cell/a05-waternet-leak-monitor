<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted, watch } from 'vue'
import Map from 'ol/Map'
import View from 'ol/View'
import TileLayer from 'ol/layer/Tile'
import VectorLayer from 'ol/layer/Vector'
import Heatmap from 'ol/layer/Heatmap'
import XYZ from 'ol/source/XYZ'
import OSM from 'ol/source/OSM'
import VectorSource from 'ol/source/Vector'
import Feature from 'ol/Feature'
import Point from 'ol/geom/Point'
import LineString from 'ol/geom/LineString'
import Polygon from 'ol/geom/Polygon'
import { fromLonLat } from 'ol/proj'
import { Style, Stroke, Circle, Fill, Text } from 'ol/style'
import type BaseLayer from 'ol/layer/Base'
import type { DeviceResponse } from '@/types/device'
import type { RecentBalanceResult } from '@/types/dma'
import type { BurstSimulateResponse } from '@/types/emergency'
import type { GisLayerOptions, GisPipeSegment, LeakPoint, AiLeakPipe, AcousticLocation } from '@/types/gis'
import type { DeviceReading } from '@/types/zmq'
import { pressureColorCss } from '@/utils/pressureColor'
import {
  DEFAULT_MAP_CENTER,
  DEFAULT_MAP_ZOOM,
  resolveDeviceCoordinate,
  resolveZoneCenter,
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
import { isReadingStale, allReadingsStale } from '@/utils/freshness'
import 'ol/ol.css'

const props = defineProps<{
  devices: DeviceResponse[]
  pipeSegments?: GisPipeSegment[]
  leakPoints?: LeakPoint[]
  aiLeakPipes?: AiLeakPipe[]
  /** 声学相关定位结果（成对噪声仪互相关，米级） */
  acousticLocations?: AcousticLocation[]
  balanceRecords?: RecentBalanceResult['records']
  /** 产销差率告警阈值（百分点），热力图绝对分档用；缺省按 10 处理 */
  balanceRateThreshold?: number | null
  telemetry?: DeviceReading[]
  layers?: GisLayerOptions
  /** 兼容漏损统计页仅热力图模式 */
  mode?: 'map' | 'heatmap'
  emergencyResult?: BurstSimulateResponse | null
}>()

const effectiveLayers = computed<GisLayerOptions>(() => {
  if (props.layers) return props.layers
  if (props.mode === 'heatmap') {
    return {
      showPressure: false,
      showFlow: false,
      showHeatmap: true,
      showLeakPoints: false,
      showAiLeakPipes: false,
      showAcoustic: false,
      showEmergency: false,
    }
  }
  return {
    showPressure: true,
    showFlow: true,
    showHeatmap: false,
    showLeakPoints: true,
    showAiLeakPipes: true,
    showAcoustic: true,
    showEmergency: !!props.emergencyResult,
  }
})

const telemetryMap = computed(() => {
  const map = new globalThis.Map<string, DeviceReading>()
  for (const r of props.telemetry ?? []) {
    map.set(r.deviceId, r)
  }
  return map
})

const mapRef = ref<HTMLDivElement | null>(null)
let map: Map | null = null
/**
 * 容器尺寸监听：OpenLayers 只在 init 时读一次容器大小，
 * 之后布局变化（页头高度、抽屉、栅格列宽稳定）都会让瓦片画布
 * 停留在旧尺寸上——表现为「地图只渲染出一小块、其余全灰」。
 * 用 ResizeObserver 跟踪容器，尺寸一变就 updateSize()。
 */
let resizeObserver: ResizeObserver | null = null
/** 只在首次拿到管段数据时自动缩放到管网范围，避免用户手动平移后被反复拉回 */
let hasFittedToPipes = false
let pipeLayer: VectorLayer<VectorSource> | null = null
let deviceLayer: VectorLayer<VectorSource> | null = null
/** 产销差热度：**每个分区一层** —— Heatmap 的 radius 是图层级参数，
 *  想按分区各给一个半径就必须拆层（分区面积不同，半径不该一样）。 */
let heatmapLayers: Heatmap[] = []
let heatMarkerLayer: VectorLayer<VectorSource> | null = null
/** 热力层的数据签名：产销差率/阈值没变就不重建 */
let heatmapSignature = ''
let leakLayer: VectorLayer<VectorSource> | null = null
let aiLeakLayer: VectorLayer<VectorSource> | null = null
let acousticLayer: VectorLayer<VectorSource> | null = null
let emergencyPipeLayer: VectorLayer<VectorSource> | null = null
let outageZoneLayer: VectorLayer<VectorSource> | null = null
/**
 * 历史管网底网（离线烘焙 503 段）。
 * 数据库那 15 段是合成拓扑、形状稀疏；这层补上真实管网形状，
 * 但**只做背景**（浅灰细线、zIndex 低于业务管线），不参与压力/流量着色。
 */
let baseNetLayer: VectorLayer<VectorSource> | null = null
/** 定时重算"离线"态的句柄，见 syncStaleness */
let stalenessTimer: ReturnType<typeof setInterval> | null = null
/** 上一次的"哪些设备离线"签名，避免无变化时重建图层 */
let stalenessSignature = ''
let baseNetLoading = false
/** 底网的经纬度包围盒，供 fitToPipes 把视野一起框进来 */
let baseNetBBox: { minLng: number; minLat: number; maxLng: number; maxLat: number } | null = null

const OLD_PIPE_WEB_URL = '/models/3dtiles/pipes_web.json'

/**
 * 2D 底图：优先天地图（与数字大屏同一数据源、同一 VITE_TIANDITU_KEY）。
 *
 * 为什么不用 OSM：tile.openstreetmap.org 在部分网络环境下无法访问，
 * 瓦片全部超时后地图就是一片灰。天地图 vec（矢量底图）+ cva（中文注记）
 * 双层叠加，国内访问稳定且在合规白名单内；未配置 key 时退回 OSM。
 */
const TD_KEY = (import.meta.env.VITE_TIANDITU_KEY ?? '').trim()

function tdTileSource(layer: 'vec' | 'cva'): XYZ {
  // 天地图 WMTS 的 tileMatrix/z、TileRow/y、TileCol/x 与 OL XYZ 的占位符一一对应
  return new XYZ({
    urls: [0, 1, 2, 3, 4, 5, 6, 7].map(
      (i) =>
        `https://t${i}.tianditu.gov.cn/${layer}_w/wmts?service=wmts&request=GetTile&version=1.0.0` +
        `&LAYER=${layer}&tileMatrixSet=w&TileMatrix={z}&TileRow={y}&TileCol={x}&style=default&format=tiles&tk=${TD_KEY}`,
    ),
    crossOrigin: 'anonymous',
    maxZoom: 18,
  })
}

const LEAK_HEAT_GRADIENT = [
  'rgba(0, 0, 255, 0)',
  'rgba(0, 191, 255, 0.45)',
  'rgba(0, 255, 128, 0.55)',
  'rgba(255, 255, 0, 0.68)',
  'rgba(255, 69, 0, 0.8)',
  'rgba(255, 0, 0, 0.88)',
]

/**
 * 热度斑块半径 = 该分区地理半径 × 这个系数。
 *
 * 取 1.0 会让斑块把整个分区盖住，底下的管段和设备看不清；
 * 取太小又退化成"一个点"，重新变成"漏就发生在这里"的误导。
 * 0.7 是折中：读起来是"这个片区偏高"，同时管网仍然可见。
 */
const HEAT_RADIUS_RATIO = 0.7

function resolveNodeCoordinate(zoneId: number, nodeId: string): [number, number] {
  if (nodeId.toUpperCase().startsWith('SRC-')) return snapToNode(...resolveZoneCenter(zoneId))
  return resolveDevicePlacement(zoneId, nodeId)
}

/**
 * 把一个「不属于任何设备」的坐标吸附到最近的**管网节点**。
 *
 * 只用于分区中心、无设备归属的漏点这类兜底场景。设备本身走
 * resolveDevicePlacement —— 它们的落点由烘焙好的节点映射决定，
 * 不会再有「被 clamp 到管网边缘」的问题。
 */
function snapToNode(lng: number, lat: number): [number, number] {
  return nearestNode(lng, lat) ?? [lng, lat]
}

/** 匹配设备号（DC01-IN / XC02-TA / NC03-NO 这类） */
const DEVICE_ID_RE = /[A-Z]{2}\d{2}-[A-Z]{2}/g

/**
 * 漏点落点。
 *
 * 后端是按**旧的**设备逻辑坐标插值算出 leakPoint.lng/lat 的；设备改挂管网
 * 节点后这些坐标已经失效（奉化片区整体北移了约 300 m）。这里把漏点在旧
 * A-B 连线上的投影比例 t 求出来，再套用到 A、B 两台设备**新**的节点位置上，
 * 保住「漏点落在两台噪声仪之间」这个语义。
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
  if (anchored.length === 0) return snapToNode(p.lng, p.lat)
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
 * 压力 → 颜色。标定统一在 `utils/pressureColor.ts`（与 3D 大屏同一套）。
 *
 * 改之前这里是 `t = press / 1.6` 三档，而实际压力只有 0.18~0.55 MPa，
 * t 全落在 0.11~0.34 → 全部命中最低色档 `#313695` 深蓝，等于没上色。
 */
function pressureColor(press: number | null | undefined): string {
  return pressureColorCss(press)
}

function flowWidth(flow: number | null | undefined): number {
  const v = flow ?? 0
  return Math.min(8, Math.max(2, 2 + v / 50))
}

function deviceColor(type: number): string {
  const colors: Record<number, string> = { 1: '#185fa5', 2: '#722ed1', 3: '#d97706', 4: '#16a34a' }
  return colors[type] ?? '#64748b'
}

function affectedStatus(deviceId: string): string | undefined {
  return props.emergencyResult?.affectedDevices.find((d) => d.deviceId === deviceId)?.status
}

/**
 * 推演进行中时，业务管段退成「背景管网」用的颜色。
 *
 * 为什么需要：应急图层的红 `#dc2626` / 琥珀 `#d97706` 与业务管段的红 `#d73027` /
 * 琥珀 `#fdae61` 几乎同色，两层同时高饱和时**根本分不出哪条是爆管**。
 * 退成半透明石板灰后，业务管段读作背景，应急着色才能跳出来。
 */
const MUTED_PIPE_COLOR = 'rgba(120, 132, 152, 0.5)'

/** 推演是否正在展示（决定业务管段要不要压暗） */
function emergencyActive(): boolean {
  return !!effectiveLayers.value.showEmergency && !!props.emergencyResult
}

/**
 * 漏损热力权重：**绝对口径**，按产销差率与阈值的相对位置分档。
 *
 * ⚠️ 早期版本用的是 min-max 相对归一化 `(rate - min) / (max - min)`，问题很严重：
 * 三个分区**都在正常范围**（3.0 / 3.5 / 4.0%，阈值 10%）时，
 * 最差的那个仍然拿到 `weight = 1.0` —— **正常工况下热力图照样一片红**，
 * 看图的人会以为哪里在漏。相对排名只回答"谁比谁高"，回答不了"高到要不要管"。
 *
 * 现在按产销差率本身定档（`threshold` 来自后端 `dma_stat_config`，不硬编码 ——
 * 它可以通过 `PUT /api/dma/config` 改，写死会跟配置悄悄脱节）：
 *
 * ```
 *   ≤ 0.6×阈值（健康线，10% → 6%）→ 0.56     保留可见的冷色
 *   健康线 ~ 阈值                  → 0.56~0.7  冷色渐变
 *   > 阈值                         → 0.7~1.0   超标，越超越红
 * ```
 */
function resolveHeatWeights(
  records: RecentBalanceResult['records'],
  threshold: number,
): globalThis.Map<number, number> {
  const healthy = threshold * 0.6
  const weights = new globalThis.Map<number, number>()
  for (const r of records) {
    const rate = r.balanceRate
    let weight = 0
    if (rate != null && !Number.isNaN(rate)) {
      weight = 0.56
      if (rate > threshold) {
        // 超标：0.7 起步，超得越多越红，到 2 倍阈值封顶
        weight = Math.min(1, 0.7 + ((rate - threshold) / threshold) * 0.3)
      } else if (rate > healthy) {
        // 健康线到阈值之间：0.25~0.7 线性渐变
        weight = 0.56 + ((rate - healthy) / (threshold - healthy)) * 0.14
      }
    }
    weights.set(r.zoneId, weight)
  }
  return weights
}

function errorCirclePolygon(lng: number, lat: number, radiusM: number): Polygon {
  const ring: number[][] = []
  for (let i = 0; i <= 64; i++) {
    const angle = (i / 64) * Math.PI * 2
    const dx = radiusM * Math.cos(angle)
    const dy = radiusM * Math.sin(angle)
    const dLng = dx / (111320 * Math.cos((lat * Math.PI) / 180))
    const dLat = dy / 111320
    ring.push(fromLonLat([lng + dLng, lat + dLat]) as unknown as number[])
  }
  return new Polygon([ring as unknown as number[][]])
}

function buildPipeLayer(): VectorLayer<VectorSource> {
  const segments = props.pipeSegments ?? []
  const features: Feature[] = []
  // 推演进行中 → 业务管段压暗成背景，把视觉重心让给应急着色（见 MUTED_PIPE_COLOR）。
  // 采集整体停摆（读数全部过期）时同样压暗：否则管网会继续显示**冻结的压力配色**，
  // 看起来像数据还在流动。
  const muted = emergencyActive() || feedDown()

  if (segments.length > 0) {
    for (const seg of segments) {
      const color = muted
        ? MUTED_PIPE_COLOR
        : effectiveLayers.value.showPressure
          ? pressureColor(seg.avgPress)
          : '#69b1ff'
      const width = muted ? 2 : effectiveLayers.value.showFlow ? flowWidth(seg.avgFlow) : 3
      // 沿历史管网走线：两端设备都挂在管网节点上，树上的路径唯一，
      // 折线画出来就是真实管道的形状（不再是横穿管网的两点直线）。
      // 拿不到映射时退回「两端节点直线」，保证图层不空。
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
      features.push(
        new Feature({
          geometry: new LineString(line.map((c) => fromLonLat(c))),
          style: new Style({
            stroke: new Stroke({
              color,
              width,
              lineCap: 'round',
              lineJoin: 'round',
            }),
          }),
        }),
      )
    }
  } else {
    const zoneIds = [...new Set(props.devices.map((d) => d.zoneId))]
    zoneIds.forEach((zoneId) => {
      // 兑底分支：分区中心、设备端都贴到管网节点，线才不会悬空
      const center = snapToNode(...resolveZoneCenter(zoneId))
      props.devices
        .filter((d) => d.zoneId === zoneId)
        .forEach((d) => {
          const end = resolveDevicePlacement(d.zoneId, d.deviceId)
          const reading = telemetryMap.value.get(d.deviceId)
          features.push(
            new Feature({
              geometry: new LineString([fromLonLat(center), fromLonLat(end)]),
              style: new Style({
                stroke: new Stroke({
                  color: muted
                    ? MUTED_PIPE_COLOR
                    : effectiveLayers.value.showPressure
                      ? pressureColor(reading?.avgPress)
                      : '#69b1ff',
                  width: muted
                    ? 2
                    : effectiveLayers.value.showFlow
                      ? flowWidth(reading?.avgFlow)
                      : 2,
                  // 压暗成背景时改用实线：虚线是应急图层用来区分停水/隔离的语义
                  lineDash: muted ? undefined : [6, 4],
                }),
              }),
            }),
          )
        })
    })
  }

  return new VectorLayer({
    source: new VectorSource({ features }),
    style: (f) => f.get('style') as Style,
    zIndex: 2,
  })
}

function buildDeviceLayer(): VectorLayer<VectorSource> {
  const features = props.devices.map((d) => {
    const coord = resolveDevicePlacement(d.zoneId, d.deviceId)
    const aff = affectedStatus(d.deviceId)
    const reading = telemetryMap.value.get(d.deviceId)
    // 读数过期（采集已停）→ 显示成"离线"。不能继续显示冻结的压力值/压力配色 ——
    // 那看起来像系统还在正常工作。爆管/停水的应急态优先级更高，不被离线态盖掉。
    //
    // ⚠ 用前端自己按 collectTime 算，**不要**只看后端的 `reading.stale`：
    // telemetry 优先取 WebSocket 快照，而 WS 只在有新读数时才广播 ——
    // 采集一停就不再广播，那个标志会永远停在最后一次的 false。详见 utils/freshness.ts。
    const stale = isReadingStale(reading)
    let fillColor = d.deviceStatus ? deviceColor(d.deviceType) : '#bfbfbf'
    let radius = 7
    if (aff === 'DAMAGED') {
      fillColor = '#dc2626'
      radius = 10
    } else if (aff === 'OUTAGE') {
      fillColor = '#d97706'
      radius = 9
    } else if (stale) {
      fillColor = '#bfbfbf'
      radius = 6
    }
    const strokeColor = aff
      ? '#a8071a'
      : stale
        ? '#d9d9d9'
        : effectiveLayers.value.showPressure
          ? pressureColor(reading?.avgPress)
          : '#fff'

    const label = aff === 'DAMAGED'
      ? '损'
      : stale
        ? '离'
        : effectiveLayers.value.showPressure && reading?.avgPress != null
          ? reading.avgPress.toFixed(2)
          : d.deviceTypeName?.charAt(0) ?? '设'
    const labelColor = stale && !aff ? '#595959' : '#fff'

    return new Feature({
      geometry: new Point(fromLonLat(coord)),
      device: d,
      style: new Style({
        image: new Circle({
          radius,
          fill: new Fill({ color: fillColor }),
          stroke: new Stroke({
            color: strokeColor,
            width: aff || (!stale && effectiveLayers.value.showPressure) ? 3 : 2,
          }),
        }),
        text: new Text({
          text: label,
          font: aff ? 'bold 10px sans-serif' : '9px sans-serif',
          fill: new Fill({ color: labelColor }),
        }),
      }),
    })
  })

  return new VectorLayer({
    source: new VectorSource({ features }),
    style: (f) => f.get('style') as Style,
    zIndex: 5,
  })
}

/** 单条读数是否过期（设备号版）：前端按 collectTime 自算，或后端已标 stale */
function readingIsStale(deviceId: string): boolean {
  return isReadingStale(telemetryMap.value.get(deviceId))
}

/** "哪些设备离线"的签名 —— 只有它变了才需要重建图层 */
function stalenessSignatureOf(): string {
  return (props.devices ?? []).map((d) => (readingIsStale(d.deviceId) ? '1' : '0')).join('')
}

/** 采集链路是否整体停摆（判定口径见 utils/freshness.ts 的 allReadingsStale） */
function feedDown(): boolean {
  return allReadingsStale((props.devices ?? []).map((d) => d.deviceId), telemetryMap.value)
}

/**
 * 定时重算设备图层的"离线"态。
 *
 * <p>为什么需要定时器：设备/管段图层平时只在 props 变化时重建（见文件末尾的 watch），
 * 而**采集停掉之后 props 就不再变了** —— 没有这个定时器，
 * "时间流逝导致读数过期"这件事永远传不到界面上，设备会一直显示最后一次的读数，
 * 看起来像系统还在正常工作。</p>
 *
 * <p>用签名比对（和 syncHeatmapLayers 同一思路）：只有"哪些设备离线"真的变了才重建，
 * 平时几乎零开销。30 秒一次足够 —— TTL 是 300 秒量级，不需要秒级精度。</p>
 */
function syncStaleness(): void {
  if (!map) return
  const signature = stalenessSignatureOf()
  if (signature === stalenessSignature) return
  stalenessSignature = signature

  removeLayer(deviceLayer)
  removeLayer(pipeLayer)
  deviceLayer = null
  pipeLayer = null
  const layers = effectiveLayers.value
  if (layers.showPressure || layers.showFlow || props.mode !== 'heatmap') {
    pipeLayer = buildPipeLayer()
    map.addLayer(pipeLayer)
  }
  if (props.mode !== 'heatmap') {
    deviceLayer = buildDeviceLayer()
    map.addLayer(deviceLayer)
  }
}

/**
 * 该分区管网的地理半径（米）—— 取所有管段端点相对其质心的最大距离。
 *
 * 产销差是**分区级**指标，热度斑块的大小就该≈这个分区的范围。
 * 固定 28px 有两个毛病：① 三个分区面积不同却画一样大；
 * ② 像素半径随缩放变化 —— 同一份数据放大后覆盖的地理范围就变小了，
 * 看起来像是"漏损范围缩小了"，其实什么也没变。
 */
function zoneExtentRadiusM(zoneId: number): number {
  // 用**设备实际落点**而不是 pipeSegments 的经纬度：后者是后端的逻辑坐标，
  // 而图上设备和管段走的是烘焙后的历史管网坐标（resolveDevicePlacement），
  // 两套坐标不是一回事。半径要匹配"屏幕上看到的分区范围"，就得用落点算。
  const pts: [number, number][] = (props.devices ?? [])
    .filter((d) => d.zoneId === zoneId)
    .map((d) => resolveDevicePlacement(d.zoneId, d.deviceId))
  if (pts.length < 2) return 350
  const cx = pts.reduce((s, p) => s + p[0], 0) / pts.length
  const cy = pts.reduce((s, p) => s + p[1], 0) / pts.length
  const mPerLng = 111320 * Math.cos((cy * Math.PI) / 180)
  let maxD = 0
  for (const [x, y] of pts) {
    maxD = Math.max(maxD, Math.hypot((x - cx) * mPerLng, (y - cy) * 110850))
  }
  return Math.max(150, maxD)
}

/** 把「米」换算成当前缩放下的像素半径 */
function heatRadiusPx(radiusM: number): number {
  const res = map?.getView().getResolution() ?? 1
  return Math.max(6, radiusM / res)
}

/** 缩放后重算像素半径，保证热度斑块覆盖的地理范围**不随缩放变化** */
function refreshHeatRadius(): void {
  for (const layer of heatmapLayers) {
    const radiusM = Number(layer.get('radiusM') ?? 0)
    if (radiusM <= 0) continue
    const px = heatRadiusPx(radiusM)
    layer.setRadius(px)
    layer.setBlur(px * 1.1)
  }
}

/**
 * 产销差热度图层：**每个分区一层**。
 *
 * Heatmap 的 `radius` 是图层级参数，想按分区给不同半径只能拆层。
 * 每层只放一个热源（挂在该分区**进水表**所在节点 —— 分区在管网上的入口），
 * 半径按该分区管网的**地理范围**算，并在缩放时重算（见 `refreshHeatRadius`）。
 * 采样不足的分区只绘灰色标记，避免把缺数据当成正常。
 */
function heatCoordinate(zoneId: number) {
  const inlet = props.devices.find((d) => d.zoneId === zoneId && d.deviceId.endsWith('-IN'))
  return inlet
    ? resolveDevicePlacement(inlet.zoneId, inlet.deviceId)
    : snapToNode(...resolveZoneCenter(zoneId))
}

function buildHeatmapLayers(records: RecentBalanceResult['records']): Heatmap[] {
  const weights = resolveHeatWeights(records, Math.max(props.balanceRateThreshold ?? 10, 0.01))
  const layers: Heatmap[] = []

  for (const r of records) {
    const weight = weights.get(r.zoneId) ?? 0
    if (weight <= 0) continue

    const feature = new Feature({ geometry: new Point(fromLonLat(heatCoordinate(r.zoneId))) })
    feature.set('weight', weight)

    const radiusM = zoneExtentRadiusM(r.zoneId) * HEAT_RADIUS_RATIO
    const px = heatRadiusPx(radiusM)
    const layer = new Heatmap({
      source: new VectorSource({ features: [feature] }),
      radius: px,
      blur: px * 1.1,
      weight: (f) => f.get('weight') ?? 0,
      gradient: r.isOverLimit ? LEAK_HEAT_GRADIENT : ['#dbeafe', '#60a5fa', '#2563eb'],
      zIndex: 3,
    })
    layer.set('radiusM', radiusM)
    layers.push(layer)
  }
  return layers
}

/**
 * 同步产销差热度图层：**数据没变就不动**。
 *
 * 热力图只依赖产销差数据 + 阈值，与 5 秒一次的遥测无关。
 * 早期把它放在  里每帧重建，实测会间歇性整层不渲染
 * （删了再加以外，OL 的 Heatmap 渲染器还要重新累积密度基准）。
 * 这里用签名比对：只有产销差率/阈值真的变了才重建。
 */
function buildHeatMarkers(records: RecentBalanceResult['records']) {
  const features = records.map((r) => {
    const point = new Feature(new Point(fromLonLat(heatCoordinate(r.zoneId))))
    const color = r.balanceRate == null ? '#64748b' : r.isOverLimit ? '#b91c1c' : '#1d4ed8'
    point.setStyle(new Style({
      image: new Circle({
        radius: r.isOverLimit ? 15 : 8,
        fill: new Fill({ color: 'rgba(255,255,255,0.86)' }),
        stroke: new Stroke({ color, width: 3 }),
      }),
      text: new Text({
        text: r.balanceRate == null
          ? `${r.zoneName} · 采样不足`
          : `${r.zoneName} · ${r.balanceRate.toFixed(2)}%`,
        offsetY: -25,
        font: '600 13px sans-serif',
        fill: new Fill({ color }),
        stroke: new Stroke({ color: '#ffffff', width: 4 }),
      }),
    }))
    return point
  })
  return new VectorLayer({ source: new VectorSource({ features }), zIndex: 6, declutter: true })
}

function syncHeatmapLayers(): void {
  if (!map) return
  const layers = effectiveLayers.value
  const records = props.balanceRecords ?? []

  if (!layers.showHeatmap || !records.length) {
    for (const layer of heatmapLayers) removeLayer(layer)
    if (heatMarkerLayer) removeLayer(heatMarkerLayer)
    heatMarkerLayer = null
    heatmapLayers = []
    heatmapSignature = ''
    return
  }

  const signature = JSON.stringify([
    props.balanceRateThreshold,
    records.map((r) => [r.zoneId, r.zoneName, r.balanceRate, r.isOverLimit, heatCoordinate(r.zoneId)]),
  ])
  if (signature === heatmapSignature) return

  for (const layer of heatmapLayers) removeLayer(layer)
  if (heatMarkerLayer) removeLayer(heatMarkerLayer)
  heatmapLayers = buildHeatmapLayers(records)
  for (const layer of heatmapLayers) map.addLayer(layer)
  heatMarkerLayer = buildHeatMarkers(records)
  map.addLayer(heatMarkerLayer)
  heatmapSignature = signature
}

function buildLeakLayer(points: LeakPoint[]): VectorLayer<VectorSource> {
  const features: Feature[] = []
  for (const p of points) {
    // 漏点落点见 leakCoord：把后端按旧坐标算出的插值比例，套用到两台设备
    // 新的节点位置上，与吸附后的设备/管段保持一致
    const [leakLng, leakLat] = leakCoord(p)
    features.push(
      new Feature({
        geometry: errorCirclePolygon(leakLng, leakLat, p.errorRadiusM),
        style: new Style({
          fill: new Fill({ color: 'rgba(255, 77, 79, 0.15)' }),
          stroke: new Stroke({ color: '#dc2626', width: 2, lineDash: [4, 4] }),
        }),
      }),
    )
    features.push(
      new Feature({
        geometry: new Point(fromLonLat([leakLng, leakLat])),
        leak: p,
        style: new Style({
          image: new Circle({
            radius: 8,
            fill: new Fill({ color: '#dc2626' }),
            stroke: new Stroke({ color: '#fff', width: 2 }),
          }),
          text: new Text({
            text: '漏',
            font: 'bold 11px sans-serif',
            fill: new Fill({ color: '#fff' }),
            offsetY: 1,
          }),
        }),
      }),
    )
  }
  return new VectorLayer({
    source: new VectorSource({ features }),
    style: (f) => f.get('style') as Style,
    zIndex: 6,
  })
}

/**
 * AI 疑似漏损管段高亮。
 *
 * 洋红 #eb2f96 是刻意选的：底图压力着色用蓝→橙→红、应急层用红/琥珀/石板灰，
 * 这一层要和它们全部拉开，否则答辩时没人分得清「算法怀疑」和「已经确认爆管」。
 * 得分越高画得越粗越实：第一名实线，其余虚线，一眼看出候选排序。
 */
const AI_LEAK_COLOR = '#eb2f96'
const AI_LEAK_CASING = 'rgba(255, 255, 255, 0.85)'
/* 声学精定位配色：青绿，与 AI 管段的品红拉开 —— 两级结论的确定性不同，同色会误导 */
const ACOUSTIC_COLOR = '#0e9384'
const ACOUSTIC_CASING = 'rgba(255, 255, 255, 0.9)'

/**
 * AI 疑似管段的绘制路径。
 *
 * ⚠ **必须走 `deviceRoute`（历史管网走线），不要改用管段自身的 fromLng/toLng。**
 *
 * 全图的设备落点走的是**烘焙历史网坐标**（`device_nodes.json` → `pipes_web.json`
 * → `geo.transformOldPipeCoord`），而 `pipeSegments` 里的 fromLng/toLng 是后端的
 * **逻辑合成坐标**，两者实测差 48~559 m（海曙：IN 48 m、TB 142 m、NO 296 m、
 * PA 331 m、TA 475 m、PB 559 m）。
 * 一旦改成用逻辑坐标画，品红会整体飘到离设备标记几百米的地方；
 * 业务管段图层（`buildPipeLayer`）也是因为这个原因才走 `deviceRoute`。
 *
 * 反过来要注意：`buildAcousticLayer` 已经按同一约定改为沿走线绘制 + 沿走线插值落点，
 * 三层（业务 / AI 疑似 / 声学）现在共用一套几何。
 */
function aiLeakRoute(pipe: AiLeakPipe): [number, number][] {
  if (pipe.fromNode && pipe.toNode) {
    const route = deviceRoute(pipe.fromNode, pipe.toNode)
    if (route.length >= 2) return route
  }
  if (pipe.fromLng == null || pipe.toLng == null) return []
  return [[pipe.fromLng, pipe.fromLat ?? 0], [pipe.toLng, pipe.toLat ?? 0]]
}

/** 该纬度处两点间的近似米距（经度按 cos(lat) 收缩，避免东西向被高估） */
function geoDistanceM(a: [number, number], b: [number, number]): number {
  const lat = ((a[1] + b[1]) / 2) * (Math.PI / 180)
  return Math.hypot((b[0] - a[0]) * 111320 * Math.cos(lat), (b[1] - a[1]) * 110850)
}

/**
 * 沿折线按**物理里程**取点，fraction ∈ [0,1]。
 *
 * 必须按米算而不是按度数算：该纬度处 1° 经度 ≈ 96.6 km、1° 纬度 ≈ 110.9 km，
 * 相差 15%，直接用 hypot(Δlng, Δlat) 会把落点沿走线推偏。
 */
function pointAlongRoute(
  route: [number, number][],
  fraction: number,
): [number, number] | null {
  if (route.length === 0) return null
  if (route.length === 1) return route[0]
  const spans: number[] = []
  let total = 0
  for (let i = 1; i < route.length; i++) {
    const d = geoDistanceM(route[i - 1], route[i])
    spans.push(d)
    total += d
  }
  if (total <= 1e-6) return route[0]
  let target = Math.min(Math.max(fraction, 0), 1) * total
  for (let i = 0; i < spans.length; i++) {
    if (target > spans[i]) {
      target -= spans[i]
      continue
    }
    const t = spans[i] === 0 ? 0 : target / spans[i]
    return [
      route[i][0] + (route[i + 1][0] - route[i][0]) * t,
      route[i][1] + (route[i + 1][1] - route[i][1]) * t,
    ]
  }
  return route[route.length - 1]
}

/** 折线的中点（按累计长度取半），标签才不会跑到管段尽头 */
function routeMidpoint(route: [number, number][]): [number, number] {
  return pointAlongRoute(route, 0.5) ?? route[0]
}

function buildAiLeakLayer(pipes: AiLeakPipe[]): VectorLayer<VectorSource> {
  const features: Feature[] = []
  for (const pipe of pipes) {
    const route = aiLeakRoute(pipe)
    if (route.length < 2) continue
    const line = route.map((c) => fromLonLat(c))
    const top = pipe.rank === 1
    const width = 2.5 + 3.5 * pipe.score
    // 白色护城河：压在任何底图上都能跳出来，不靠调高自己的饱和度
    features.push(
      new Feature({
        geometry: new LineString(line),
        style: new Style({
          stroke: new Stroke({ color: AI_LEAK_CASING, width: width + 3.5, lineCap: 'round', lineJoin: 'round' }),
        }),
      }),
    )
    features.push(
      new Feature({
        geometry: new LineString(line),
        aiLeak: pipe,
        style: new Style({
          stroke: new Stroke({
            color: AI_LEAK_COLOR,
            width,
            lineDash: top ? undefined : [9, 5],
            // ⚠ 虚线必须用 butt 端头。用 round 时圆头会向两端各外扩 宽度/2，
            // 而线宽 = 2.5 + 3.5×score，score ≥ 0.71 时宽度就 ≥ 5px，
            // 正好把 [9,5] 的 5px 空档填满 —— 次级候选全部看着像实线，
            // 只有 score 极低的（如 0.126 → 宽 2.9px）才露得出虚线。
            // 图例里"AI 次级候选"用的是 CSS dashed，也是平头，改后与图例一致。
            lineCap: top ? 'round' : 'butt',
            lineJoin: 'round',
          }),
        }),
      }),
    )
    if (top) {
      const [mx, my] = routeMidpoint(route)
      features.push(
        new Feature({
          geometry: new Point(fromLonLat([mx, my])),
          style: new Style({
            text: new Text({
              text: `AI 疑似 ${pipe.pipeNo}${pipe.confidence != null ? ` · ${(pipe.confidence * 100).toFixed(0)}%` : ''}`,
              font: 'bold 11px sans-serif',
              fill: new Fill({ color: '#fff' }),
              backgroundFill: new Fill({ color: 'rgba(175, 28, 117, 0.92)' }),
              padding: [3, 6, 3, 6],
              // 抬到声学标签（offsetY -20）之上：两层现在画在同一条走线上，
              // 同高度会互相压住，看不全"AI 怀疑"和"声学确认"两条结论
              offsetY: -42,
              overflow: true,
            }),
          }),
        }),
      )
    }
  }
  return new VectorLayer({
    source: new VectorSource({ features }),
    style: (f) => f.get('style') as Style,
    // 业务管线 2 / 设备 5 / 声波漏点 6 / 应急 7 —— 夹在漏点与应急之间
    zIndex: 6.5,
  })
}

/**
 * 声学相关定位图层：在管段对应里程处标出**精确漏点**。
 *
 * 与 AI 疑似管段图层是两级互补关系，所以配色刻意拉开：
 * AI 管段用品红（#eb2f96，表示「可能是这几条」），
 * 声学用青绿（#0e9384，表示「就这个点」）。同色会让人分不清哪条结论更硬。
 *
 * ⚠ 管段与落点都**沿历史管网走线**画，和业务管段、AI 疑似管段用同一套几何。
 *
 * 早先这里用的是 `pipeSegments` 的 fromLng/toLng 两点直线，后端也按那两个点插值落点。
 * 问题是那两个点是后端的**逻辑合成坐标**，而图上设备/管段走的是**烘焙历史网坐标**，
 * 实测两者差 48~559 m（海曙：IN 48 m、TB 142 m、NO 296 m、PA 331 m、TA 475 m、PB 559 m）。
 * 结果同一根 P-8 被画成两条互不相干的线：品红沿走线、青绿是一条飘在旁边的斜线，
 * 看图的人只会问"到底哪条才是 P-8"。
 *
 * 现在落点改为沿**同一条走线**按 `positionM / lengthM` 插值（见 `pointAlongRoute`），
 * 标记依然严丝合缝压在线上。
 */
function buildAcousticLayer(items: AcousticLocation[]): VectorLayer<VectorSource> {
  const byPipe = new globalThis.Map<string, GisPipeSegment>()
  for (const segment of props.pipeSegments ?? []) {
    byPipe.set(segment.pipeId, segment)
  }

  const features: Feature[] = []
  for (const item of items) {
    const segment = byPipe.get(item.pipeNo)

    let route: [number, number][] = []
    if (segment) {
      route = deviceRoute(segment.fromNode, segment.toNode)
      if (route.length < 2
          && segment.fromLng != null && segment.fromLat != null
          && segment.toLng != null && segment.toLat != null) {
        route = [[segment.fromLng, segment.fromLat], [segment.toLng, segment.toLat]]
      }
    }

    // 先把这条管段整条描出来：只画一个点的话，看图的人不知道它在哪条管上
    if (route.length >= 2) {
      const line = route.map((c) => fromLonLat(c))
      features.push(
        new Feature({
          geometry: new LineString(line),
          style: new Style({
            stroke: new Stroke({
              color: ACOUSTIC_CASING,
              width: 11,
              lineCap: 'round',
              lineJoin: 'round',
            }),
          }),
        }),
      )
      features.push(
        new Feature({
          geometry: new LineString(line),
          style: new Style({
            stroke: new Stroke({ color: ACOUSTIC_COLOR, width: 6, lineCap: 'round' }),
          }),
        }),
      )
    }

    // 落点沿同一条走线按里程插值；走线或管长缺失时才退回后端算好的 lng/lat
    let position: [number, number] | null = null
    const lengthM = segment?.lengthM ?? null
    if (route.length >= 2 && lengthM != null && lengthM > 1e-6) {
      position = pointAlongRoute(route, item.positionM / lengthM)
    }
    if (!position && Number.isFinite(item.lng) && Number.isFinite(item.lat)) {
      position = [item.lng, item.lat]
    }
    if (!position) continue

    features.push(
      new Feature({
        geometry: new Point(fromLonLat(position)),
        acousticLocation: item,
        style: new Style({
          image: new Circle({
            radius: 7,
            fill: new Fill({ color: ACOUSTIC_COLOR }),
            stroke: new Stroke({ color: '#fff', width: 3 }),
          }),
          text: new Text({
            text: `声学定位 ${item.pipeNo} · ${item.positionM.toFixed(1)} m`
              + ` · ${(item.confidence * 100).toFixed(0)}%`,
            font: 'bold 11px sans-serif',
            offsetY: -20,
            fill: new Fill({ color: '#fff' }),
            backgroundFill: new Fill({ color: 'rgba(6, 95, 84, 0.92)' }),
            padding: [3, 6, 3, 6],
          }),
        }),
      }),
    )
  }

  return new VectorLayer({
    source: new VectorSource({ features }),
    // ⚠ 必须显式给出这个 style 函数：要素是构造时用 `style` 属性挂上去的，
    // 不在这里取出来，图层就会退化成 OL 的默认样式（细蓝线 + 小蓝点），
    // 看起来"图层加了但没画出来"。本文件其它图层都有这一行。
    style: (f) => f.get('style') as Style,
    zIndex: 11,
  })
}

function buildEmergencyPipeLayer(result: BurstSimulateResponse): VectorLayer<VectorSource> {
  const features = result.affectedSegments
    .filter((seg) => {
      // 虚拟水源管段（SYN-SRC-*）不画：它是 NetworkTopologyLoader 加载时合成的、
      // 不在 pipe_topology 里，落到地图上只能拿分区中心兜底，画出来是一条位置
      // 没有意义的短线。「进水总阀已关」这条信息由抽屉里的关阀清单承载。
      return !seg.fromNode.toUpperCase().startsWith('SRC-')
        && !seg.toNode.toUpperCase().startsWith('SRC-')
    })
    .map((seg) => {
    // 与业务管段同一套走线：沿历史管网折线画，而不是两端直连 ——
    // 推演时两层线会同时出现，走线风格不一致会让画面更难看懂。
    // 拿不到映射时（例如 VIRTUAL-BURST 的虚拟管段）退回两端节点直线，保证图层不空。
    const route = deviceRoute(seg.fromNode, seg.toNode)
    const line: [number, number][] = route.length >= 2
      ? route
      : [
          resolveNodeCoordinate(seg.zoneId, seg.fromNode),
          resolveNodeCoordinate(seg.zoneId, seg.toNode),
        ]
    let color = '#d97706'
    let width = 4
    let dash: number[] | undefined = [8, 4]
    if (seg.status === 'BURST') {
      color = '#dc2626'
      width = 6
      dash = undefined
    } else if (seg.status === 'ISOLATED') {
      color = '#64748b'
      width = 3
    }
    return new Feature({
      geometry: new LineString(line.map((c) => fromLonLat(c))),
      style: new Style({
        stroke: new Stroke({ color, width, lineDash: dash, lineCap: 'round', lineJoin: 'round' }),
      }),
    })
  })
  return new VectorLayer({
    source: new VectorSource({ features }),
    style: (f) => f.get('style') as Style,
    zIndex: 7,
  })
}

function buildOutageZoneLayer(result: BurstSimulateResponse): VectorLayer<VectorSource> {
  const features: Feature[] = []
  const pad = 0.0012
  result.outageScopes.forEach((scope) => {
    const coords = scope.outageNodeIds
      .map((nodeId) => resolveNodeCoordinate(scope.zoneId, nodeId))
      .filter((c) => c[0] != null)
    if (coords.length < 2) return
    const lngs = coords.map((c) => c[0])
    const lats = coords.map((c) => c[1])
    const ring = [
      [Math.min(...lngs) - pad, Math.min(...lats) - pad],
      [Math.max(...lngs) + pad, Math.min(...lats) - pad],
      [Math.max(...lngs) + pad, Math.max(...lats) + pad],
      [Math.min(...lngs) - pad, Math.max(...lats) + pad],
      [Math.min(...lngs) - pad, Math.min(...lats) - pad],
    ].map((c) => fromLonLat(c as [number, number]))
    features.push(new Feature({ geometry: new Polygon([ring]) }))
  })
  return new VectorLayer({
    source: new VectorSource({ features }),
    style: new Style({
      fill: new Fill({ color: 'rgba(255, 77, 79, 0.18)' }),
      stroke: new Stroke({ color: '#dc2626', width: 2, lineDash: [4, 4] }),
    }),
    zIndex: 4,
  })
}

function removeLayer(layer: BaseLayer | null) {
  if (map && layer) map.removeLayer(layer)
}

function applyEmergencyLayers() {
  removeLayer(emergencyPipeLayer)
  removeLayer(outageZoneLayer)
  emergencyPipeLayer = null
  outageZoneLayer = null
  if (!effectiveLayers.value.showEmergency || !props.emergencyResult) return
  outageZoneLayer = buildOutageZoneLayer(props.emergencyResult)
  emergencyPipeLayer = buildEmergencyPipeLayer(props.emergencyResult)
  map?.addLayer(outageZoneLayer)
  map?.addLayer(emergencyPipeLayer)
}

function refreshLayers() {
  if (!map) return
  removeLayer(pipeLayer)
  removeLayer(deviceLayer)
  // 热力层**不在这里删**：它只依赖产销差数据，跟着每 5 秒的遥测重建会
  // 反复「删了再加」，实测会让它间歇性不渲染。交给 syncHeatmapLayers 按数据变化处理。
  removeLayer(leakLayer)
  removeLayer(aiLeakLayer)
  removeLayer(acousticLayer)
  pipeLayer = null
  deviceLayer = null
  leakLayer = null
  aiLeakLayer = null
  acousticLayer = null

  const layers = effectiveLayers.value
  if (layers.showPressure || layers.showFlow || props.mode !== 'heatmap') {
    pipeLayer = buildPipeLayer()
    map.addLayer(pipeLayer)
  }
  if (props.mode !== 'heatmap') {
    deviceLayer = buildDeviceLayer()
    map.addLayer(deviceLayer)
  }
  syncHeatmapLayers()
  if (layers.showLeakPoints && props.leakPoints?.length) {
    leakLayer = buildLeakLayer(props.leakPoints)
    map.addLayer(leakLayer)
  }
  if (layers.showAiLeakPipes && props.aiLeakPipes?.length) {
    aiLeakLayer = buildAiLeakLayer(props.aiLeakPipes)
    map.addLayer(aiLeakLayer)
  }
  // 声学图层压在 AI 管段之上：它是更确定的结论，不该被候选线盖住
  if (layers.showAcoustic && props.acousticLocations?.length) {
    acousticLayer = buildAcousticLayer(props.acousticLocations)
    map.addLayer(acousticLayer)
  }
  applyEmergencyLayers()
  fitToPipes()
  // 刚才已按当前状态重建过设备/管段图层，把签名对齐，
  // 免得 syncStaleness 下一次又白重建一遍
  stalenessSignature = stalenessSignatureOf()
}

/**
 * 首次拿到管段数据时把视图缩放到管网实际范围。
 * 数据库 pipe_topology 的 15 段管段跨度约 2 km，固定 zoom=14 会让管网挤成一小团。
 * 历史底网加载后范围会更大，一并框进来。
 */
function fitToPipes() {
  if (!map || hasFittedToPipes) return
  const segments = props.pipeSegments ?? []
  if (!segments.length && !props.devices.length) return

  let minLng = Infinity
  let minLat = Infinity
  let maxLng = -Infinity
  let maxLat = -Infinity
  const extend = (lng: number, lat: number) => {
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return
    minLng = Math.min(minLng, lng)
    minLat = Math.min(minLat, lat)
    maxLng = Math.max(maxLng, lng)
    maxLat = Math.max(maxLat, lat)
  }

  // 设备现在落在管网节点上，按它们的**实际落点**框视野。
  // 管段沿管网走线、落在底网范围内，已被下面的 baseNetBBox 覆盖，
  // 所以不再用后端返回的旧逻辑坐标（那套坐标已经和实际渲染位置对不上了）。
  for (const d of props.devices) {
    const c = resolveDevicePlacement(d.zoneId, d.deviceId)
    extend(c[0], c[1])
  }
  if (baseNetBBox) {
    extend(baseNetBBox.minLng, baseNetBBox.minLat)
    extend(baseNetBBox.maxLng, baseNetBBox.maxLat)
  }
  if (!Number.isFinite(minLng)) return

  // 3857 是单调投影，取经纬度角点再换算即可
  const [minX, minY] = fromLonLat([minLng, minLat])
  const [maxX, maxY] = fromLonLat([maxLng, maxLat])

  hasFittedToPipes = true
  map.getView().fit([minX, minY, maxX, maxY], {
    padding: [70, 70, 70, 70],
    maxZoom: 17,
    duration: 500,
  })
}

/**
 * 加载历史管网底网（离线烘焙 503 段）。
 *
 * 双重职责：
 *   1. 画浅灰背景线（纯背景层，不参与着色）
 *   2. 顺带把管网图与「设备 → 节点」映射也拉起来，完成后重建业务图层，
 *      让设备落在管网节点上、管段沿管网走线 —— 与 3D 大屏同一套数据。
 * 加载失败不影响任何业务图层，静默降级（设备退回逻辑坐标）。
 */
async function loadBaseNet() {
  if (!map || baseNetLayer || baseNetLoading) return
  baseNetLoading = true
  try {
    const res = await fetch(OLD_PIPE_WEB_URL)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const json = (await res.json()) as { runs?: { segs?: [number, number, number][][] }[] }

    const features: Feature[] = []
    let minLng = Infinity
    let minLat = Infinity
    let maxLng = -Infinity
    let maxLat = -Infinity

    for (const run of json.runs ?? []) {
      for (const polyline of run.segs ?? []) {
        if (polyline.length < 2) continue
        const coords: [number, number][] = []
        for (const p of polyline) {
          const [lng, lat] = transformOldPipeCoord(p[0], p[1])
          const [x, y] = fromLonLat([lng, lat])
          coords.push([x, y])
          minLng = Math.min(minLng, lng)
          maxLng = Math.max(maxLng, lng)
          minLat = Math.min(minLat, lat)
          maxLat = Math.max(maxLat, lat)
        }
        features.push(new Feature({ geometry: new LineString(coords) }))
      }
    }
    if (!features.length) return

    baseNetBBox = { minLng, minLat, maxLng, maxLat }
    baseNetLayer = new VectorLayer({
      source: new VectorSource({ features }),
      style: new Style({
        stroke: new Stroke({ color: 'rgba(100, 116, 139, 0.32)', width: 1 }),
      }),
      // 业务管线 zIndex = 2，底网压在其下
      zIndex: 1,
    })
    map?.addLayer(baseNetLayer)

    // 管网图 + 设备→节点映射就绪后重建业务图层：
    // 设备落到管网节点上、管段沿管网走线，与 3D 大屏共用同一套数据。
    // 加载失败也不阻塞 —— resolveDevicePlacement 会退回逻辑坐标 + 吸附。
    await Promise.all([loadPipeGraph(), loadDeviceNodes()])
    refreshLayers()

    // 底网范围比业务管线大，加载完后重新框一次视野，避免背景管网被切掉
    hasFittedToPipes = false
    fitToPipes()
  } catch (err) {
    console.warn('[OlMapView] 历史管网底网加载失败，仅显示业务管线', err)
  } finally {
    baseNetLoading = false
  }
}

function initMap() {
  if (!mapRef.value || map) return
  // 底图层：有天地图 key 用 vec+cva 双层，否则退回 OSM
  const baseLayers = TD_KEY
    ? [
        new TileLayer({ source: tdTileSource('vec') }),
        new TileLayer({ source: tdTileSource('cva') }),
      ]
    : [new TileLayer({ source: new OSM() })]
  map = new Map({
    target: mapRef.value,
    layers: baseLayers,
    view: new View({ center: fromLonLat(DEFAULT_MAP_CENTER), zoom: DEFAULT_MAP_ZOOM }),
  })
  refreshLayers()
  void loadBaseNet()

  // 缩放后重算热度斑块的像素半径 —— 半径按地理米数定，像素值必须跟着分辨率走，
  // 否则同一份数据放大后覆盖的地理范围会变小（看着像"漏损范围缩小了"）。
  // 监听 change:resolution 而不是 postrender：后者每帧都触发，没必要。
  map.getView().on('change:resolution', refreshHeatRadius)

  // 容器尺寸变化（含首次布局稳定）时同步地图画布，避免瓦片错位/灰块
  resizeObserver = new ResizeObserver(() => {
    map?.updateSize()
  })
  resizeObserver.observe(mapRef.value)
}

onMounted(() => {
  void initMap()
  // 见 syncStaleness：采集停掉后 props 不再变化，只能靠定时器把"离线"态刷出来
  stalenessTimer = setInterval(syncStaleness, 30_000)
})
onUnmounted(() => {
  if (stalenessTimer) clearInterval(stalenessTimer)
  stalenessTimer = null
  resizeObserver?.disconnect()
  resizeObserver = null
  map?.setTarget(undefined)
  map = null
})

watch(
  () => [
    props.devices,
    props.pipeSegments,
    props.leakPoints,
    props.aiLeakPipes,
    props.balanceRecords,
    props.telemetry,
    props.emergencyResult,
    props.layers,
    props.mode,
  ],
  refreshLayers,
  { deep: true },
)
</script>

<template>
  <div ref="mapRef" class="ol-map" />
</template>

<style scoped>
.ol-map {
  width: 100%;
  height: 100%;
}
</style>
