# WaterNet Python AI 研判模块

## 现场照片质检

模块同时提供本机 `8092` 端口的照片质检 HTTP 接口，Java 工单服务在照片上传后调用：

- 分辨率与图片解码检查
- 平均亮度、暗部/高光占比检查
- 基于 Laplacian 方差的清晰度评分
- 32×32 DCT 感知哈希，用于识别重复或高度相似照片

质检结果只作为现场证据辅助，不自动替代人工确认“维修是否完成”。接口健康检查：
`http://127.0.0.1:8092/health`。

照片闭环由 Java 工单接口承接：

| 接口 | 用途 |
|------|------|
| `GET /api/order/{orderId}/photos` | 查询到场照、完工照元数据 |
| `POST /api/order/{orderId}/photos` | 上传照片并触发 Python 质检；`stage=BEFORE/AFTER` |
| `GET /api/order/{orderId}/photos/{photoId}/content` | JWT 保护的图片内容读取 |
| `DELETE /api/order/{orderId}/photos/{photoId}` | 工单完成前删除误上传照片 |

工单只有同时存在一张有效到场照和一张有效完工照时，才能流转为“已完成”。

第四阶段 2：本地动态基线与多源漏损研判、ZeroMQ 数据订阅、结果推送 Java 后端。

## 功能

| 模块 | 说明 |
|------|------|
| `deepseek_client` | Deepseek Chat Completions API（`deepseek-v4-flash`，OpenAI 兼容）鉴权与 JSON 结构化研判 |
| `leak_analyzer` | DMA同步窗口 + MAD动态基线 + 渐进/突发变化检测 + IsolationForest辅助评分 + 候选管段排序 |
| `topology_localizer` | 基于压力残差的可解释 Top-3 候选管段定位（可替换为 EPANET/WNTR 指纹匹配） |
| `zmq_subscriber` | 订阅 C++ `FLOW_AGG`（`tcp://127.0.0.1:15555`） |
| `zmq_publisher` | 推送 `AI_ALARM` 至 Java（`tcp://127.0.0.1:5556`） |
| `pipeline` | 研判流水线编排 |

## 快速启动

```bash
cd ai-python

# 安装依赖
uv sync

# 配置 API Key
copy apikey.env.example apikey.env
# 编辑 apikey.env 填入 Deepseek API Key

# 启动（需 Java 后端 + C++ 引擎已运行）
uv run python main.py
```

## 配置

| 文件 | 说明 |
|------|------|
| `config/ai.env` | ZMQ 地址、研判阈值、Deepseek 参数 |
| `apikey.env` | Deepseek API Key（不入库，已 gitignore） |

## ZeroMQ 端口说明

| 端口 | 角色 | 主题 |
|------|------|------|
| 15555 | C++ PUB → Java/Python SUB | `FLOW_AGG` |
| 5556 | Python PUB → Java SUB | `AI_ALARM` |

Python 使用独立发布端口（5556），避免与 C++ 引擎 PUB 绑定冲突。Java 后端订阅两路地址。

## 联调顺序

1. PostgreSQL
2. `IOT-Simulate/iot_sim.py`
3. Java 后端（`mvn spring-boot:run`）
4. C++ 引擎（`waternet_engine`）
5. 本模块（`uv run python main.py`）

## 无 API Key 演示

未配置 Deepseek API Key 时，模块自动使用**本地动态基线 + 变化检测 + ML辅助评分**模式（`RULE_ONLY_FALLBACK=true`），仍可推送 `AI_ALARM` 触发工单。Deepseek只用于生成处置建议，不能覆盖本地算法的置信度、等级和位置。

## 算法说明

Python按 `zoneId + collectTime` 拼接进水表、末梢表和压力计，计算DMA产销差率与压力变化。
连续窗口的历史数据用中位数和MAD建立稳健基线：累计偏移用于识别渐进式泄漏，单窗口大幅跳变用于识别突发式泄漏；IsolationForest只使用历史窗口训练，当前窗口只做推理。

当前版本输出 DMA 候选管段 Top-3，并在每条候选中携带管段 ID、起止节点、相对排序分数和证据说明。
候选排序是演示拓扑上的可解释结果，不冒充现场标定后的米级定位；后续可用 EPANET/WNTR 生成的泄漏指纹替换定位器接口。

## 回归测试

```powershell
Set-Location ai-python
..\runtime-venv\Scripts\python.exe -B -m pytest -q
```

## 给队友的快速效果演示

无需启动数据库、Java、C++ 或 Deepseek，在 `ai-python` 目录执行：

```powershell
..\runtime-venv\Scripts\python.exe -B demo_algorithm.py
```

脚本会用固定数据依次演示 `normal`、`gradual`、`burst` 三种工况，并打印事件类型、触发窗口、置信度、证据和候选管段。

详细说明见 [Doc/第四阶段2：Python AI模块编码(已完成).md](../Doc/第四阶段2：Python%20AI模块编码(已完成).md)。

### 现场照片质检演示

在项目根目录执行 `.\start-local.ps1` 后，打开 `http://127.0.0.1:5173/`，进入“抢修工单”，打开任意工单详情：

1. 在“到场照”上传现场照片，页面显示图片尺寸、质检状态和原因。
2. 在“完工照”上传维修后照片；两阶段照片均有效后，“标记完成”才可提交。
3. 可访问 `http://127.0.0.1:8092/health` 查看 Python 照片质检服务是否在线。
