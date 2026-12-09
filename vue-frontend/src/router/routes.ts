/**
 * 路由与后端菜单 routePath 的组件映射表。
 * 动态路由在登录后根据 RBAC 菜单树注入，未授权页面不可访问。
 */
export const ROUTE_COMPONENT_MAP: Record<string, () => Promise<unknown>> = {
  '/dashboard': () => import('@/views/dashboard/DashboardView.vue'),
  '/gis/map': () => import('@/views/gis/GisMapView.vue'),
  '/asset/device': () => import('@/views/asset/DeviceLedgerView.vue'),
  '/order/list': () => import('@/views/order/RepairOrderView.vue'),
  '/report/list': () => import('@/views/report/ReportCenterView.vue'),
  '/dma/stat': () => import('@/views/dma/DmaStatView.vue'),
  '/pressure/config': () => import('@/views/pressure/PressureConfigView.vue'),
  '/system/user': () => import('@/views/system/UserManageView.vue'),
  '/system/role': () => import('@/views/system/RoleManageView.vue'),
  '/system/login-log': () => import('@/views/system/LoginLogView.vue'),
}

/** 菜单图标映射（Element Plus Icons） */
export const MENU_ICON_MAP: Record<string, string> = {
  'menu:dashboard': 'Odometer',
  'menu:gis': 'MapLocation',
  'menu:device': 'SetUp',
  'menu:dma-stat': 'DataAnalysis',
  'menu:pressure-config': 'Setting',
  'menu:repair-order': 'Document',
  'menu:report': 'DataLine',
  'menu:user': 'User',
  'menu:role': 'Key',
  'menu:login-log': 'List',
}
