package com.waternet.backend.dma.enums;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.temporal.TemporalAdjusters;

/**
 * 产销差统计周期类型，对应 dma_balance_stat.period_type 值域 1~4。
 * <p>每种类型提供从"目标日期"计算统计区间 [startTime, endTime) 的工厂方法，
 * 调用方无需关心具体的时间边界计算逻辑。</p>
 */
public enum StatPeriod {

    /** 日统计：目标日 00:00:00 ~ 次日 00:00:00 */
    DAY((short) 1, "日"),

    /** 周统计：目标日所在周的周一 00:00:00 ~ 下周一 00:00:00（ISO 8601 周） */
    WEEK((short) 2, "周"),

    /** 月统计：目标日所在月的第一天 00:00:00 ~ 下月第一天 00:00:00 */
    MONTH((short) 3, "月"),

    /** 年统计：目标日所在年的 1 月 1 日 00:00:00 ~ 次年 1 月 1 日 00:00:00 */
    YEAR((short) 4, "年");

    private final short value;
    private final String label;

    StatPeriod(short value, String label) {
        this.value = value;
        this.label = label;
    }

    public short getValue() {
        return value;
    }

    public String getLabel() {
        return label;
    }

    /**
     * 根据目标日期计算统计区间起始时间。
     *
     * @param targetDate 目标日期
     * @return 统计区间起始时间（闭区间）
     */
    public LocalDateTime resolveStartTime(LocalDate targetDate) {
        return switch (this) {
            case DAY   -> targetDate.atStartOfDay();
            case WEEK  -> targetDate.with(java.time.DayOfWeek.MONDAY).atStartOfDay();
            case MONTH -> targetDate.with(TemporalAdjusters.firstDayOfMonth()).atStartOfDay();
            case YEAR  -> targetDate.with(TemporalAdjusters.firstDayOfYear()).atStartOfDay();
        };
    }

    /**
     * 根据目标日期计算统计区间结束时间（开区间）。
     *
     * @param targetDate 目标日期
     * @return 统计区间结束时间（开区间，即 SQL 中使用 {@code <} 而非 {@code <=}）
     */
    public LocalDateTime resolveEndTime(LocalDate targetDate) {
        return switch (this) {
            case DAY   -> targetDate.plusDays(1).atStartOfDay();
            case WEEK  -> targetDate.with(java.time.DayOfWeek.MONDAY).plusWeeks(1).atStartOfDay();
            case MONTH -> targetDate.with(TemporalAdjusters.firstDayOfNextMonth()).atStartOfDay();
            case YEAR  -> targetDate.with(TemporalAdjusters.firstDayOfNextYear()).atStartOfDay();
        };
    }

    /**
     * 根据数值解析枚举实例。
     *
     * @param value 数据库存储的 period_type 整数值
     * @return 对应枚举常量
     * @throws IllegalArgumentException 未知值
     */
    public static StatPeriod fromValue(short value) {
        for (StatPeriod period : values()) {
            if (period.value == value) {
                return period;
            }
        }
        throw new IllegalArgumentException("未知统计周期类型: " + value);
    }
}
