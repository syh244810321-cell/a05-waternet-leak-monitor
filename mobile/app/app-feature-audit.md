# App 功能实现状态盘点

> 盘点时间：2026-09-16 17:00
> 范围：`HBuilderProjects/app` 全部页面（`pages.json` 注册 15 条路由）
> 方法：逐个页面读源码 + 对照 `java-backend` 真实接口实测，不靠推断

---

## 一、总览

| # | 页面 | 路由 | 状态 | 数据来源 |
|---|------|------|------|----------|
| 1 | 登录 | `pages/login/login` | ✅ 真实 | `POST /api/auth/login` |
| 2 | 首页 | `pages/home/home` | ✅ 真实 | me + device/order statistics + dma/list + gis/overview + iot/* |
| 3 | 管网一张图 | `pages/gis/gis` | ✅ 真实 | `web-view` → `gis-map.html` → `/api/gis/overview` |
| 4 | 实时曲线 | `pages/chart/chart` | ✅ 真实 | `/api/iot/chart-devices` + `/api/iot/timeseries` |
| 5 | 我的 | `pages/me/me` | ✅ 真实 | `/api/auth/me` + `/api/auth/logout` |
| 6 | 修改密码 | `pages/me/password` | ✅ 真实 | `POST /api/auth/change-password` |
| 7 | 关于系统 | `pages/me/about` | ✅ 真实 | 版本/BASE_URL（可复制） |
| 8 | 用户管理 | `pages/me/users` | ✅ 真实 | `/api/users` CRUD + 角色/重置密码 |
| 9 | 角色权限 | `pages/me/roles` | ✅ 真实 | `/api/roles` + `/api/permissions` |
| 10 | 登录日志 | `pages/me/logs` | ✅ 真实 | `/api/login-logs` |
| 11 | 抢修工单 | `pages/order/order` | ❌ 纯 mock | 6 条写死 + 计数写死 |
| 12 | 在线设备 | `pages/device/device` | ❌ 纯 mock | 18 台写死 |
| 13 | 告警 | `pages/alarm/alarm` | ❌ 纯 mock | 5 条写死 + 统计写死 |
| 14 | 数据中心 | `pages/data/data` | ❌ 纯 mock | 漏损/压力参数写死 |
| 15 | 注册 | `pages/register/register` | ❌ 纯 mock | 验证码/注册全 mock |

**结论：15 个页面，10 个已接后端真实数据，5 个仍为纯 mock。**

---

## 二、未接后端的 5 个页面（明细）

### 1. 抢修工单 `pages/order/order`
- **现状**：6 条工单硬编码；分段计数写死（全部 12 / 待指派 3 / 处理中 5 / 已完成 4）；"指派处理""标记完成"只改前端状态 + toast，不落库；"新建工单""处理记录"为 toast 占位。
- **可接接口**：
  - `GET /api/order/page`（分页，支持状态过滤）→ 列表
  - `GET /api/order/statistics` → `{total, pending, inProgress, completed}`（实测 48/48/0/0）→ 分段计数
  - `PUT /api/order/{id}/assign` → 指派
  - `PUT /api/order/{id}/status` → 标记完成
- **权限**：`api:order:page` / `api:order:view` / `api:order:statistics` / `api:order:assign` / `api:order:update-status`（普通用户已有前三个）

### 2. 在线设备 `pages/device/device`
- **现状**：18 台设备硬编码（含流量/压力/噪声三类）；分区筛选为前端过滤；点设备只 toast。
- **可接接口**：
  - `GET /api/device/list` → 设备台账（名称/类型/分区/状态）
  - `GET /api/device/zone/{zoneId}` → 按分区
  - 实时读数：`/api/gis/overview` 的 `deviceReadings`（avgFlow/avgPress/isAbnormal）或 `/api/iot/timeseries`
- **注意**：台账（静态信息）与实时读数（动态值）是两个来源，需按 `deviceId` 合并；`overview.deviceReadings` 只有 `zoneId` 没有 `zoneName`，分区名需从 `/api/dma/list` 关联。

### 3. 告警 `pages/alarm/alarm`
- **现状**：5 条告警硬编码（泄漏/预警/离线三类）；顶部"3 条未处理 · 1 泄漏 · 2 预警"写死。
- **可接接口**：
  - `GET /api/gis/leak-points` → 声波漏点（confidence / peakNoiseDb / pipeSegment / locatedAt）
  - `/api/gis/overview`.leakPoints → 同上（GIS 页同源）
  - `GET /api/zmq/dashboard`.recentAlarms → 预警事件（**当前为空**，需 C++ 引擎推送）
  - 设备异常：`overview.deviceReadings` 中 `isAbnormal === true`
- **注意**：离线告警后端没有专门数据源，需从设备在线状态推导。

### 4. 数据中心 `pages/data/data`
- **现状**：漏损排行 3 条写死；压力参数（全局 1.6/0.2/0.1 + 3 个分区）写死；刷新只 toast；分区压力开关只改前端。
- **可接接口**：
  - 漏损：`GET /api/dma/balance/all` → **⚠️ 实测返回 `data:null`**（需先触发计算），稳妥用 `/api/gis/overview`.balanceRecords 或 `/api/dma/flow/all/day`
  - 压力：`GET /api/pressure/global`（全局参数）、`GET /api/pressure/zone/list`（分区列表）、`PUT /api/pressure/status/{zoneId}`（开关）、`PUT /api/pressure/global` 与 `/api/pressure/zone/{zoneId}`（更新）
- **注意**：`/api/dma/balance/all` 的 null 是当前最大障碍，需先调通"触发统计"链路（或直接用 overview.balanceRecords）。

### 5. 注册 `pages/register/register`
- **现状**：获取验证码为 mock 倒计时；注册为 mock（1.2s 后提示成功）；用户协议 toast 占位。
- **⚠️ 后端无注册接口**：`AuthController` 只有 `/login`、`/refresh`、`/logout`、`/logout-all`、`/me`、`/change-password`，**没有 `/api/auth/register`，也没有短信验证码接口**。
- **结论**：这一页在当前后端下**无法接真实数据**。两条路：
  1. 后端新增注册 + 验证码接口（工作量大，且与"管理员建号"的权限模型冲突）
  2. App 侧改为引导语："账号由管理员在「我的 → 用户管理」中创建"，或直接把注册入口下线

---

## 三、其他占位交互（零散）

| 位置 | 交互 | 现状 | 能否实现 |
|------|------|------|----------|
| 登录页 | 微信登录 | toast 占位 | ❌ 后端无接口 |
| 登录页 | 找回密码 | toast 占位 | ❌ 后端无接口 |
| 注册页 | 用户协议 | toast 占位 | ✅ 可补静态页面 |
| 工单页 | 新建工单 | toast 占位 | ❌ 后端无 POST /api/order |
| 工单页 | 处理记录 | toast 占位 | ❌ 后端无该接口 |
| 首页 | 数字孪生大屏 | ~~toast 占位~~ → **已改为跳转管网页**（本次） | ✅ 已完成 |

---

## 四、后端已提供但 App 尚未使用的接口（潜在可做）

- **IoT**：`GET /api/iot/status`（接入状态）、`POST /api/iot/reload-devices`
- **ZeroMQ**：`GET /api/zmq/status`、`GET /api/zmq/metrics`
- **应急调度**：`POST /api/emergency/simulate`（爆管停水推演）、`GET /api/emergency/active`、`POST /api/emergency/clear` —— **爆管推演是赛题亮点，App 端目前完全没有入口**
- **设备台账管理**：`/api/device` 的新增/更新/删除/分页/状态切换（App 只读即可）
- **压力配置**：`/api/pressure/reset/global`、`/api/pressure/reset/{zoneId}`（重置参数）
- **DMA 夜间流量**：`/api/dma/flow/single/day`、`/trend`、`/all/day`
- **工单**：`GET /api/order/device/{deviceId}`（按设备查工单，可与设备页联动）
- **角色变更日志**：`GET /api/role-change-logs`

---

## 五、建议实现顺序

| 优先级 | 页面 | 理由 |
|--------|------|------|
| **P0** | 抢修工单 | 后端实测待处理 48 条，是首页 KPI 的下钻页；接口齐全（page/statistics/assign/status），改动收益最大 |
| **P1** | 在线设备 | 后端台账 + 实时读数齐全，与管网页数据同源，易对齐 |
| **P1** | 告警 | 漏点接口现成（实测 2~3 条真实漏点），改动小 |
| **P2** | 数据中心 | 压力部分可直接接；漏损依赖 `balance/all` 的 null 问题先解决 |
| **P2** | 应急推演入口 | 后端有 `/api/emergency/*`，赛题亮点，但需新设计页面 |
| **P3** | 注册 / 微信 / 找回密码 | **阻塞**：后端缺接口，需先定后端方案 |

---

## 六、阻塞项汇总（需后端配合才能做）

1. 用户注册（无 `/api/auth/register`）
2. 短信验证码（无）
3. 微信登录（无）
4. 找回密码（无）
5. 工单新建（无 `POST /api/order`）
6. DMA 产销差批量统计（`/api/dma/balance/all` 当前返回 `null`，需确认"触发计算"链路）
