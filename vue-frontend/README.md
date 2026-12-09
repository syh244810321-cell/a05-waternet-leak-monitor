# vue-frontend — 智慧水务供水管网系统前端

Vue 3 + TypeScript + Vite 单页应用，对接 Java 后端 REST/WebSocket，提供登录鉴权、GIS 管网、DMA 统计、设备台账、实时看板与工单管理。

---

## 技术栈

| 组件 | 说明 |
|------|------|
| Vue 3 | Composition API + `<script setup>` |
| TypeScript | 类型与后端 DTO 对齐 |
| Vite 5 | 开发服务器与构建 |
| Pinia | 登录态与 RBAC |
| Vue Router | 动态路由 + 守卫 |
| Element Plus | UI 组件库 |
| OpenLayers | 管网 GIS 底图 |
| ECharts | 实时流量/压力时序图 |
| Axios | HTTP 客户端（JWT 自动刷新） |

---

## 目录结构

```
src/
├── api/              # REST 接口封装
├── types/            # TypeScript 类型（与 Java DTO 一致）
├── stores/auth.ts    # 登录态、菜单、按钮权限
├── router/           # 路由与守卫
├── composables/      # useDashboardWs 等组合式函数
├── components/
│   ├── gis/          # OpenLayers 地图
│   └── monitor/      # FlowPressureChart 时序看板
├── views/            # 页面（登录、首页、GIS、台账…）
└── utils/request.ts  # Axios 拦截器
```

---

## 快速启动

### 前置条件

- Node.js 20+
- Java 后端已在 **8081** 端口运行

```bash
cd vue-frontend
npm install
npm run dev
```

- 开发地址：http://localhost:5173
- API 代理：`/api` → `http://localhost:8081`
- WebSocket 代理：`/ws` → `ws://localhost:8081`

默认登录：`admin` / `Admin@12345`（超管）；普通用户 `worker1` / `Worker@2026`

---

## 主要页面

| 路由 | 页面 | 说明 |
|------|------|------|
| `/dashboard` | 系统首页 | KPI + **实时流量压力时序图** + 预警 |
| `/gis/map` | 管网 GIS | OpenLayers 底图、设备点位、漏损热力图 |
| `/asset/device` | 设备台账 | CRUD、设备名称、MQTT 标识 |
| `/dma/stat` | 漏损统计 | 夜间最小流量、产销差 |
| `/order/list` | 抢修工单 | AI 预警转工单查询 |
| `/pressure/config` | 压力调度 | YAML 参数配置 |

---

## 实时看板说明

系统首页「实时流量压力看板」：

1. **设备下拉**：展示友好名称（如「东城-进水表」），数据来自 `/api/iot/chart-devices`
2. **时序折线图**：近 30 分钟流量/压力曲线，每 10 秒从 `/api/iot/timeseries` 刷新
3. **WebSocket 追加点**：`/ws/dashboard` 推送最新读数，图表实时延伸
4. **降级轮询**：WebSocket 不可用时自动切换 HTTP 轮询（`useDashboardWs`）

---

## 权限模型

- 侧边栏菜单：登录后从 `GET /api/auth/me` 的 `menus` 动态生成
- 按钮权限：`auth.hasPerm('btn:xxx')` 控制显隐
- 接口权限：后端 `RequirePermission` 兜底，前端隐藏仅为 UX

---

## 环境变量

`.env.development`：

```
VITE_API_BASE=/api
```

生产构建时可通过 Nginx 或 Spring Boot 静态资源托管 `dist/`。

---

## 构建

```bash
npm run build    # 产物：dist/
npm run preview  # 本地预览构建结果
```

---

## 相关文档

- [项目根 README](../README.md)
- [java-backend/README.md](../java-backend/README.md)
- [Doc/第二阶段：Vue前端页面编码(已完成).md](../Doc/第二阶段：Vue前端页面编码(已完成).md)
