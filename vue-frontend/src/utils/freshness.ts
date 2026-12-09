/**
 * 读数新鲜度判定（**前端侧**）。
 *
 * ## 为什么不能只用后端下发的 `stale` 标志
 *
 * 一张图 / 大屏的 telemetry **优先取 WebSocket 快照**
 * （见 `GisMapView` 的 `telemetry` computed：`snapshot.value?.deviceReadings` 优先）。
 * 而 WS 只在**有新读数时**才广播（`RealtimeDashboardService.broadcastSnapshot()` 挂在数据入库之后）。
 *
 * 后果：采集一停就不再广播，前端手里的 `stale` 会永远停在最后一次广播时的 `false` ——
 * **恰好是它最该变成 true 的时候**。更极端的情况是 WS 连接断掉，
 * `snapshot` 会永远停在最后一帧。
 *
 * 所以显示层的新鲜度**必须由前端按 `collectTime` 自己算**：
 * 只要时间在走，它就能正确变成"离线"，不依赖任何一次推送。
 *
 * 后端那个 `stale` 标志仍然有用 —— 它管的是**报警判定**（噪声异常点跳过过期读数），
 * 那部分跑在服务端，不受前端推送影响。
 *
 * ## 阈值
 *
 * 与后端 `waternet.realtime.reading-ttl-seconds`（默认 300）保持一致。
 * 改一边记得改另一边 —— 这是刻意的重复：一个在服务端判报警，一个在浏览器判显示，
 * 两者不能共用一份（前端拿不到后端配置，且 WS 断连时后端根本没机会下发）。
 */
export const READING_TTL_SECONDS = 300

/**
 * 时间戳版本（底层）：`collectTime` 距今是否超过 TTL。
 *
 * 注意 `collectTime` 是后端 `LocalDateTime` 序列化出来的无时区字符串
 * （形如 `2026-09-21T12:21:59`），`Date.parse` 会按**本地时间**解析 —— 与后端同时区，符合预期。
 *
 * ⚠ 业务代码一般该用 {@link isReadingStale}（收读数对象），不是这个。
 */
export function isCollectTimeStale(
  collectTime: string | null | undefined,
  ttlSeconds: number = READING_TTL_SECONDS,
  now: number = Date.now(),
): boolean {
  if (!collectTime) return false
  const at = Date.parse(collectTime)
  if (Number.isNaN(at)) return false
  return now - at > ttlSeconds * 1000
}

/** 读数的形状（只要这两个字段，不绑定具体 DTO） */
export interface StalenessInput {
  collectTime?: string | null
  stale?: boolean
}

/**
 * 单条读数是否过期：**前端按 collectTime 自算**，或后端已标 `stale`。
 *
 * 两个条件取或：前端自算保证"采集停了也能变离线"（不依赖任何一次推送），
 * 后端标志则在 TTL 配置与前端不一致时兜底。
 */
export function isReadingStale(
  reading: StalenessInput | undefined,
  ttlSeconds: number = READING_TTL_SECONDS,
  now: number = Date.now(),
): boolean {
  if (!reading) return false
  return isCollectTimeStale(reading.collectTime, ttlSeconds, now) || reading.stale === true
}

/**
 * 所有设备读数是否都已过期（= 采集链路整体停摆）。
 *
 * 只在**全部**过期时才判定停摆：个别设备慢一拍不该让整张图变灰。
 * 用于把管段的压力着色压暗成背景 —— 否则管网会继续显示**冻结的压力配色**，
 * 看起来像数据还在流动。
 *
 * 没有任何读数（`seen === 0`）时返回 false：刚启动还没数据 ≠ 采集停了，
 * 那种情况该显示"暂无数据"，不该整屏变灰。
 */
export function allReadingsStale(
  deviceIds: Iterable<string>,
  readings: Map<string, StalenessInput>,
  ttlSeconds: number = READING_TTL_SECONDS,
  now: number = Date.now(),
): boolean {
  let seen = 0
  for (const id of deviceIds) {
    const reading = readings.get(id)
    if (!reading) continue
    seen++
    if (!isReadingStale(reading, ttlSeconds, now)) return false
  }
  return seen > 0
}
