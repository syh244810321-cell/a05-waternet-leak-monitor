# java-backend — 智慧水务供水管网系统后端

Spring Boot 3.5 单体后端，提供 REST API、WebSocket 实时看板、JWT/RBAC 鉴权、DMA 漏损统计、IoT 数据接入与 ZeroMQ 跨语言消息订阅。

---

## 技术栈

| 组件 | 版本/说明 |
|------|-----------|
| Java | 25（LTS） |
| Spring Boot | 3.5.x |
| MyBatis-Plus | 3.5.x |
| PostgreSQL | 18+（PostGIS + TimescaleDB） |
| JWT | jjwt 0.12 |
| ZeroMQ | JeroMQ |
| MQTT | Eclipse Paho |
| Modbus | j2mod（TCP 客户端） |

---

## 模块结构

```
com.waternet.backend/
├── auth/          # JWT 登录、RBAC 权限、用户/角色
├── device/        # 管网设备台账 CRUD
├── dma/           # DMA 夜间最小流量、产销差统计
├── pressure/      # 管网压力调度参数（YAML）
├── iot/           # MQTT 订阅 + Modbus 轮询 + 时序入库
├── zeromq/        # C++/Python 消息订阅 + 看板 WebSocket
├── order/         # 抢修工单查询
└── config/        # Security、全局配置
```

---

## 快速启动

### 前置条件

1. PostgreSQL 已初始化（见项目根目录 SQL 脚本）
2. JDK 17+（实测 21）、Maven 3.9+

```bash
# 数据库脚本（根目录，按顺序）
psql -U postgres -d waternet_monitor -f create_base.sql
psql -U postgres -d waternet_monitor -f auth_schema.sql
psql -U postgres -d waternet_monitor -f dma_schema.sql
psql -U postgres -d waternet_monitor -f device_name_schema.sql   # 设备名称字段
```

### 启动

```bash
cd java-backend
mvn spring-boot:run
```

- 默认端口：**8081**
- 激活配置：`dev`（`application-dev.yml`）
- 默认管理员：`admin` / `Admin@12345`（首次空库自动初始化）
- 普通用户：`worker1` / `Worker@2026`（手建于 `waternet_monitor`，角色 `NORMAL_USER`，权限继承 role 1 的 42 条）

---

## 配置说明

主配置：`src/main/resources/application-dev.yml`

| 配置节点 | 说明 |
|----------|------|
| `spring.datasource.*` | PostgreSQL 连接 |
| `waternet.jwt.*` | JWT 密钥与过期策略 |
| `waternet.zmq.*` | ZeroMQ 订阅地址与主题 |
| `waternet.iot.*` | MQTT/Modbus 接入、演示种子、异常阈值 |
| `waternet.pressure.*` | 压力调度 YAML 文件路径 |

IoT 演示设备：`waternet.iot.demo-seed.enabled=true` 时自动写入 **3 个 DMA 分区 + 33 台命名设备**（与 `IOT-Simulate/sim_config.py` 对齐）。

---

## 主要 API

| 前缀 | 功能 |
|------|------|
| `/api/auth/**` | 登录、刷新 Token、当前用户菜单 |
| `/api/device/**` | 设备台账 CRUD |
| `/api/dma/**` | DMA 漏损统计 |
| `/api/pressure/**` | 压力调度配置 |
| `/api/iot/**` | IoT 接入状态、时序曲线 |
| `/api/zmq/**` | ZeroMQ 状态、看板快照 |
| `/api/order/**` | 抢修工单 |
| `/ws/dashboard` | 实时看板 WebSocket |

### IoT 时序看板接口

```http
GET /api/iot/chart-devices          # 可绘曲线设备列表
GET /api/iot/timeseries?deviceId=DC01-IN&minutes=30
GET /api/iot/status                 # 接入状态
```

---

## 联调顺序（IoT + 前端看板）

1. 启动 `IOT-Simulate/iot_sim.py`（MQTT Broker :1883 + Modbus :5020）
2. 启动本后端
3. 启动 `vue-frontend`（Vite 代理至 8081）
4. 登录后在系统首页查看**时序折线图**

---

## 打包

```bash
mvn clean package -DskipTests
java -jar target/java-backend-0.1.0.jar
```

---

## 相关文档

- [项目根 README](../README.md)
- [Doc/第三阶段：物联网数据接入编码(已完成).md](../Doc/第三阶段：物联网数据接入编码(已完成).md)
- [IOT-Simulate/README.md](../IOT-Simulate/README.md)
