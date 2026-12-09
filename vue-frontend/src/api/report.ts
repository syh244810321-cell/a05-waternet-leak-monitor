import { http, request } from '@/utils/request'
import type {
  ReportContent,
  ReportExportFormat,
  ReportListItem,
  ReportPeriodType,
} from '@/types/report'

/** 后端 StatPeriod 枚举名 */
export type ReportPeriod = 'DAY' | 'WEEK' | 'MONTH' | 'YEAR'

/** 报表列表（不含正文，可按周期筛选） */
export function fetchReportList(periodType?: ReportPeriodType, limit = 50) {
  return request<ReportListItem[]>(
    http.get('/api/report/list', { params: { periodType, limit } }),
  )
}

/** 报表详情 */
export function fetchReportDetail(reportId: number) {
  return request<ReportContent>(http.get(`/api/report/${reportId}`))
}

/** 生成并归档一份报表（覆盖同周期同区间） */
export function generateReport(period: ReportPeriod, date?: string) {
  return request<ReportListItem>(
    http.post('/api/report/generate', null, { params: { period, date } }),
  )
}

/** 预览报表（不落库） */
export function previewReport(period: ReportPeriod, date?: string) {
  return request<ReportContent>(
    http.get('/api/report/preview', { params: { period, date } }),
  )
}

/**
 * 导出报表文件。
 * 不走 request 包装 —— 响应体是二进制，不能被 ApiResponse 解构。
 */
export function downloadReport(reportId: number, format: ReportExportFormat) {
  return http.get(`/api/report/${reportId}/export`, {
    params: { format },
    responseType: 'blob',
  })
}
