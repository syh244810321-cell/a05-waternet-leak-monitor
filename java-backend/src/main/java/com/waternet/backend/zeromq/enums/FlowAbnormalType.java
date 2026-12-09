package com.waternet.backend.zeromq.enums;

/**
 * C++ 聚合消息中的异常类型，对应 JSON 字段 {@code abnormalType}。
 *
 * <p>与压力调度模块阈值（0~1.6 MPa）及流量值域（0~500 m³/h）对齐。</p>
 */
public enum FlowAbnormalType {

    NONE("NONE", "正常"),
    PRESS_LOW("PRESS_LOW", "压力低于下限"),
    PRESS_HIGH("PRESS_HIGH", "压力高于上限"),
    FLOW_SPIKE("FLOW_SPIKE", "流量异常波动"),
    FLOW_PRESS("FLOW_PRESS", "流量与压力联合异常");

    private final String code;
    private final String label;

    FlowAbnormalType(String code, String label) {
        this.code = code;
        this.label = label;
    }

    public String getCode() {
        return code;
    }

    public String getLabel() {
        return label;
    }

    public static boolean isValid(String code) {
        if (code == null || code.isBlank()) {
            return false;
        }
        for (FlowAbnormalType type : values()) {
            if (type.code.equalsIgnoreCase(code)) {
                return true;
            }
        }
        return false;
    }
}
