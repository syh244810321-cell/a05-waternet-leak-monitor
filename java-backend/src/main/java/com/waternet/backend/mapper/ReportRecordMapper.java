package com.waternet.backend.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.waternet.backend.entity.ReportRecord;

/**
 * 报表快照 Mapper。
 *
 * <p>读写均可通过 BaseMapper + LambdaQueryWrapper 完成；
 * 报表按 (period_type, period_start, period_end) 唯一，重跑时先删后插实现覆盖。</p>
 */
public interface ReportRecordMapper extends BaseMapper<ReportRecord> {
}
