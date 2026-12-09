/** 报表周期：1=日 2=周 3=月 4=年 */
export type ReportPeriodType = 1 | 2 | 3 | 4

/** 报表列表项（不含正文大字段） */
export interface ReportListItem {
  reportId: number
  periodType: ReportPeriodType
  periodStart: string
  periodEnd: string
  title: string
  summary: string
  createTime: string
}

/** 全局核心指标 */
export interface ReportOverview {
  totalInflow: number | null
  waterUsage: number | null
  leakAmount: number | null
  leakRate: number | null
  zoneCount: number | null
  overLimitCount: number | null
  deviceTotal: number | null
  deviceOnline: number | null
  deviceOnlineRate: number | null
  faultDeviceCount: number | null
  faultRate: number | null
  orderTotal: number | null
  orderCompleted: number | null
  orderCompletionRate: number | null
  avgRepairHours: number | null
  nightRiskCount: number | null
  leakPointCount: number | null
}

/** 单个 DMA 分区指标 */
export interface ReportZoneMetric {
  zoneId: number
  zoneName: string
  totalInflow: number | null
  waterUsage: number | null
  leakAmount: number | null
  leakRate: number | null
  overLimit: boolean | null
  nightMinFlow: number | null
  nightRisk: boolean | null
  deviceTotal: number | null
  deviceOnline: number | null
  faultDeviceCount: number | null
  faultRate: number | null
  orderCount: number | null
}

/** 区间趋势 */
export interface ReportTrend {
  labels: string[]
  inflow: number[]
  waterUsage: number[]
  leakRate: number[]
}

/** 环比 */
export interface ReportComparison {
  previousRange: string
  leakRateDelta: number | null
  inflowDeltaRate: number | null
  waterUsageDeltaRate: number | null
}

/** 报表结构化内容 */
export interface ReportContent {
  periodType: ReportPeriodType
  periodLabel: string
  periodStart: string
  periodEnd: string
  generatedAt: string
  overview: ReportOverview
  zones: ReportZoneMetric[]
  trend: ReportTrend
  comparison: ReportComparison | null
  highlights: string[]
}

/** 导出格式 */
export type ReportExportFormat = 'xlsx' | 'pdf'
