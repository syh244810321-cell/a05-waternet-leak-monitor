import { http, request } from '@/utils/request'
import type { GisOverviewResponse, LeakPoint } from '@/types/gis'
import type { EmergencyActiveState } from '@/types/emergency'

export function fetchGisOverview() {
  return request<GisOverviewResponse>(http.get('/api/gis/overview'))
}

export function fetchLeakPoints() {
  return request<LeakPoint[]>(http.get('/api/gis/leak-points'))
}

export function fetchEmergencyActive() {
  return request<EmergencyActiveState>(http.get('/api/emergency/active'))
}

export function clearEmergencyActive() {
  return request(http.post('/api/emergency/clear'))
}
