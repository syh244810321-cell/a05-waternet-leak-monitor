package com.waternet.backend.pressure.util;

/**
 * 压力调度 YAML 文件中的根节点与字段键名常量。
 *
 * <p>配置文件采用 kebab-case，与 Spring {@code application.yml} 风格保持一致。</p>
 */
public final class PressureYamlKeys {

    public static final String ROOT_DEFAULT = "pressure-default";
    public static final String ROOT_USER = "pressure-config";

    public static final String GLOBAL_UPPER = "global-upper";
    public static final String GLOBAL_LOWER = "global-lower";
    public static final String FLUCTUATE_TOL = "fluctuate-tol";
    public static final String ZONE_UPPER = "zone-upper";
    public static final String ZONE_LOWER = "zone-lower";
    public static final String ZONE_STATUS = "zone-status";
    public static final String ZONE_LIST = "zone-list";

    private PressureYamlKeys() {
    }
}
