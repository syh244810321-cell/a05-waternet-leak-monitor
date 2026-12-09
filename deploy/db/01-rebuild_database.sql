-- ============================================================
-- 智慧水务 — 数据库一键重建脚本
-- PostgreSQL + PostGIS + TimescaleDB
--
-- 合并来源：create_base.sql + auth_schema.sql + dma_schema.sql + device_name_schema.sql
--
-- 用法：
--   psql -U postgres -d waternet_monitor -f rebuild_database.sql
--
-- 说明：
--   1. 若 public 模式下已存在业务表，先移除 TimescaleDB 策略并 DROP 全部业务表
--   2. 再按最新结构从零创建（含 pipe_device.device_use / device_name 等字段）
--   3. 演示 DMA/设备数据由 Java 启动时 IotDemoDataInitializer 自动种子化，本脚本不含业务数据
-- ============================================================

\encoding UTF8
SET client_encoding = 'UTF8';

-- ============================================================
-- 0. 编码校验（等同 MySQL utf8mb4）
-- ============================================================
DO $$
DECLARE
    db_encoding TEXT;
BEGIN
    SELECT pg_encoding_to_char(d.encoding)
      INTO db_encoding
      FROM pg_database AS d
     WHERE d.datname = current_database();

    IF db_encoding IS DISTINCT FROM 'UTF8' THEN
        RAISE EXCEPTION 'Current database encoding is %, required UTF8. Recreate with: CREATE DATABASE ... ENCODING ''UTF8'' TEMPLATE template0;', db_encoding;
    END IF;
END $$;

-- ============================================================
-- 1. 检测并清理已有业务表
-- ============================================================
DO $$
DECLARE
    app_table_count INTEGER;
BEGIN
    SELECT COUNT(*)
      INTO app_table_count
      FROM information_schema.tables
     WHERE table_schema = 'public'
       AND table_name IN (
           'sys_user', 'sys_role', 'sys_permission', 'sys_role_permission',
           'sys_user_session', 'sys_token_blacklist', 'sys_login_log', 'sys_role_change_log',
           'dma_zone', 'pipe_device', 'pipe_topology', 'repair_order', 'repair_order_photo',
           'device_flow_press', 'device_noise_data',
           'dma_stat_config', 'dma_night_flow_stat', 'dma_balance_stat'
       );

    IF app_table_count > 0 THEN
        RAISE NOTICE '检测到 % 张已有业务表，开始清理...', app_table_count;
    ELSE
        RAISE NOTICE '未检测到业务表，跳过清理，直接构建';
        RETURN;
    END IF;
END $$;

-- TimescaleDB 保留策略（表存在时才移除）
-- 注意：remove_retention_policy() 第一个参数类型为 REGCLASS，直接传字符串时
-- PostgreSQL 会在解析阶段就尝试解析表名，if_exists 参数无法挽救，
-- 因此空库上必须先用 to_regclass() 判断表是否存在，否则会报“关系不存在”并中断脚本。
DO $$
BEGIN
    IF to_regclass('public.device_flow_press') IS NOT NULL THEN
        PERFORM remove_retention_policy('device_flow_press', if_exists => TRUE);
    END IF;

    IF to_regclass('public.device_noise_data') IS NOT NULL THEN
        PERFORM remove_retention_policy('device_noise_data', if_exists => TRUE);
    END IF;
END $$;

-- 按依赖顺序删除（子表 → 父表）
DROP TABLE IF EXISTS sys_token_blacklist       CASCADE;
DROP TABLE IF EXISTS sys_login_log             CASCADE;
DROP TABLE IF EXISTS sys_role_change_log       CASCADE;
DROP TABLE IF EXISTS sys_user_session          CASCADE;
DROP TABLE IF EXISTS sys_role_permission       CASCADE;
DROP TABLE IF EXISTS dma_night_flow_stat       CASCADE;
DROP TABLE IF EXISTS dma_balance_stat          CASCADE;
DROP TABLE IF EXISTS dma_stat_config           CASCADE;
DROP TABLE IF EXISTS device_flow_press         CASCADE;
DROP TABLE IF EXISTS device_noise_data         CASCADE;
DROP TABLE IF EXISTS repair_order_photo        CASCADE;
DROP TABLE IF EXISTS repair_order              CASCADE;
DROP TABLE IF EXISTS pipe_topology             CASCADE;
DROP TABLE IF EXISTS pipe_device               CASCADE;
DROP TABLE IF EXISTS dma_zone                    CASCADE;
DROP TABLE IF EXISTS sys_permission            CASCADE;
DROP TABLE IF EXISTS sys_role                  CASCADE;
DROP TABLE IF EXISTS sys_user                  CASCADE;

DO $$ BEGIN RAISE NOTICE '业务表清理完成'; END $$;

-- ============================================================
-- 2. 扩展
-- ============================================================
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- ============================================================
-- 3. 应用层（顶层）
-- ============================================================

CREATE TABLE sys_user (
    user_id             SERIAL          PRIMARY KEY,
    user_name           VARCHAR(32)     NOT NULL,
    user_pwd            VARCHAR(128)    NOT NULL,
    user_role           SMALLINT        NOT NULL DEFAULT 0,
    phone               VARCHAR(11),
    create_time         TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    user_status         BOOLEAN         NOT NULL DEFAULT TRUE,
    is_delete           BOOLEAN         NOT NULL DEFAULT FALSE,
    login_error_count   SMALLINT        NOT NULL DEFAULT 0,
    lock_end_time       TIMESTAMP,
    must_change_pwd     BOOLEAN         NOT NULL DEFAULT FALSE,
    pending_role        SMALLINT,

    CONSTRAINT uq_sys_user_user_name UNIQUE (user_name),
    CONSTRAINT chk_sys_user_role CHECK (user_role IN (0, 1)),
    CONSTRAINT chk_sys_user_pending_role CHECK (pending_role IS NULL OR pending_role IN (0, 1)),
    CONSTRAINT chk_sys_user_login_error_count CHECK (login_error_count >= 0 AND login_error_count <= 5)
);

COMMENT ON TABLE  sys_user IS '系统用户表（业务应用层）';
COMMENT ON COLUMN sys_user.user_pwd IS '密码加密存储（BCrypt/Argon2）';
COMMENT ON COLUMN sys_user.user_role IS '0=普通用户 1=超级管理员';
COMMENT ON COLUMN sys_user.must_change_pwd IS '是否强制下次登录修改密码';
COMMENT ON COLUMN sys_user.pending_role IS '待下次登录生效的角色';
COMMENT ON COLUMN sys_user.login_error_count IS '连续输错5次自动锁定账号';

CREATE TABLE repair_order (
    order_id            UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id           VARCHAR(36)     NOT NULL,
    leak_level          SMALLINT        NOT NULL,
    leak_location       TEXT,
    order_status        SMALLINT        NOT NULL DEFAULT 0,
    assign_user_id      INTEGER,
    create_time         TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finish_time         TIMESTAMP,
    zone_id             INTEGER,
    event_type          VARCHAR(16),
    confidence          NUMERIC(5, 4),
    evidence_type       VARCHAR(32),
    model_version       VARCHAR(64),
    candidate_pipes     JSONB,
    is_delete           BOOLEAN         NOT NULL DEFAULT FALSE,

    CONSTRAINT chk_repair_order_status CHECK (order_status IN (0, 1, 2)),
    CONSTRAINT chk_repair_order_confidence CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    CONSTRAINT chk_repair_order_event_type CHECK (
        event_type IS NULL OR event_type IN ('GRADUAL', 'BURST', 'UNKNOWN')
    ),
    CONSTRAINT chk_repair_order_finish_time CHECK (
        finish_time IS NULL OR finish_time > create_time
    )
);

CREATE INDEX idx_repair_order_status ON repair_order (order_status);
CREATE INDEX idx_repair_order_zone_open
    ON repair_order (zone_id, order_status, create_time DESC)
    WHERE is_delete = FALSE;

COMMENT ON TABLE  repair_order IS '漏损抢修工单表（业务应用层）';
COMMENT ON COLUMN repair_order.order_status IS '0=待处理 1=处理中 2=已完成';
COMMENT ON COLUMN repair_order.zone_id IS 'DMA 分区 ID，工单按分区去重、GIS 按分区取层';
COMMENT ON COLUMN repair_order.event_type IS '算法事件类型：GRADUAL 渐进渗漏 / BURST 突发爆管';
COMMENT ON COLUMN repair_order.confidence IS 'AI 研判置信度 0~1';
COMMENT ON COLUMN repair_order.evidence_type IS '证据类型：LEVEL_SHIFT / TREND / PRESSURE / COMBINED 等';
COMMENT ON COLUMN repair_order.model_version IS '算法版本，用于演示与复盘时追溯';
COMMENT ON COLUMN repair_order.candidate_pipes IS 'AI 候选管段 Top-K JSON 数组，pipeNo 与 pipe_topology.pipe_no 对齐';

CREATE TABLE repair_order_photo (
    photo_id              UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id              UUID            NOT NULL,
    photo_stage           VARCHAR(16)     NOT NULL,
    file_key              VARCHAR(512)    NOT NULL,
    original_name         VARCHAR(160),
    content_type          VARCHAR(64)     NOT NULL DEFAULT 'image/jpeg',
    file_size             BIGINT          NOT NULL,
    width                 INTEGER         NOT NULL,
    height                INTEGER         NOT NULL,
    sha256                CHAR(64)        NOT NULL,
    perceptual_hash       VARCHAR(64),
    latitude              NUMERIC(10, 7),
    longitude             NUMERIC(10, 7),
    location_accuracy_m   NUMERIC(10, 2),
    captured_at           TIMESTAMP,
    uploaded_at           TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    uploaded_by           INTEGER         NOT NULL,
    quality_status        VARCHAR(16)     NOT NULL DEFAULT 'WARN',
    quality_score         NUMERIC(5, 4),
    blur_score            NUMERIC(14, 4),
    brightness_score      NUMERIC(8, 4),
    quality_reasons       TEXT,
    model_version         VARCHAR(64),
    review_status         VARCHAR(16)     NOT NULL DEFAULT 'PENDING',
    review_remark         VARCHAR(500),
    is_delete             BOOLEAN         NOT NULL DEFAULT FALSE,

    CONSTRAINT chk_repair_order_photo_stage CHECK (photo_stage IN ('BEFORE', 'AFTER')),
    CONSTRAINT chk_repair_order_photo_status CHECK (quality_status IN ('PASS', 'WARN', 'REJECT')),
    CONSTRAINT chk_repair_order_photo_review CHECK (review_status IN ('PENDING', 'PASS', 'REJECT')),
    CONSTRAINT chk_repair_order_photo_size CHECK (file_size > 0),
    CONSTRAINT chk_repair_order_photo_dimension CHECK (width > 0 AND height > 0),
    CONSTRAINT chk_repair_order_photo_coordinate CHECK (
        (latitude IS NULL OR latitude BETWEEN -90 AND 90)
        AND (longitude IS NULL OR longitude BETWEEN -180 AND 180)
    )
);

CREATE INDEX idx_repair_order_photo_order_stage
    ON repair_order_photo (order_id, photo_stage, uploaded_at DESC);
CREATE INDEX idx_repair_order_photo_sha256
    ON repair_order_photo (sha256);
CREATE INDEX idx_repair_order_photo_phash
    ON repair_order_photo (perceptual_hash);

COMMENT ON TABLE repair_order_photo IS '抢修工单现场影像证据元数据，图片本体存储在受保护目录';
COMMENT ON COLUMN repair_order_photo.photo_stage IS 'BEFORE=到场照，AFTER=完工照';
COMMENT ON COLUMN repair_order_photo.quality_status IS 'Python图像质检：PASS/WARN/REJECT';

-- ============================================================
-- 4. 鉴权扩展表（RBAC / 会话 / 审计）
-- ============================================================

CREATE TABLE sys_role (
    role_id         SMALLINT        PRIMARY KEY,
    role_code       VARCHAR(32)     NOT NULL,
    role_name       VARCHAR(48)     NOT NULL,
    parent_role_id  SMALLINT,
    role_remark     VARCHAR(128),
    is_delete       BOOLEAN         NOT NULL DEFAULT FALSE,

    CONSTRAINT uq_sys_role_code UNIQUE (role_code),
    CONSTRAINT fk_sys_role_parent FOREIGN KEY (parent_role_id) REFERENCES sys_role (role_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
);

COMMENT ON TABLE sys_role IS '系统角色表';
COMMENT ON COLUMN sys_role.parent_role_id IS '父角色ID，用于角色权限继承';

CREATE TABLE sys_permission (
    permission_id     SERIAL          PRIMARY KEY,
    permission_code   VARCHAR(64)     NOT NULL,
    permission_name   VARCHAR(64)     NOT NULL,
    permission_type   SMALLINT        NOT NULL,
    parent_id         INTEGER,
    route_path        VARCHAR(128),
    api_path          VARCHAR(128),
    sort_order        INTEGER         NOT NULL DEFAULT 0,
    is_delete         BOOLEAN         NOT NULL DEFAULT FALSE,

    CONSTRAINT uq_sys_permission_code UNIQUE (permission_code),
    CONSTRAINT chk_sys_permission_type CHECK (permission_type IN (1, 2, 3, 4))
);

COMMENT ON TABLE sys_permission IS '系统权限表';
COMMENT ON COLUMN sys_permission.permission_type IS '1=菜单 2=按钮 3=接口 4=数据';

CREATE TABLE sys_role_permission (
    role_id         SMALLINT        NOT NULL,
    permission_id   INTEGER         NOT NULL,

    PRIMARY KEY (role_id, permission_id),
    CONSTRAINT fk_role_perm_role FOREIGN KEY (role_id) REFERENCES sys_role (role_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_role_perm_perm FOREIGN KEY (permission_id) REFERENCES sys_permission (permission_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE sys_user_session (
    session_id          UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             INTEGER         NOT NULL,
    refresh_token_hash  VARCHAR(128)    NOT NULL,
    access_jti          VARCHAR(64)     NOT NULL,
    device_id           VARCHAR(64),
    login_ip            VARCHAR(45),
    login_time          TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    demo_last_seen_at   TIMESTAMP,
    expire_time         TIMESTAMP       NOT NULL,
    is_active           BOOLEAN         NOT NULL DEFAULT TRUE,

    CONSTRAINT fk_user_session_user FOREIGN KEY (user_id) REFERENCES sys_user (user_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE UNIQUE INDEX uq_sys_user_session_user ON sys_user_session (user_id) WHERE is_active = TRUE;

COMMENT ON TABLE sys_user_session IS '用户登录会话，单用户仅保留一条活跃会话实现单设备登录';

CREATE TABLE sys_token_blacklist (
    jti             VARCHAR(64)     PRIMARY KEY,
    user_id         INTEGER         NOT NULL,
    expire_time     TIMESTAMP       NOT NULL,
    create_time     TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_token_blacklist_expire ON sys_token_blacklist (expire_time);

CREATE TABLE sys_login_log (
    log_id          BIGSERIAL       PRIMARY KEY,
    user_id         INTEGER,
    user_name       VARCHAR(32)     NOT NULL,
    login_ip        VARCHAR(45),
    login_time      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    success         BOOLEAN         NOT NULL,
    fail_reason     VARCHAR(128)
);

CREATE INDEX idx_login_log_user_time ON sys_login_log (user_name, login_time);

CREATE TABLE sys_role_change_log (
    log_id          BIGSERIAL       PRIMARY KEY,
    user_id         INTEGER         NOT NULL,
    old_role        SMALLINT        NOT NULL,
    new_role        SMALLINT        NOT NULL,
    operator_id     INTEGER         NOT NULL,
    effect_mode     SMALLINT        NOT NULL,
    change_time     TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_role_change_effect CHECK (effect_mode IN (1, 2))
);

COMMENT ON COLUMN sys_role_change_log.effect_mode IS '1=即时生效 2=下次登录生效';

-- ============================================================
-- 5. 分析层（中间）
-- ============================================================

CREATE TABLE dma_zone (
    zone_id             SERIAL          PRIMARY KEY,
    zone_name           VARCHAR(48)     NOT NULL,
    zone_code           VARCHAR(20)     NOT NULL,
    admin_user_id       INTEGER,
    zone_remark         TEXT,
    is_delete           BOOLEAN         NOT NULL DEFAULT FALSE,

    CONSTRAINT uq_dma_zone_zone_code UNIQUE (zone_code)
);

COMMENT ON TABLE  dma_zone IS 'DMA分区表（计算分析层）';
COMMENT ON COLUMN dma_zone.zone_code IS '水务国标编码，全局唯一';

CREATE TABLE pipe_device (
    device_id           VARCHAR(36)     PRIMARY KEY,
    device_name         VARCHAR(48),
    device_type         SMALLINT        NOT NULL,
    zone_id             INTEGER         NOT NULL,
    install_time        TIMESTAMP,
    device_status       BOOLEAN         NOT NULL DEFAULT FALSE,
    mqtt_clientid       VARCHAR(64)     NOT NULL,
    device_use          SMALLINT        NOT NULL DEFAULT 0,
    is_delete           BOOLEAN         NOT NULL DEFAULT FALSE,

    CONSTRAINT uq_pipe_device_mqtt_clientid UNIQUE (mqtt_clientid),
    CONSTRAINT chk_pipe_device_type CHECK (device_type BETWEEN 1 AND 4),
    CONSTRAINT chk_pipe_device_use CHECK (device_use IN (0, 1, 2))
);

COMMENT ON TABLE  pipe_device IS '管网资产设备表（计算分析层）';
COMMENT ON COLUMN pipe_device.device_id IS 'UUID 格式主键';
COMMENT ON COLUMN pipe_device.device_name IS '设备友好名称，供台账与看板展示';
COMMENT ON COLUMN pipe_device.device_type IS '设备类型值域 1-4';
COMMENT ON COLUMN pipe_device.device_use IS '设备用途: 0=通用/未分类, 1=分区进水监测, 2=用水终端计量';

CREATE TABLE pipe_topology (
    pipe_id             SERIAL          PRIMARY KEY,
    pipe_no             VARCHAR(30)     NOT NULL,
    pipe_diameter       INTEGER,
    pipe_material       VARCHAR(20),
    zone_id             INTEGER         NOT NULL,
    pipe_geom           geometry(LineString, 4326),
    node_start          VARCHAR(36),
    node_end            VARCHAR(36)
);

CREATE INDEX idx_pipe_topology_geom ON pipe_topology USING GIST (pipe_geom);

COMMENT ON TABLE  pipe_topology IS '管网拓扑空间表（计算分析层）';
COMMENT ON COLUMN pipe_topology.pipe_geom IS 'WGS84 坐标系 LineString';

-- ============================================================
-- 6. DMA 统计分析表
-- ============================================================

CREATE TABLE dma_stat_config (
    config_id              SERIAL         PRIMARY KEY,
    stat_hour_start        SMALLINT       NOT NULL DEFAULT 2,
    stat_hour_end          SMALLINT       NOT NULL DEFAULT 4,
    flow_risk_threshold    NUMERIC(8, 2)  NOT NULL DEFAULT 50.00,
    balance_rate_threshold NUMERIC(5, 2)  NOT NULL DEFAULT 10.00,
    update_time            TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_dma_stat_config_hour
        CHECK (stat_hour_start >= 0
               AND stat_hour_end <= 23
               AND stat_hour_start < stat_hour_end),
    CONSTRAINT chk_dma_stat_config_flow_risk
        CHECK (flow_risk_threshold > 0),
    CONSTRAINT chk_dma_stat_config_balance_rate
        CHECK (balance_rate_threshold > 0 AND balance_rate_threshold <= 100)
);

COMMENT ON TABLE  dma_stat_config IS 'DMA统计参数配置表（全局单行配置）';
COMMENT ON COLUMN dma_stat_config.stat_hour_start IS '夜间统计起始小时，默认 2（02:00）';
COMMENT ON COLUMN dma_stat_config.stat_hour_end IS '夜间统计结束小时，默认 4（04:00）';
COMMENT ON COLUMN dma_stat_config.flow_risk_threshold IS '夜间最小流量风险阈值（m³/h）';
COMMENT ON COLUMN dma_stat_config.balance_rate_threshold IS '产销差率超标阈值（%），默认 10.00';

CREATE TABLE dma_night_flow_stat (
    stat_id            BIGSERIAL      PRIMARY KEY,
    zone_id            INTEGER        NOT NULL,
    stat_date          DATE           NOT NULL,
    min_night_flow     NUMERIC(8, 2),
    avg_night_flow     NUMERIC(8, 2),
    sample_count       INTEGER        NOT NULL DEFAULT 0,
    valid_count        INTEGER        NOT NULL DEFAULT 0,
    data_validity_rate NUMERIC(5, 2),
    is_valid           BOOLEAN        NOT NULL DEFAULT TRUE,
    is_risk            BOOLEAN        NOT NULL DEFAULT FALSE,
    create_time        TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT uq_dma_night_flow_stat UNIQUE (zone_id, stat_date)
);

CREATE INDEX idx_dma_night_flow_stat_zone_date
    ON dma_night_flow_stat (zone_id, stat_date DESC);

COMMENT ON TABLE  dma_night_flow_stat IS 'DMA分区夜间最小流量统计结果表';
COMMENT ON COLUMN dma_night_flow_stat.is_valid IS '统计结果是否有效（有效率 ≥ 30%）';
COMMENT ON COLUMN dma_night_flow_stat.is_risk IS '是否疑似漏损（最小流量超过风险阈值且数据有效）';

CREATE TABLE dma_balance_stat (
    stat_id        BIGSERIAL       PRIMARY KEY,
    zone_id        INTEGER         NOT NULL,
    period_type    SMALLINT        NOT NULL,
    start_time     TIMESTAMP       NOT NULL,
    end_time       TIMESTAMP       NOT NULL,
    total_inflow   NUMERIC(14, 2)  NOT NULL DEFAULT 0.00,
    total_terminal NUMERIC(14, 2)  NOT NULL DEFAULT 0.00,
    balance_amount NUMERIC(14, 2),
    balance_rate   NUMERIC(7, 4),
    is_over_limit  BOOLEAN         NOT NULL DEFAULT FALSE,
    create_time    TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_dma_balance_stat_period CHECK (period_type IN (1, 2, 3)),
    CONSTRAINT chk_dma_balance_stat_time CHECK (end_time > start_time)
);

CREATE INDEX idx_dma_balance_stat_zone_period_time
    ON dma_balance_stat (zone_id, period_type, start_time DESC);

COMMENT ON TABLE  dma_balance_stat IS 'DMA分区产销差统计结果表';
COMMENT ON COLUMN dma_balance_stat.period_type IS '统计周期类型: 1=日, 2=周, 3=月';
COMMENT ON COLUMN dma_balance_stat.total_inflow IS '统计周期内总进水量（m³）';
COMMENT ON COLUMN dma_balance_stat.total_terminal IS '统计周期内总售水量（m³）';
COMMENT ON COLUMN dma_balance_stat.balance_rate IS '产销差率（%）';

-- ============================================================
-- 7. 采集层（底层时序）
-- ============================================================

CREATE TABLE device_flow_press (
    device_id           VARCHAR(36)     NOT NULL,
    collect_time        TIMESTAMP       NOT NULL,
    flow_value          NUMERIC(8, 2),
    press_value         NUMERIC(6, 2),
    data_source         SMALLINT,

    CONSTRAINT pk_device_flow_press PRIMARY KEY (device_id, collect_time),
    CONSTRAINT chk_device_flow_press_flow CHECK (
        flow_value IS NULL OR (flow_value >= 0 AND flow_value <= 500)
    ),
    CONSTRAINT chk_device_flow_press_press CHECK (
        press_value IS NULL OR (press_value >= 0 AND press_value <= 1.6)
    )
);

CREATE INDEX idx_device_flow_press_time ON device_flow_press (collect_time);

COMMENT ON TABLE  device_flow_press IS '压力流量时序表（原始采集层）';
COMMENT ON COLUMN device_flow_press.flow_value IS '流量值域 0-500 m3/h';
COMMENT ON COLUMN device_flow_press.press_value IS '压力值域 0-1.6 MPa';

CREATE TABLE device_noise_data (
    device_id           VARCHAR(36)     NOT NULL,
    collect_time        TIMESTAMP       NOT NULL,
    noise_freq          NUMERIC(5, 1),
    noise_db            NUMERIC(4, 1),
    raw_binary          BYTEA,

    CONSTRAINT pk_device_noise_data PRIMARY KEY (device_id, collect_time),
    CONSTRAINT chk_device_noise_freq CHECK (
        noise_freq IS NULL OR (noise_freq >= 20 AND noise_freq <= 2000)
    )
);

CREATE INDEX idx_device_noise_data_time ON device_noise_data (collect_time);

COMMENT ON TABLE  device_noise_data IS '声波噪声时序表（原始采集层）';
COMMENT ON COLUMN device_noise_data.noise_freq IS '声波频率值域 20-2000 Hz';
COMMENT ON COLUMN device_noise_data.raw_binary IS '原始二进制裸数据，不建索引';

-- ============================================================
-- 8. 外键（无级联删除）
-- ============================================================

ALTER TABLE dma_zone
    ADD CONSTRAINT fk_dma_zone_admin_user
        FOREIGN KEY (admin_user_id) REFERENCES sys_user (user_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE pipe_device
    ADD CONSTRAINT fk_pipe_device_zone
        FOREIGN KEY (zone_id) REFERENCES dma_zone (zone_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE pipe_topology
    ADD CONSTRAINT fk_pipe_topology_zone
        FOREIGN KEY (zone_id) REFERENCES dma_zone (zone_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE pipe_topology
    ADD CONSTRAINT fk_pipe_topology_node_start
        FOREIGN KEY (node_start) REFERENCES pipe_device (device_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE pipe_topology
    ADD CONSTRAINT fk_pipe_topology_node_end
        FOREIGN KEY (node_end) REFERENCES pipe_device (device_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE repair_order
    ADD CONSTRAINT fk_repair_order_assign_user
        FOREIGN KEY (assign_user_id) REFERENCES sys_user (user_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE repair_order
    ADD CONSTRAINT fk_repair_order_device
        FOREIGN KEY (device_id) REFERENCES pipe_device (device_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE repair_order_photo
    ADD CONSTRAINT fk_repair_order_photo_order
        FOREIGN KEY (order_id) REFERENCES repair_order (order_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE repair_order_photo
    ADD CONSTRAINT fk_repair_order_photo_user
        FOREIGN KEY (uploaded_by) REFERENCES sys_user (user_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE device_flow_press
    ADD CONSTRAINT fk_device_flow_press_device
        FOREIGN KEY (device_id) REFERENCES pipe_device (device_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE device_noise_data
    ADD CONSTRAINT fk_device_noise_data_device
        FOREIGN KEY (device_id) REFERENCES pipe_device (device_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE dma_night_flow_stat
    ADD CONSTRAINT fk_dma_night_flow_stat_zone
        FOREIGN KEY (zone_id) REFERENCES dma_zone (zone_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

ALTER TABLE dma_balance_stat
    ADD CONSTRAINT fk_dma_balance_stat_zone
        FOREIGN KEY (zone_id) REFERENCES dma_zone (zone_id)
        ON UPDATE CASCADE ON DELETE RESTRICT;

-- ============================================================
-- 9. TimescaleDB 超表与保留策略
-- ============================================================

SELECT create_hypertable(
    'device_flow_press',
    'collect_time',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

SELECT create_hypertable(
    'device_noise_data',
    'collect_time',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

SELECT add_retention_policy(
    'device_flow_press',
    INTERVAL '90 days',
    if_not_exists => TRUE
);

SELECT add_retention_policy(
    'device_noise_data',
    INTERVAL '30 days',
    if_not_exists => TRUE
);

-- ============================================================
-- 完成
-- ============================================================
DO $$
BEGIN
    RAISE NOTICE '========================================';
    RAISE NOTICE '数据库重建完成（18 张业务表）';
    RAISE NOTICE '下一步：启动 java-backend，AuthDataInitializer 与 IotDemoDataInitializer 将自动写入种子数据';
    RAISE NOTICE '默认管理员：admin / Admin@12345';
    RAISE NOTICE '========================================';
END $$;
