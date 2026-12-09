# App ↔ Web 对接现状诊断报告

> 诊断时间：2026-09-17 14:50
> 对象：移动端 App 工程（uni-app）↔ 网页端主仓库（Vue3 + Spring Boot）
> 方法：逐页读源码，并把 App `common/api.js` 里**每一个**被调用的路径，拿去和 `java-backend` 的 `*Controller.java` 逐个比对
>
> 📌 **进展**：本报告的断点 1、2、3 已按"只改 App"的约束修复 → 见 [`app-web-connection-changelog.md`](./app-web-connection-changelog.md)。
> 尚未处理：`device.vue` 仍为 mock、处理说明仅本机留痕、注册功能仍缺失。

---

## 一、结论先说：App 怎么对接 Web？

**App 不直连数据库。** 正确的链路是：

```
uni-app (App)  ──HTTP/JSON + Bearer JWT──►  java-backend :8081  ──JDBC──►  PostgreSQL
Vue3 (Web)     ──axios + Vite 代理 /api──►  java-backend :8081  ──JDBC──►  PostgreSQL
                                                        (localhost:5432 / postgres)
```

两边**共用同一个后端、同一个数据库**，所以"数据走的是 web 端的库"这件事**已经天然成立**——只要 App 调的是同一台 8081，它读写的就是 Web 看到的那份数据，不存在两套数据要同步的问题。

数据库实锤（`java-backend/src/main/resources/application-dev.yml`）：

```yaml
spring.datasource.url: jdbc:postgresql://localhost:5432/postgres
username: postgres
password: "123"
server.port: 8081
```

> ⚠️ 是 **PostgreSQL**，不是 MySQL。如果哪里按 MySQL 写脚本会踩坑。
>
> ⚠️ **绝对不要让 App 用 JDBC/直连 PG。** 一旦绕过后端，就等于绕过了 JWT 鉴权、`@RequirePermission` 和行级数据权限（`data:order:own` 这类"工人只能看自己的单"全靠后端拦），App 会变成一个任意读库的后门。

---

## 二、🔴 当前会立刻出故障的 3 个断点

### 断点 1：BASE_URL 的 IP 已过期 —— 全 App 请求失败

`app/common/api.js:11`

```js
export const BASE_URL = 'http://127.0.0.1:8081'   // ← 已失效
```

本机 WLAN 当前实际 IP 实测为 **`127.0.0.1`**（另外两个 192.168 网段的地址是 VMware 虚拟网卡，App 连它们没用）。

校园网 DHCP 又跳了一次。表现是：登录转圈后报"网络异常，请检查后端是否启动"，**所有页面全空**。

**改法**：把第 11 行换成 `http://127.0.0.1:8081`。

**根因治理（建议）**：这个 IP 一天跳了 5 次（文件头注释里记着 5 条变更记录），靠手改不是办法。两个方向：
- 给电脑 WLAN 配**静态 IP / DHCP 保留**（最省事，一劳永逸）；
- 或建 `app/.env` 之类的外部配置，把 BASE_URL 抽出来，打包前改一处（但 HBuilderX 对 uni-app 的 env 支持要看版本，改动量比改一行大）。

### 断点 2：完工照片上传的接口根本不存在

`app/common/api.js:259-283` 打的是：

```
POST {BASE_URL}/api/files/upload   formData: { biz: 'order' }
```

但全后端 grep `files` **零命中**。真实契约在 `RepairOrderPhotoController`：

| | App 现在写的 | 后端真实要求 |
|---|---|---|
| 路径 | `POST /api/files/upload` | `POST /api/order/{orderId}/photos` |
| 表单字段 | `file` + `biz=order` | `file` + **`stage`（必填）** |
| 路径参数 | 无 | **orderId（UUID）** |
| 权限码 | — | `api:order:photo-upload` |
| 返回值 | `{ url }` 相对路径 | `RepairOrderPhotoResponse`（含 photoId，**没有公开 URL**） |

→ 结果：`pages/order/finish.vue` 点"提交完工"**必然失败**，工单卡在"处理中"。

**还有个更深的坑**：后端照片**故意不走静态目录**，读图要走 `GET /api/order/{orderId}/photos/{photoId}/content`（要登录 + 工单权限，`CacheControl.noStore`）。所以 App 现在"拿上传返回的 URL 直接喂给 `<image>`"这个思路，在这个后端下**走不通**——必须改成带 Bearer 请求 `content` 接口取 blob。

### 断点 3：注册页调的接口不存在

`app/pages/register/register.vue` → `POST /api/auth/register`。

`AuthController` 只有 6 个端点，**没有 register**：

```
POST /login   POST /refresh   POST /logout   POST /logout-all
GET  /me      POST /change-password
```

而且 `SecurityConfig` 只放行了两个匿名端点：

```java
.requestMatchers("/api/auth/login", "/api/auth/refresh").permitAll()
.anyRequest().authenticated()
```

→ 注册页必然 404；**即使补上接口，也会先被 401 拦掉**（必须同时加进 permitAll）。

这和项目的权限模型也冲突：账号是**管理员在「用户管理」里建**的（`api:user:create`）。所以这里要先定产品口径，见第四节。

---

## 三、🟠 功能静默失效（不报错，但数据丢了）

### 3.1 完工备注与完工照片**根本没进数据库**

`app/pages/order/finish.vue:220-222` 提交：

```js
{ orderStatus: 2, finishRemark: remark.value.trim(), finishPhotos: urls }
```

但后端 DTO `RepairOrderStatusUpdateRequest` **只有 `orderStatus` 一个字段**：

```java
@Data
public class RepairOrderStatusUpdateRequest {
    @NotNull(message = "工单状态不能为空")
    private Short orderStatus;
}
```

并且全后端搜 `finishRemark` / `finish_remark` / `FinishRecord` —— **零命中**，数据库里没有承载这个信息的表/列。

Spring Boot 默认 `FAIL_ON_UNKNOWN_PROPERTIES=false`，所以多传的字段被**静默丢弃**，接口返回 200，前端以为成功了。

> 📌 顺带纠正：`api.js:234` 的注释写着"完工时后端要求必填 finishRemark（≥5 字）"——**这是错的**，后端从没要求过，也没接收过。注释与实现不一致，容易误导后续开发。

**要做完工留痕，得后端先动**：加 `repair_order_finish_record` 表（或给工单表加列）+ DTO 字段 + Service 落库 + 对应的 `api:order:finish-record` 权限码。前端已经准备好了，等后端。

### 3.2 `pages/device/device.vue` 仍是纯 mock

全 App 唯一没接后端的页面。18 台设备硬编码在 `reactive([...])` 里（3 分区 × 6 类），点设备只弹 toast。

后端数据是齐的，但**要合并两个来源**：

| 数据 | 来源 | 说明 |
|---|---|---|
| 设备台账（静态） | `GET /api/device/list` | 名称/类型/分区/状态 |
| 实时读数（动态） | `/api/gis/overview` → `deviceReadings` | 只有 `zoneId`，**没有 zoneName** |
| 分区名映射 | `GET /api/dma/list` | 补 `zoneId → zoneName` |

按 `deviceId` 做一次 join 即可，和首页/GIS 页同源。

---

## 四、✅ 已经打通的（13 个页面）

逐个核对过路径，**全部命中后端真实端点**：

| 页面 | 调用的接口 | 后端 |
|---|---|---|
| 登录 | `POST /api/auth/login` | ✅ |
| 首页 | `me` + `device/statistics` + `order/statistics` + `dma/list` + `gis/overview` + `iot/*` | ✅ |
| 管网一张图 | web-view → `gis-map.html` → `/api/gis/overview` | ✅ |
| 实时曲线 | `/api/iot/chart-devices` + `/api/iot/timeseries` | ✅ |
| 我的 | `/api/auth/me` + `/api/auth/logout` | ✅ |
| 修改密码 | `POST /api/auth/change-password` | ✅ |
| 用户管理 | `/api/users` 全套 CRUD + `/{id}/role` + `/{id}/reset-password` | ✅ |
| 角色权限 | `/api/roles` + `/{id}/permissions` + `/api/permissions` | ✅ |
| 登录日志 | `/api/login-logs` | ✅ |
| 抢修工单 | `/api/order/page` + `/statistics` + `/{id}/assign` + `/{id}/status` | ✅ |
| 告警 | `/api/gis/overview`（leakPoints） | ✅ |
| 数据中心 | `/api/dma/balance/all` + `/config` + `/api/pressure/global` + `/zone/list` + `/status/{zoneId}` | ✅ |
| 关于系统 | 静态 | — |

**对比一天的盘点（`app-feature-audit.md`，9/16 17:00 写着"5 个纯 mock"），今天是 13/15 真实**——工单、告警、数据中心都已补上，只剩 `device` 一页。

---

## 五、真机联调的前提清单

App 跑在手机上要摸到电脑的后端，四项缺一不可：

1. **同一局域网** —— 手机和电脑连同一个 WiFi（校园网若开了 AP 隔离，手机互相访问会被拦，需要换热点）。
2. **BASE_URL 用电脑的 WLAN IP**，不能写 `localhost`（那指手机自己）。
3. **Windows 防火墙放行 8081**（入站）。首次启动后端会弹窗，要点"允许"，尤其是"专用网络"那一栏。
4. **后端在跑**。当前实测 `http://localhost:8081/api/iot/status` 返回 HTTP `000`，即**后端没启动**。启动脚本：`start-all.bat` / `start-backend`。

排查顺序：先浏览器直接开 `http://127.0.0.1:8081/api/iot/status`，能出 JSON 说明网络通；再开 App。

---

## 六、建议的处理顺序

| 优先级 | 事项 | 谁来做 | 工作量 |
|---|---|---|---|
| **P0** | 改 `api.js` BASE_URL → `127.0.0.1` | App | 1 行 |
| **P0** | 给电脑 WLAN 配 DHCP 保留 / 静态 IP | 环境 | 5 分钟，之后不再复发 |
| **P0** | `uploadOrderPhoto` 改走 `POST /api/order/{orderId}/photos`（带 orderId + stage），读图改走带 Bearer 的 `content` 接口 | App | 中（要改 finish.vue 调用处 + 详情页图片渲染） |
| **P1** | 注册页：二选一——① 后端补 register + 加进 permitAll；② App 改文案引导"账号请联系管理员创建"、下线注册入口 | 定口径后 | ② 半天，① 1~2 天 |
| **P1** | `device.vue` 接 `/api/device/list` + `/api/gis/overview` + `/api/dma/list` | App | 中 |
| **P2** | 完工留痕落库（建表 + DTO + 权限码） | 后端 | 1~2 天 |
| **P2** | 纠正 `api.js` 里关于 `finishRemark` 的错误注释 | App | 1 行 |
| **P3** | 后端已有但 App 未用：`/api/emergency/*`（爆管推演，赛题亮点，App 无入口）、`/api/report/*`（报表）、`/api/order/{id}/photos` 列表 | App | 需新页面 |

---

## 七、一句话总结

架构本来就是对的——App 和 Web 共用同一个 Spring Boot + PostgreSQL，数据天然同源，**不需要做数据同步**。
现在连不上不是架构问题，是三个具体断点：**IP 过期（立刻修 1 行）**、**照片上传契约不匹配**、**注册接口不存在**；外加一个 `device` 页还是假数据。
