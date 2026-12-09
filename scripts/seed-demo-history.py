#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
生成 90 天演示历史数据（产销差 / 夜间流量 / 抢修工单）。

用法：
    python scripts/seed-demo-history.py > seed.sql
    psql -U postgres -h localhost -d waternet_monitor -f seed.sql

背景：报表模块需要日/周/月/年四种周期的历史数据才能出趋势与环比，
而现场演示库里原本只有 4 天的产销差、夜间流量表更是 0 行。
本脚本生成 90 天合理波动的数据（固定随机种子，结果可复现）。

⚠ 单位约定（踩过坑）：
    dma_balance_stat.balance_rate 存的是**百分数**（如 16.90 表示 16.9%），
    由 BalanceStatService.computeMetrics 计算为 `产销差 / 进水量 × 100`；
    超限阈值 dma_stat_config.balance_rate_threshold 也是百分数（默认 10.00）。
    最初按小数（0.169）生成，导致报表里泄漏率显示成 0.17%。
"""
import random
from datetime import date, datetime, time, timedelta

random.seed(20260917)

ZONES = [1, 2, 3]
END = date(2026, 9, 17)
START = END - timedelta(days=89)          # 90 天

INFLOW_BASE = {1: 38500.0, 2: 36500.0, 3: 34000.0}
RATE_BASE = {1: 18.5, 2: 12.5, 3: 21.5}   # 百分数
RATE_VAR = {1: 1.5, 2: 2.5, 3: 2.0}       # 百分数
BALANCE_THRESHOLD = 10.0                  # 百分数

NIGHT_MIN_BASE = {1: 34.0, 2: 27.0, 3: 58.0}
NIGHT_RISK_THRESHOLD = 50.0

DEVICES = [f"{p}-{s}" for p in ("DC01", "XC02", "NC03")
           for s in ("IN", "TA", "TB", "PA", "PB", "NO")]
ZONE_LABEL = {1: "DMA-YZ-01", 2: "DMA-HS-02", 3: "DMA-FH-03"}

days = [START + timedelta(days=i) for i in range((END - START).days + 1)]

# ---------------- 日产销差 ----------------
daily = {}
for zone in ZONES:
    for i, d in enumerate(days):
        weekday_factor = 0.93 if d.weekday() >= 5 else 1.0
        season = 1.0 + 0.05 * ((i / 89.0) * 6.28318 - 1.5) * 0.2
        noise = random.uniform(0.95, 1.05)
        inflow = INFLOW_BASE[zone] * weekday_factor * season * noise
        rate = RATE_BASE[zone] + random.gauss(0, RATE_VAR[zone])   # 百分数
        rate = max(3.0, min(35.0, rate))
        terminal = inflow * (1 - rate / 100.0)
        daily[(zone, d)] = {
            "inflow": round(inflow, 2),
            "terminal": round(terminal, 2),
            "amount": round(inflow - terminal, 2),
            "rate": round((inflow - terminal) / inflow * 100, 4),   # 百分数
            "over": ((inflow - terminal) / inflow * 100) > BALANCE_THRESHOLD,
        }


def agg(keys):
    inflow = sum(daily[k]["inflow"] for k in keys)
    terminal = sum(daily[k]["terminal"] for k in keys)
    amount = inflow - terminal
    rate = amount / inflow * 100 if inflow else None
    return (round(inflow, 2), round(terminal, 2), round(amount, 2),
            round(rate, 4) if rate is not None else None,
            rate is not None and rate > BALANCE_THRESHOLD)


rows_balance = []
for zone in ZONES:
    for d in days:
        v = daily[(zone, d)]
        rows_balance.append((zone, 1, d, d, v["inflow"], v["terminal"],
                             v["amount"], v["rate"], v["over"]))

    weeks = {}
    for d in days:
        weeks.setdefault(d - timedelta(days=d.weekday()), []).append(d)
    for monday, ds in sorted(weeks.items()):
        inflow, terminal, amount, rate, over = agg([(zone, d) for d in ds])
        rows_balance.append((zone, 2, monday, monday + timedelta(days=6),
                             inflow, terminal, amount, rate, over))

    months = {}
    for d in days:
        months.setdefault(d.replace(day=1), []).append(d)
    for first, ds in sorted(months.items()):
        inflow, terminal, amount, rate, over = agg([(zone, d) for d in ds])
        rows_balance.append((zone, 3, first, max(ds), inflow, terminal, amount, rate, over))

    inflow, terminal, amount, rate, over = agg([(zone, d) for d in days])
    rows_balance.append((zone, 4, date(2026, 1, 1), date(2026, 12, 31),
                         inflow, terminal, amount, rate, over))

# ---------------- 夜间最小流量 ----------------
rows_night = []
for zone in ZONES:
    for d in days:
        mn = NIGHT_MIN_BASE[zone] * random.uniform(0.85, 1.15)
        av = mn * random.uniform(1.25, 1.60)
        samples, valid = 24, random.choice([24, 24, 24, 23, 22])
        rows_night.append((zone, d, round(mn, 2), round(av, 2), samples, valid,
                           round(valid / samples * 100, 2), True, mn > NIGHT_RISK_THRESHOLD))

# ---------------- 抢修工单（补到既有数据之前）----------------
ORDER_END = date(2026, 9, 15)
rows_orders = []
d = START
while d <= ORDER_END:
    for _ in range(random.randint(1, 4)):
        device = random.choice(DEVICES)
        zone = 1 if device.startswith("DC01") else (2 if device.startswith("XC02") else 3)
        level = random.choices([1, 2, 3], weights=[5, 3, 2])[0]
        age = (ORDER_END - d).days
        status = 2 if age > 3 else random.choice([0, 1, 2])
        create_dt = datetime.combine(d, time(random.randint(7, 19), random.randint(0, 59)))
        if status == 2:
            # 完工时间必须晚于报修时间（chk_repair_order_finish_time）
            finish_dt = create_dt + timedelta(hours=random.randint(2, 48),
                                              minutes=random.randint(0, 59))
            finish_sql = f"'{finish_dt.strftime('%Y-%m-%d %H:%M:%S')}'"
        else:
            finish_sql = "NULL"
        loc = f"{ZONE_LABEL[zone]} 管段 P-{random.randint(2, 18)} 附近"
        rows_orders.append(f"('{device}', {level}, '{loc}', {status}, 1, "
                           f"'{create_dt.strftime('%Y-%m-%d %H:%M:%S')}', {finish_sql}, false)")
    d += timedelta(days=1)

# ---------------- 输出 ----------------
out = ["-- 90 天演示历史数据，由 scripts/seed-demo-history.py 生成（seed=20260917）",
       "-- ⚠ balance_rate 为百分数，与 BalanceStatService 口径一致", "BEGIN;", "",
       "-- 清掉重复堆积的旧统计行（重复度曾达 222 倍，会让报表汇总严重偏大）",
       "DELETE FROM dma_balance_stat;", "DELETE FROM dma_night_flow_stat;", "",
       "-- 本脚本生成的工单也要先清掉，否则重跑会不断累加（工单表没有唯一键）",
       f"DELETE FROM repair_order WHERE create_time >= '{START} 00:00:00'"
       f" AND create_time < '{ORDER_END + timedelta(days=1)} 00:00:00';", ""]


def emit(table, cols, rows, fmt, batch=200):
    out.append(f"-- {table}: {len(rows)} 行")
    for i in range(0, len(rows), batch):
        out.append(f"INSERT INTO {table} ({cols}) VALUES")
        out.append(",\n".join(fmt(r) for r in rows[i:i + batch]) + ";")
    out.append("")


emit("dma_balance_stat",
     "zone_id, period_type, start_time, end_time, total_inflow, total_terminal, "
     "balance_amount, balance_rate, is_over_limit",
     rows_balance,
     lambda r: (f"({r[0]}, {r[1]}, '{r[2]} 00:00:00', '{r[3] + timedelta(days=1)} 00:00:00', "
                f"{r[4]}, {r[5]}, {r[6]}, {r[7] if r[7] is not None else 'NULL'}, {str(r[8]).lower()})"))

emit("dma_night_flow_stat",
     "zone_id, stat_date, min_night_flow, avg_night_flow, sample_count, valid_count, "
     "data_validity_rate, is_valid, is_risk",
     rows_night,
     lambda r: (f"({r[0]}, '{r[1]}', {r[2]}, {r[3]}, {r[4]}, {r[5]}, {r[6]}, "
                f"{str(r[7]).lower()}, {str(r[8]).lower()})"))

emit("repair_order",
     "device_id, leak_level, leak_location, order_status, assign_user_id, create_time, "
     "finish_time, is_delete",
     rows_orders, lambda r: r)

out += ["COMMIT;", "",
        "SELECT 'balance rows' AS k, COUNT(*)::text FROM dma_balance_stat",
        "UNION ALL SELECT 'night rows', COUNT(*)::text FROM dma_night_flow_stat",
        "UNION ALL SELECT 'orders', COUNT(*)::text FROM repair_order WHERE is_delete = false;"]

print("\n".join(out))
