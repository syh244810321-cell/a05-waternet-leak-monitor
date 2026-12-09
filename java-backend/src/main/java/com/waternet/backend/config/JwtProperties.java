package com.waternet.backend.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

/**
 * JWT 配置项，对应 application-dev.yml 中 waternet.jwt 节点。
 */
@Data
@Component
@ConfigurationProperties(prefix = "waternet.jwt")
public class JwtProperties {

    /** HS256 签名密钥，生产环境请替换为足够长度的随机字符串 */
    private String secret = "waternet-jwt-secret-change-in-production-2026";

    private int accessTokenExpireHours = 2;

    private int refreshTokenExpireDays = 7;

    /** 连续登录失败锁定阈值 */
    private int maxLoginAttempts = 5;

    /** 账号锁定时长（分钟） */
    private int lockDurationMinutes = 15;

    /** Access Token 剩余不足该分钟数时，活跃请求自动续期 */
    private int renewThresholdMinutes = 30;
}
