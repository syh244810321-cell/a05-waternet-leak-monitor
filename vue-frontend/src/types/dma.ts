/** DMA 分区与漏损统计相关类型 */

export interface DmaZoneResponse {
  zoneId: number
  zoneName: string
  zoneCode: string
  adminUserId: number | null
  zoneRemark: string | null
}

export interface BalanceSingleResult {
  zoneId: number
  zoneName: string
  period: 'DAY' | 'WEEK' | 'MONTH'
  startTime: string
  endTime: string
  totalInflow: number | null
  totalTerminal: number | null
  balanceAmount: number | null
  balanceRate: number | null
  isOverLimit: boolean
  statusLabel: string
}

export interface BalanceAllResult {
  totalZones: number
  overLimitCount: number
  records: BalanceSingleResult[]
}

export interface RecentBalanceResult {
  threshold: number
  records: (Pick<BalanceSingleResult, 'zoneId' | 'zoneName' | 'balanceRate' | 'isOverLimit'> & {
    /** 近 5 分钟窗口累计进/售水量与产销差（m³）；旧版后端或无完整采样窗口时缺省 */
    totalInflow?: number | null
    totalTerminal?: number | null
    balanceAmount?: number | null
  })[]
}
