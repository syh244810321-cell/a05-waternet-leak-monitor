import type { RecentBalanceResult } from '@/types/dma'
import type { AiLeakPipe } from '@/types/gis'

// 2026-11-16 19:41:50–19:55:16 混合模拟验收记录。仅供 GIS 演示回放。
export const demoThreshold = 10
export const demoRecordedAt = '11月16日 19:55'

export const demoZones = [
  { zoneId: 1, zoneName: '鄞州DMA', balanceRate: 10.64, status: '预警', tone: 'warning' },
  { zoneId: 2, zoneName: '海曙DMA', balanceRate: 22.00, status: '报警', tone: 'danger' },
  { zoneId: 3, zoneName: '奉化DMA', balanceRate: 2.44, status: '正常', tone: 'success' },
] as const

export const demoBalance: RecentBalanceResult['records'] = demoZones.map((zone) => ({
  zoneId: zone.zoneId,
  zoneName: zone.zoneName,
  balanceRate: zone.balanceRate,
  isOverLimit: zone.balanceRate >= demoThreshold,
}))

export const demoCandidates: AiLeakPipe[] = [
  {
    zoneId: 1, eventType: 'GRADUAL', eventTypeName: '渐进式预警', confidence: 0.92,
    detectedAt: '2026-11-16T19:53:21',
    candidates: [
      { pipeNo: 'P-2', fromNode: 'DC01-IN', toNode: 'DC01-TA', score: 1, evidence: '声学互相关定位（时延 +3.01 ms）' },
      { pipeNo: 'P-4', fromNode: 'DC01-IN', toNode: 'DC01-PA', score: 1, evidence: '压力模型反解，估计漏量 24.1 m³/h' },
    ],
  },
  {
    zoneId: 2, eventType: 'BURST', eventTypeName: '突发式报警', confidence: 0.68,
    detectedAt: '2026-11-16T19:49:29',
    candidates: [
      { pipeNo: 'P-8', fromNode: 'XC02-IN', toNode: 'XC02-TA', score: 1, evidence: '声学互相关定位（时延 -93.01 ms）' },
      { pipeNo: 'P-9', fromNode: 'XC02-IN', toNode: 'XC02-TB', score: 0.397, evidence: '压力模型反解，估计漏量 7.1 m³/h' },
      { pipeNo: 'P-11', fromNode: 'XC02-TA', toNode: 'XC02-PB', score: 0.23, evidence: '压力模型反解，估计漏量 4.1 m³/h' },
    ],
  },
].flatMap(({ candidates, ...alert }) => candidates.map((candidate, index) => ({
  ...alert,
  ...candidate,
  rank: index + 1,
  leakLevel: 2,
  orderId: null,
  fromLng: null,
  fromLat: null,
  toLng: null,
  toLat: null,
})))
