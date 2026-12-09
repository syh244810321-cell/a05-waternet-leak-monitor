import { http, request } from '@/utils/request'
import type { PageResult } from '@/types/api'

export interface GlobalPressureResponse {
  globalUpper: number
  globalLower: number
  fluctuateTol: number
}

export interface ZonePressureResponse {
  zoneId: number
  zoneName: string
  zoneUpper: number
  zoneLower: number
  zoneStatus: boolean
}

export interface ZonePressurePageQuery {
  page?: number
  size?: number
  zoneName?: string
}

/** 查询全局压力参数 */
export function fetchGlobalPressure() {
  return request<GlobalPressureResponse>(http.get('/api/pressure/global'))
}

/** 分页查询分区压力参数 */
export function fetchZonePressurePage(params: ZonePressurePageQuery) {
  return request<PageResult<ZonePressureResponse>>(http.get('/api/pressure/zone/list', { params }))
}

/** 修改全局压力参数 */
export function updateGlobalPressure(data: Partial<GlobalPressureResponse>) {
  return request<GlobalPressureResponse>(http.put('/api/pressure/global', data))
}

/** 修改分区压力参数 */
export function updateZonePressure(zoneId: number, data: { zoneUpper?: number; zoneLower?: number }) {
  return request<ZonePressureResponse>(http.put(`/api/pressure/zone/${zoneId}`, data))
}

/** 切换分区启用状态 */
export function updateZonePressureStatus(zoneId: number, status: boolean) {
  return request<ZonePressureResponse>(http.put(`/api/pressure/status/${zoneId}`, null, { params: { status } }))
}

/** 重置全局参数 */
export function resetGlobalPressure() {
  return request<GlobalPressureResponse>(http.put('/api/pressure/reset/global'))
}

/** 重置分区参数 */
export function resetZonePressure(zoneId: number) {
  return request<ZonePressureResponse>(http.put(`/api/pressure/reset/${zoneId}`))
}
