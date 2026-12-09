/** 抢修工单相关类型 */

/** 算法下发的候选管段，pipeId 与 pipe_topology.pipe_no 对齐 */
export interface CandidatePipe {
  pipeId: string
  fromNode: string
  toNode: string
  /** 本工单内的相对得分，第一名归一化为 1 */
  score: number
  evidence: string | null
}

export interface RepairOrderResponse {
  orderId: string
  deviceId: string
  deviceType: number | null
  deviceTypeName: string | null
  zoneId: number | null
  zoneName: string | null
  leakLevel: number
  leakLevelName: string
  leakLocation: string | null
  orderStatus: number
  orderStatusName: string
  assignUserId: number | null
  assignUserName: string | null
  createTime: string
  finishTime: string | null
  /** 以下 AI 研判证据由建单时落库，旧工单为 null */
  eventType: 'GRADUAL' | 'BURST' | 'UNKNOWN' | null
  eventTypeName: string | null
  confidence: number | null
  evidenceType: string | null
  modelVersion: string | null
  candidatePipes: CandidatePipe[] | null
}

export interface RepairOrderStatisticsResponse {
  total: number
  pending: number
  inProgress: number
  completed: number
}

export interface RepairOrderPageQuery {
  page?: number
  size?: number
  deviceId?: string
  orderStatus?: number
  leakLevel?: number
}

export interface RepairOrderAssignRequest {
  assignUserId: number
}

export interface RepairOrderStatusUpdateRequest {
  orderStatus: number
}

export type RepairOrderPhotoStage = 'BEFORE' | 'AFTER'

export interface RepairOrderPhotoResponse {
  photoId: string
  orderId: string
  photoStage: RepairOrderPhotoStage
  photoStageName: string
  originalName: string | null
  contentType: string
  fileSize: number
  width: number
  height: number
  latitude: number | null
  longitude: number | null
  locationAccuracyM: number | null
  capturedAt: string | null
  uploadedAt: string
  uploadedBy: number
  qualityStatus: 'PASS' | 'WARN' | 'REJECT'
  qualityScore: number | null
  blurScore: number | null
  brightnessScore: number | null
  qualityReasons: string | null
  modelVersion: string | null
  reviewStatus: 'PENDING' | 'PASS' | 'REJECT'
  reviewRemark: string | null
}

export const ORDER_STATUSES = [
  { value: 0, label: '待处理' },
  { value: 1, label: '处理中' },
  { value: 2, label: '已完成' },
] as const

export const LEAK_LEVELS = [
  { value: 1, label: '轻微' },
  { value: 2, label: '中等' },
  { value: 3, label: '严重' },
] as const
