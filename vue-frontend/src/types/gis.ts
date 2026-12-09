import type { BalanceSingleResult, RecentBalanceResult } from '@/types/dma'
import type { DeviceReading } from '@/types/zmq'

export interface GisPipeSegment {
  pipeId: string
  zoneId: number
  fromNode: string
  toNode: string
  diameterMm?: number
  fromLng: number
  fromLat: number
  toLng: number
  toLat: number
  /** 管段长度（米），来自 PostGIS ST_Length(pipe_geom::geography)；无几何时为 null */
  lengthM: number | null
  avgFlow: number | null
  avgPress: number | null
}

export interface LeakPoint {
  leakId: string
  zoneId: number
  zoneName: string
  lng: number
  lat: number
  errorRadiusM: number
  confidence: number
  peakNoiseDb: number | null
  pipeSegment: string
  evidence: string
  locatedAt: string
}

/**
 * AI 疑似漏损管段：算法 Top-K 定位结果，随未结抢修工单上图。
 *
 * 与 LeakPoint 的区别：LeakPoint 是声波相关算出来的「一个点」，
 * AiLeakPipe 是 DMA 平衡 + 压力残差拓扑匹配排出来的「哪几段管子」，
 * 且每条都能回溯到一张真实工单（orderId）。
 */
export interface AiLeakPipe {
  pipeNo: string
  orderId: string | null
  zoneId: number | null
  /** 本工单内的相对候选得分 0~1，第一名恒为 1 */
  score: number
  /** 工单整体置信度 0~1 */
  confidence: number | null
  eventType: string | null
  eventTypeName: string | null
  leakLevel: number | null
  evidence: string | null
  fromNode: string | null
  toNode: string | null
  rank: number
  fromLng: number | null
  fromLat: number | null
  toLng: number | null
  toLat: number | null
  detectedAt: string | null
}

/**
 * 声学相关定位结果：成对噪声记录仪互相关算出的**管段内精确位置**。
 *
 * 定位分两级，这是第二级：
 * - `AiLeakPipe`（压力模型法）回答「漏在哪条管段」—— 管长 120~216 m，同管段命中 65%
 * - `AcousticLocation`（声学互相关）回答「在这条管段的多少米处」—— 中位误差 0.1 m
 *
 * `lng/lat` 由后端沿已绘制管段按 `positionM` 插值得到，保证标记落在底图线上。
 */
export interface AcousticLocation {
  zoneId: number
  pipeNo: string
  /** 漏点沿管段的里程（米，从管段起点算起） */
  positionM: number
  pipeLengthM: number | null
  lng: number
  lat: number
  sensorA: string
  sensorB: string
  delayMs: number
  confidence: number
  evidence: string
  locatedAt: string | null
}

export interface GisOverviewResponse {
  pipeSegments: GisPipeSegment[]
  deviceReadings: DeviceReading[]
  leakPoints: LeakPoint[]
  aiLeakPipes: AiLeakPipe[]
  acousticLocations: AcousticLocation[]
  collectionManaged?: boolean
  collectionStartedAt?: string | null
  zoneAlerts?: { zoneId: number; eventType: 'GRADUAL' | 'BURST'; detectedAt: string }[]
  balanceRecords: BalanceSingleResult[]
  recentBalance?: RecentBalanceResult
  /** 产销差率告警阈值（百分点），热力图配色要用它做绝对分档 */
  balanceRateThreshold: number | null
}

export interface GisLayerOptions {
  showPressure: boolean
  showFlow: boolean
  showHeatmap: boolean
  showLeakPoints: boolean
  showAiLeakPipes: boolean
  showAcoustic: boolean
  showEmergency: boolean
}
