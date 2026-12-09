package com.waternet.backend.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableAsync;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

import java.util.concurrent.Executor;
import java.util.concurrent.ThreadPoolExecutor;

/**
 * DMA 统计异步线程池配置。
 *
 * <p>为 {@link com.waternet.backend.dma.task.DmaStatScheduleTask} 中标注
 * {@code @Async("dmaStatExecutor")} 的定时批量任务提供独立线程池，
 * 与 Spring 调度线程池隔离，避免批量统计占用调度核心线程。</p>
 *
 * <h2>参数说明</h2>
 * <ul>
 *   <li>核心线程数 2：正常情况下夜间流量统计 + 日产销差统计并发不超过 2 个任务</li>
 *   <li>最大线程数 4：突发补跑场景（手动触发 + 定时同时执行）可弹性扩容</li>
 *   <li>队列容量 8：防止任务堆积撑爆内存；超出后触发 CallerRunsPolicy 由调用线程兜底执行</li>
 *   <li>线程名前缀 "dma-stat-"：便于日志定位和 JVM Thread Dump 分析</li>
 * </ul>
 */
@Configuration
@EnableAsync
public class DmaAsyncConfig {

    /**
     * DMA 批量统计任务专用线程池。
     *
     * @return 配置好的任务执行器
     */
    @Bean("dmaStatExecutor")
    public Executor dmaStatExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(2);
        executor.setMaxPoolSize(4);
        executor.setQueueCapacity(8);
        executor.setThreadNamePrefix("dma-stat-");
        // 队列满时由调用者线程执行，保证任务不丢失
        executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
        executor.setWaitForTasksToCompleteOnShutdown(true);
        executor.setAwaitTerminationSeconds(30);
        executor.initialize();
        return executor;
    }
}
