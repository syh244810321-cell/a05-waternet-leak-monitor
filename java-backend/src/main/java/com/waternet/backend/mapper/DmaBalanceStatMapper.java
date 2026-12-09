package com.waternet.backend.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.waternet.backend.entity.DmaBalanceStat;

/**
 * DMA 产销差统计结果 Mapper。
 * <p>产销差支持同一分区多条历史记录，无需 UPSERT，
 * 全部读写操作均可通过 BaseMapper + LambdaQueryWrapper 完成。</p>
 */
public interface DmaBalanceStatMapper extends BaseMapper<DmaBalanceStat> {
}
