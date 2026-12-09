import { http, request } from '@/utils/request'
import type { BalanceAllResult, DmaZoneResponse, RecentBalanceResult } from '@/types/dma'

/** DMA 分区列表 */
export function fetchDmaZoneList() {
  return request<DmaZoneResponse[]>(http.get('/api/dma/list'))
}

export function fetchRecentBalance() {
  return request<RecentBalanceResult>(http.get('/api/dma/balance/recent'))
}

/** 全分区产销差统计（漏损热力图数据源） */
export function fetchBalanceAll(period: 'DAY' | 'WEEK' | 'MONTH' = 'DAY', targetDate?: string) {
  return request<BalanceAllResult>(http.get('/api/dma/balance/all', { params: { period, targetDate } }))
}
