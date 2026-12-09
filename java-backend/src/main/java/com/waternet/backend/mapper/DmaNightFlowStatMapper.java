package com.waternet.backend.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.waternet.backend.entity.DmaNightFlowStat;
import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Param;

/**
 * DMA 夜间最小流量统计结果 Mapper。
 * <p>除继承 BaseMapper 的标准 CRUD 外，额外提供 UPSERT 方法，
 * 利用 PostgreSQL {@code ON CONFLICT} 语义保证同一分区同一日期至多一条记录。</p>
 */
public interface DmaNightFlowStatMapper extends BaseMapper<DmaNightFlowStat> {

    /**
     * 插入或更新夜间最小流量统计结果。
     * <p>当 (zone_id, stat_date) 已存在时，覆盖除主键和分区/日期外的所有统计字段；
     * 不存在时插入新行。</p>
     *
     * @param stat 完整填充的统计结果实体
     * @return 受影响行数
     */
    @Insert("""
            INSERT INTO dma_night_flow_stat
                (zone_id, stat_date, min_night_flow, avg_night_flow, sample_count, valid_count,
                 data_validity_rate, is_valid, is_risk, create_time)
            VALUES
                (#{zoneId}, #{statDate}, #{minNightFlow}, #{avgNightFlow}, #{sampleCount}, #{validCount},
                 #{dataValidityRate}, #{isValid}, #{isRisk}, NOW())
            ON CONFLICT (zone_id, stat_date) DO UPDATE SET
                min_night_flow     = EXCLUDED.min_night_flow,
                avg_night_flow     = EXCLUDED.avg_night_flow,
                sample_count       = EXCLUDED.sample_count,
                valid_count        = EXCLUDED.valid_count,
                data_validity_rate = EXCLUDED.data_validity_rate,
                is_valid           = EXCLUDED.is_valid,
                is_risk            = EXCLUDED.is_risk,
                create_time        = NOW()
            """)
    int upsert(@Param("zoneId") Integer zoneId,
               @Param("statDate") java.time.LocalDate statDate,
               @Param("minNightFlow") java.math.BigDecimal minNightFlow,
               @Param("avgNightFlow") java.math.BigDecimal avgNightFlow,
               @Param("sampleCount") int sampleCount,
               @Param("validCount") int validCount,
               @Param("dataValidityRate") java.math.BigDecimal dataValidityRate,
               @Param("isValid") boolean isValid,
               @Param("isRisk") boolean isRisk);
}
