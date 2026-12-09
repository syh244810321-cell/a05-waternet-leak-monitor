package com.waternet.backend.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import com.waternet.backend.common.mybatis.JsonbTypeHandler;
import lombok.Data;

import java.time.LocalDate;
import java.time.LocalDateTime;

/**
 * 报表快照实体，对应 report_record 表。
 *
 * <p>定时任务按日/周/月/年生成报表后落库归档：结构化指标存 {@code content_json}，
 * Markdown 正文存 {@code content_md}。快照一旦生成就固定下来，
 * <b>不会随业务数据后续变动而改变</b> —— 这是"报表"和"实时看板"的本质区别。</p>
 *
 * <p>唯一约束 (period_type, period_start, period_end) 保证同一周期重复生成时是覆盖而非堆积
 * （dma_balance_stat 曾因重复跑任务堆积出 222 倍的重复行，报表汇总会被放大成完全错误的结果）。</p>
 */
@Data
@TableName(value = "report_record", autoResultMap = true)
public class ReportRecord {

    @TableId(value = "report_id", type = IdType.AUTO)
    private Long reportId;

    /** 统计周期：1=日 2=周 3=月 4=年 */
    private Short periodType;

    /** 统计区间起始日（含） */
    private LocalDate periodStart;

    /** 统计区间结束日（含） */
    private LocalDate periodEnd;

    /** 报表标题，例如「2026-09-17 日报」 */
    private String title;

    /** 一句话摘要，用于列表页与推送 */
    private String summary;

    /** 结构化指标（JSON），供前端渲染与导出使用。jsonb 列必须走专用 TypeHandler */
    @TableField(value = "content_json", typeHandler = JsonbTypeHandler.class)
    private String contentJson;

    /** Markdown 正文 */
    private String contentMd;

    /** 生成时间 */
    private LocalDateTime createTime;
}
