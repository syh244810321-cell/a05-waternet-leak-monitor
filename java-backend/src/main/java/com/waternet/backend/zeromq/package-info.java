/**
 * ZeroMQ 消息订阅客户端模块（第一阶段5）。
 *
 * <h2>功能范围</h2>
 * <ol>
 *   <li>本地 Pub/Sub 订阅 C++ 聚合数据（FLOW_AGG）与 Python AI 预警（AI_ALARM）</li>
 *   <li>JSON 解析、通用校验、按主题分流至业务处理器（纯 JSON，无 Protobuf）</li>
 *   <li>实时看板内存缓存 + WebSocket 推送；Python 预警自动生成抢修工单</li>
 *   <li>断连重连、监听线程自愈、全链路日志</li>
 * </ol>
 *
 * <h2>跨语言读写权限（严格执行）</h2>
 * <ul>
 *   <li>C++：负责 IoT 原始数据解析及 {@code device_flow_press} 时序表入库，向外推送聚合结果</li>
 *   <li>Python：负责 AI 漏损研判，向外推送预警消息</li>
 *   <li>Java：仅订阅消费，<strong>禁止写入时序表</strong>，仅工单生成、看板联动、状态推送</li>
 * </ul>
 *
 * <h2>包结构</h2>
 * <pre>
 * zeromq/
 * ├── config/       通信与 WebSocket 配置
 * ├── listener/     订阅套接字与监听线程
 * ├── handler/      主题业务处理器
 * ├── service/      校验、去重、工单、看板、状态
 * ├── controller/   连接状态查询（选做）
 * ├── dto/          跨语言消息体与响应 DTO
 * ├── enums/        消息来源、异常类型、证据类型
 * ├── protocol/     跨语言 JSON 协议常量（v1.0）
 * ├── util/         JSON 编解码
 * └── websocket/    看板 WebSocket 推送
 * </pre>
 */
package com.waternet.backend.zeromq;
