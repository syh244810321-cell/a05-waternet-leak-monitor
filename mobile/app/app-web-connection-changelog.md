# App 端对接改动说明（未改 Web / 后端）

> 日期：2026-09-17
> 约束：**只改移动端 App 工程，不动 `vue-frontend` 与 `java-backend`**
> 目标：让 App 连得上 Web 端那套后端（即共用同一个 PostgreSQL 库）
> 校验：8 个改动文件的脚本块全部通过 `node --check`；全 App 63 处 `common/*` 导入逐个核对，0 处失效

---

## 一、先看结论：链路没变，改的是"能不能真正走通"

```
uni-app (App)  ──HTTP/JSON + Bearer JWT──►  java-backend :8081  ──JDBC──►  PostgreSQL:5432
Vue3  (Web)    ──axios + Vite 代理 /api──►  java-backend :8081  ──JDBC──►  PostgreSQL:5432
```

App 依旧**不直连数据库**。改动前的问题不是"要新建一条链路"，而是这条链路上有几个断点：
地址过期、照片接口签错、注册接口不存在。下面逐个说明改了什么、为什么。

---

## 二、改动清单

### 1. `common/api.js` —— 服务器地址：默认值 + 运行时可改

| | 改前 | 改后 |
|---|---|---|
| 默认地址 | `http://127.0.0.1:8081`（已失效） | `http://127.0.0.1:8081`（本机当前 WLAN IP） |
| 能否改 | 只能改代码重新打包 | **登录页「服务器地址」就地改**，写本地存储即生效 |

新增 `apiBase()` / `setApiBase()`，`request`、照片上传、GIS 两个页面的 `web-view` 地址统一走 `apiBase()`。
`BASE_URL` 仍保留导出（= 打包默认值），避免既有引用报错。

> 为什么必须做运行时可改：文件头注释里记着这个 IP 一天跳过 5 次
> （（内网 WLAN 地址在多轮联调中反复变更，已统一替换为交付用演示地址） → 现在 127.0.0.1）。
> 每次都改代码重打包不现实。

### 2. `pages/login/login.vue` —— 新增「服务器地址」面板

放在**登录页**而不是「我的 → 关于系统」：IP 填错时根本登录不进去，"关于系统"页也就进不去。

面板里有三个动作：**保存**（自动补 `http://` 前缀）、**恢复默认**、**测试连接**。
测试连接探的是 `GET /api/iot/status`——它需要登录，所以**返回 401 恰恰说明地址对了**（后端可达），
这是最省事的判据；返回 `200` 说明连上了；请求失败则给出四条排查提示（IP / 后端未启动 / 不同 WiFi / 防火墙 8081）。

登录失败的提示也从"网络错误"改成弹窗，直接把当前地址和排查清单摆出来。

### 3. `common/api.js` —— 照片上传契约修正（最关键的 bug）

| | 改前（错误） | 改后（后端真实契约） |
|---|---|---|
| 路径 | `POST /api/files/upload`（**后端不存在**） | `POST /api/order/{orderId}/photos` |
| 表单 | `file` + `biz=order` | `file` + **`stage`（必填）** + `capturedAt` |
| 返回 | `{ url }` 可直接喂 `<image>` | `{ photoId, photoStage, qualityStatus … }`，**没有公开 URL** |

新增：

- `uploadOrderPhoto(orderId, stage, filePath)` —— `stage` 只接受 `BEFORE`（到场照）/`AFTER`（完工照）
- `fetchOrderPhotos(orderId)` —— 列出已上传照片元数据
- `fetchOrderPhotoLocalPath(orderId, photoId)` —— 用 `uni.downloadFile` **带 Bearer** 换本地临时路径
- `PHOTO_STAGE` 常量

> 为什么不能直接用 URL 渲染：后端照片**故意不暴露静态目录**，读图必须走
> `GET /api/order/{orderId}/photos/{photoId}/content`（要登录 + 工单权限，`Cache-Control: no-store`）。
> 而 `<image src>` 带不了请求头，直接给 URL 只会得到 401 灰图 —— 必须换成本地文件路径。

### 4. `common/api.js` —— 自动压缩到 1MB 以内

新增 `shrinkImage()`：逐轮降质（70 → 55 → 40 → 30），每轮重新量体积，达标即止。

> 为什么必须压缩：后端 `application.yml` **没有配置 `spring.servlet.multipart`**，
> 所以吃 Spring 默认值 **`max-file-size: 1MB`**；而 Service 里写的
> `MAX_UPLOAD_BYTES = 8MB` 只是它自己的二次校验 —— **实际瓶颈是 1MB**。
> 手机原图动辄 3~8MB，不压缩必然被拒，且报错发生在进 Controller 之前（错误信息很含糊）。
> 页面上原先写的"单张 ≤5MB"也是错的，已改。

### 5. `common/api.js` —— `updateOrderStatus` 清理无效字段

改前会传 `finishRemark` / `finishPhotos`，但后端 DTO
`RepairOrderStatusUpdateRequest` **只有 `orderStatus` 一个字段**，
Spring Boot 默认 `FAIL_ON_UNKNOWN_PROPERTIES=false` → 多传的字段被**静默丢弃**，接口还返回 200（假成功）。
现在只传 `orderStatus`，并在注释里把正确做法（走照片接口）写清楚。

### 6. `pages/order/finish.vue` —— 拆成"到场照 + 完工照"两阶段

这是改动前**根本跑不通**的一步：

```java
// RepairOrderManageService.updateStatus
if (target == COMPLETED) {
    if (!photoService.hasValidStage(orderId, PhotoStage.BEFORE)
            || !photoService.hasValidStage(orderId, PhotoStage.AFTER)) {
        throw new BusinessException(ErrorCode.PHOTO_REQUIRED);   // 状态不变更
    }
    order.setFinishTime(LocalDateTime.now());
}
```

即**完工前必须同时存在到场照和完工照各至少一张**，`hasValidStage` 的口径是
`photo_stage` 匹配 且 `quality_status ≠ REJECT` 且 `review_status ≠ REJECT`。

所以页面改成：

- 两组照片：**① 到场照（BEFORE）**、**② 完工照（AFTER）**，每组至少 1 张（上限 3 张）
- 进页面先 `fetchOrderPhotos` 拉已有照片；**已上传的显示为只读缩略图（带"已上传"角标）**，
  避免重复拍摄；本机新选的可删除
- 前端用与后端**完全相同的口径**过滤 `REJECT` 废片，不会到提交时才发现不够
- 提交顺序严格为：**先传两组照片 → 再 PUT `status=2`**（反了必然 `PHOTO_REQUIRED`）
- 提交失败改用弹窗，并在错误信息涉及照片时附加"确认两类照片各有一张且未被判废片"的说明

### 7. `pages/order/detail.vue` —— 完工留痕展示修正

改前读的是 `o.finishRemark` / `o.finishPhotos`，但
`RepairOrderResponse` DTO（实测该文件）**只有**
`orderId / deviceId / deviceTypeName / zoneId / zoneName / leakLevel / leakLevelName /
leakLocation / orderStatus / assignUserName / createTime / finishTime`
——**既没有 `finishRemark` 也没有 `finishPhotos`**，所以那两个字段恒为 `undefined`，
"完工留痕"卡片永远显示"未填写说明或照片"。

现在改为：

- 照片 → `fetchOrderPhotos` + `fetchOrderPhotoLocalPath`，按 **到场照 / 完工照** 分组渲染
- 处理说明 → 读本机缓存（见下条）
- 顺带修掉一个隐患：跳转完工页时用的是 `d.id`，而**主键字段实际叫 `orderId`**，
  `d.id` 恒为 `undefined`，原来只是靠 `|| orderId.value` 兜底才没出问题 → 已改为 `d.orderId`

### 8. 处理说明的本地留痕（`getLocalFinishNote` / `setLocalFinishNote`）

**后端没有任何字段能存处理说明**（全后端搜 `finishRemark` / `finish_remark` / `FinishRecord` 零命中，
工单表、照片表都没有对应列）。在"不改后端"的前提下，只能在 App 侧按 `orderId` 存本地缓存，
详情页从同一份缓存读回，保证本机演示时卡片是完整的。

> ⚠️ **这是有代价的临时方案**，必须清楚：
> **换一台手机、或换账号登录，读不到别人写的处理说明** —— 它不是真正的多人可见留痕。
> 要做成真留痕，需要后端加字段（属后端改动范围）。
> 详情页在"有照片但无说明"时会显示一行提示说明这个局限，不会假装数据都在。

### 9. `pages/register/register.vue` —— 自助注册改为「账号获取说明」

`AuthController` 只有 6 个端点（login / refresh / logout / logout-all / me / change-password），
**没有 `/api/auth/register`**；且 `SecurityConfig` 只放行两个匿名端点：

```java
.requestMatchers("/api/auth/login", "/api/auth/refresh").permitAll()
.anyRequest().authenticated()
```

即注册接口既不存在、即便存在也会先被 401 拦掉。原页面"1.2s 后提示注册成功"是纯 mock。

在不动后端的前提下，正确做法是**如实引导**而不是伪造成功。页面改为：

- 说明"账号由管理员创建"，并解释原因（RBAC 权限模型下开放自助注册会让数据权限分级失效）
- 三步指引：联系管理员 → 管理员在 **系统管理 → 用户管理 → 新增用户** 建号 → 回来登录
- 附密码规则（8~32 位，含字母+数字+特殊字符）
- `api.js` 里的 `register()` 改为**明确失败**并给出原因，防止后续误用

登录页同步调整：分段控件"注册"→"**获取账号**"、"立即注册"→"**联系管理员开通**"，避免两页说法冲突。

### 10. `pages/me/about.vue`

显示 `apiBase()`（当前生效地址，而非打包默认值），补一行"数据库 PostgreSQL · 与 Web 端同一库"，
并提示可在登录页修改地址。

### 11. `common/api.js` —— 补上续期令牌的接收（**这是个必现的掉线 bug**）

后端在「活跃操作自动续期」时，会用响应头 `X-New-Access-Token` 下发新令牌。
**Web 端 `utils/request.ts` 处理了，App 端原先漏了。**

漏掉会怎样：`JwtTokenProvider.shouldRenew` 在「剩余有效期 ≤ 30 分钟」时签发新令牌，
**同时把会话的 `access_jti` 换成新令牌的 jti**；而 `JwtAuthenticationFilter` 每个请求都要求
「令牌 jti == 当前活跃会话 access_jti」。客户端不换用新令牌 → 旧令牌 jti 立刻对不上 → **下一次请求就 401**。

按配置（`access-token-expire-hours: 2`、`renew-threshold-minutes: 30`）推算：
**大约连续使用 90 分钟后必然触发**，表现为「用着用着突然被踢回登录页」。

修法：新增 `absorbNewToken(res.header)`，在 `request()` 与 `uploadOrderPhoto()` 的成功回调**最前面**调用
（要赶在判断 `code` 之前，失败响应也可能带着新令牌）。已兼容 header 名大小写不确定的情况。

### 12. 顺带纠正一条错误注释

原 `logoutApi` 注释写「单端登出：只销毁当前端会话，其它端不受影响」，与实现不符：
后端 `TokenSessionService.logoutCurrent` 内部调的是 `deactivateAllByUserId(userId)`，
**会把该用户所有会话一并失效**。已改正（因系统本就是单设备登录，实际效果无差别，但注释不该骗人）。

---

## 三、改动文件一览

| 文件 | 改动性质 |
|---|---|
| `common/api.js` | 地址机制、照片接口契约、压缩、状态接口清理、注册停用、本地留痕 |
| `pages/login/login.vue` | 新增「服务器地址」面板 + 探活；失效提示改为可操作弹窗 |
| `pages/order/finish.vue` | 双阶段照片（BEFORE/AFTER）+ 先传图后改状态 |
| `pages/order/detail.vue` | 完工留痕按后端真实接口取数；修 `d.id` → `d.orderId` |
| `pages/register/register.vue` | 自助注册 → 账号获取说明 |
| `pages/me/about.vue` | 显示生效地址 + 数据库来源说明 |
| `pages/gis/gis.vue`、`pages/gis/focus.vue` | `web-view` 的 `?base=` 改用 `apiBase()` |

**未改动**：`vue-frontend`（Web）、`java-backend`（后端）、`pages/device/device.vue`（见下）。

---

## 四、仍未解决 / 需要你决策的

| # | 事项 | 说明 |
|---|---|---|
| 1 | **`pages/device/device.vue` 仍是纯 mock** | 全 App 唯一没接后端的页（18 台设备硬编码）。它不影响"连得上"，是数据真实性问题。接法：`/api/device/list` 台账 + `/api/gis/overview`.deviceReadings 读数，按 `deviceId` join，分区名从 `/api/dma/list` 补（`deviceReadings` 只有 `zoneId` 没 `zoneName`）。**要不要现在做？** |
| 2 | **处理说明只能本地留痕** | 见改动 8。要么接受"仅本机可见"，要么让后端加字段。 |
| 3 | **注册功能仍缺失** | 见改动 9。要么维持"管理员建号"，要么后端补 `register` + 加进 `permitAll`。 |
| 4 | 登录页「微信登录」「忘记密码」 | 后端同样无接口，目前仍是 toast 占位。 |
| 5 | 手机端联调前提 | 同局域网 + 电脑 IP 正确（现在可在登录页改）+ 防火墙放行 8081 + **后端已启动**（本次诊断时实测 8081 未运行）。 |

---

## 五、验证方式（建议按序做）

1. **后端先起来**：启动 java-backend（8081）与 PostgreSQL（5432）。
2. **登录页 → 服务器地址 → 测试连接**：看到"后端可达（需登录才取数据）"即说明地址对了。
3. **登录** → 首页应能出 KPI（`/api/device/statistics`、`/api/order/statistics`）。
4. **工单页 → 进一条"处理中"的工单 → 标记完工**：
   - 拍一张到场照 + 一张完工照（验证压缩与上传）
   - 提交后返回详情页，"完工留痕"应显示说明 + 两组照片
5. **换一张"待接单"的工单**：点"接单并开始处理"应变为"处理中"（`status=1`，不需要照片）。
6. **故意只拍一张就提交**：应被前端拦下；若绕过，后端会返回 `PHOTO_REQUIRED`，弹窗给出提示。

---

## 六、实测记录（2026-09-17 15:20~15:30，本机实跑）

### 6.1 🔴 一个会白白折腾很久的坑：`SERVER__PORT` 环境变量

首次用 jar 拉起后端，日志是：

```
Tomcat initialized with port 0 (http)
Tomcat started on port 54796 (http)          ← 随机端口，不是 8081
```

原因：会话环境里存在 **`SERVER__PORT=0`**。Spring 的宽松绑定会把它映射成 `server.port`，
而**环境变量的优先级高于 `application.yml`** —— 于是 yml 里明明写着 `server.port: 8081`，
却被顶成了 `0`（0 = 随机取一个空闲端口）。

用 `env -u SERVER__PORT java -jar ...` 重启后立刻正常：

```
Tomcat initialized with port 8081 (http)
Tomcat started on port 8081 (http) with context path '/'
```

> **排障口径**：只要看到 `Tomcat initialized with port 0` 或随机端口，
> **先去查环境变量，不要怀疑 `application.yml`。**
>
> 自查（在**普通 PowerShell 窗口**里跑，不要在当前代理会话里跑）：
> ```powershell
> PS> $env:SERVER__PORT
> # 若真有输出，清掉用户级变量后重开终端：
> PS> [Environment]::SetEnvironmentVariable('SERVER__PORT', $null, 'User')
> ```
> 或启动时显式覆盖：`java -jar target/java-backend-0.1.0.jar --server.port=8081`
>
> 本会话里同环境还有 `editor_sdk_port=39099`，推测这两个变量是桌面端运行时注入的，
> 大概率**只影响代理会话、不影响你自己开的 PowerShell 窗口**。
> 但 `reg query` 被安全策略禁用，未能确认是否持久 —— 请自行核对。

### 6.2 网络可达性

| 检查项 | 结果 |
|---|---|
| `localhost:8081/api/iot/status` | HTTP **401** ✅ 可达（该接口需登录，401 即正常） |
| `127.0.0.1:8081/api/iot/status` | HTTP **401** ✅ **局域网可达（手机用的就是它）** |
| 监听地址 | `0.0.0.0:8081` ✅ 不是只听 localhost |

### 6.3 App 实际调用的接口（逐个实跑）

登录 `admin / Admin@12345` 拿到 token 后，**15 个接口全部 HTTP 200 + `code=0`**：

```
/api/auth/login                     /api/auth/me
/api/device/statistics              /api/order/statistics
/api/dma/list                       /api/gis/overview
/api/iot/chart-devices              /api/order/page
/api/pressure/global                /api/pressure/zone/list
/api/dma/balance/all?period=DAY     /api/users
/api/roles                          /api/permissions
/api/login-logs                     /api/zmq/dashboard
```

> 值得一提：`/api/dma/balance/all?period=DAY` **现在返回正常数据**了
> （早先的盘点里它返回 `data:null`，看来是当时还没触发统计计算，不是接口坏了）。

### 6.4 照片全链路（本次改动的核心，实测通过）

在一张真实工单（`67a4ed57-…`，设备 NC03-TB，状态=处理中）上完整跑了一遍：

| 步骤 | 结果 |
|---|---|
| ① 上传前照片数 | 0 |
| ② `POST /photos` stage=**AFTER** | ✅ OK，返回 `photoId`，`qualityStatus=WARN` |
| ② `POST /photos` stage=**BEFORE** | ✅ OK，返回 `photoId`，`qualityStatus=WARN` |
| ③ 上传后照片数 | **2** ✅ |
| ④ `GET /photos/{photoId}/content` | ✅ HTTP 200，`Content-Type: image/jpeg`，1438 字节（上传的 PNG 被后端归一化成 JPEG，符合设计） |
| ⑤ 逐张 `DELETE` | ✅ 均 HTTP 200 / code=0 |
| ⑥ 清理后照片数 | **0** ✅ 与上传前一致 |

> 测试数据已全部删除，**没有在演示库里留下垃圾**。
> `qualityStatus=WARN` 是因为上传的是 logo 图、被 AI 质检判为疑似重复/低质量 —— 不影响功能，
> 说明后端 `PhotoAiClient` 那一层也在正常工作。

### 6.5 完工前置条件（验证"必须先传图"）

| 操作 | 结果 |
|---|---|
| 无照片直接 `PUT status=2` | `code=3206`「**完成工单前需上传有效的到场照和完工照**」 |
| 带 `finishRemark` 再试一次 | 同样 `code=3206`，**没有报"未知字段"** → 证明该字段被静默丢弃，删掉它是正确决定 |
| 复核工单状态 | 仍为 **1**（未被改动，说明前置校验确实拦住了） |

### 6.6 顺带纠正：Maven 没有被破坏

上一轮说"Maven 是坏的"——**那是误判**。`mvn.cmd -v` 实测正常：

```
Apache Maven 3.9.16
Java version: 21.0.12, runtime: 本机 JDK
```

之前那次失败，是因为在 Git Bash 里调了 **bash 版 mvn 脚本**，而环境里只设了 `MAVEN_HOME`、
没有 `M2_HOME`，bash 包装脚本找不到 classworlds 才报
`ClassNotFoundException: org.codehaus.plexus.classworlds.launcher.Launcher`。

**`start-all.bat` 走的是 `mvn.cmd`，不受影响，启动脚本本身没问题。**

### 6.7 仍未验证的部分

| 项 | 说明 |
|---|---|
| Windows 防火墙入站 8081 | `netsh` 被安全策略禁用，读不到规则。**手机第一次连不上大概率就是它** —— 后端启动时若弹窗询问，务必勾选「专用网络」并允许 |
| 手机真机连通 | 需你在 HBuilderX 里运行到手机实测 |
| 真机拍照上传 | 上面的上传测试是从电脑发起的；手机上 `uni.chooseImage` + `uni.compressImage` + `uni.uploadFile` 的组合需实测一次 |
| MQTT / Modbus / Python-AI | 未启动，后端日志会持续刷重连错误（不影响 HTTP 接口，属正常噪声） |

