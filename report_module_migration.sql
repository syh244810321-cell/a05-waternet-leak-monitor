-- ============================================================================
-- 报表模块迁移
--
-- 1) 放宽 dma_balance_stat.period_type 约束：原为 IN (1,2,3)，只支持日/周/月；
--    新增年报需要 period_type = 4（StatPeriod.YEAR）。
-- 2) 新建 report_record 报表快照表：定时任务生成的报表按周期归档，
--    存结构化 JSON + Markdown 两份，历史可回溯、不随业务数据变动而改变。
--
-- 幂等：全部语句可重复执行。
-- 执行：psql -U postgres -h localhost -d waternet_monitor -f report_module_migration.sql
-- ============================================================================

BEGIN;

-- ---------- 1) period_type 约束放宽到 1~4 ----------
ALTER TABLE dma_balance_stat
    DROP CONSTRAINT IF EXISTS chk_dma_balance_stat_period;

ALTER TABLE dma_balance_stat
    ADD CONSTRAINT chk_dma_balance_stat_period
    CHECK (period_type IN (1, 2, 3, 4));

COMMENT ON COLUMN dma_balance_stat.period_type IS '统计周期：1=日 2=周 3=月 4=年';

-- ---------- 2) 报表快照表 ----------
CREATE TABLE IF NOT EXISTS report_record (
    report_id     BIGSERIAL      PRIMARY KEY,
    period_type   SMALLINT       NOT NULL,
    period_start  DATE           NOT NULL,
    period_end    DATE           NOT NULL,
    title         VARCHAR(120)   NOT NULL,
    summary       TEXT,
    content_json  JSONB          NOT NULL,
    content_md    TEXT           NOT NULL,
    create_time   TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_report_record_period CHECK (period_type IN (1, 2, 3, 4)),
    CONSTRAINT chk_report_record_range  CHECK (period_end >= period_start),
    -- 同一周期同一区间只保留一条：定时任务重跑时覆盖而不是堆积
    CONSTRAINT uq_report_record UNIQUE (period_type, period_start, period_end)
);

CREATE INDEX IF NOT EXISTS idx_report_record_period
    ON report_record (period_type, period_start DESC);

CREATE INDEX IF NOT EXISTS idx_report_record_create_time
    ON report_record (create_time DESC);

COMMENT ON TABLE  report_record             IS '报表快照（日/周/月/年）';
COMMENT ON COLUMN report_record.period_type IS '统计周期：1=日 2=周 3=月 4=年';
COMMENT ON COLUMN report_record.period_start IS '统计区间起始日（含）';
COMMENT ON COLUMN report_record.period_end   IS '统计区间结束日（含）';
COMMENT ON COLUMN report_record.content_json IS '结构化指标，供前端渲染与导出使用';
COMMENT ON COLUMN report_record.content_md   IS 'Markdown 正文，供直接阅读与复制';

COMMIT;

-- 校验
SELECT 'period_type constraint' AS item, pg_get_constraintdef(oid) AS detail
FROM pg_constraint
WHERE conrelid = 'dma_balance_stat'::regclass AND conname = 'chk_dma_balance_stat_period'
UNION ALL
SELECT 'report_record', 'created, rows=' || COUNT(*)::text FROM report_record;
