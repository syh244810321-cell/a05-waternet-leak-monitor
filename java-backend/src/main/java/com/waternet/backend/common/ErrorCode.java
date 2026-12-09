package com.waternet.backend.common;

/**
 * 业务错误码枚举，统一前后端异常识别。
 */
public enum ErrorCode {

    SUCCESS(0, "操作成功"),
    BAD_REQUEST(400, "请求参数错误"),
    UNAUTHORIZED(401, "未登录或令牌无效"),
    FORBIDDEN(403, "无访问权限"),
    NOT_FOUND(404, "资源不存在"),
    ACCOUNT_LOCKED(1001, "账号已锁定，请稍后再试"),
    MUST_CHANGE_PASSWORD(1002, "请先修改密码"),
    LOGIN_FAILED(1003, "用户名或密码错误"),
    TOKEN_EXPIRED(1004, "令牌已过期"),
    TOKEN_INVALID(1005, "令牌无效"),
    PASSWORD_FORMAT_INVALID(1006, "密码格式不符合要求"),
    USER_EXISTS(1007, "用户名已存在"),
    USER_DISABLED(1008, "账号已禁用"),
    DEVICE_NOT_FOUND(2001, "设备不存在"),
    MQTT_CLIENT_ID_EXISTS(2002, "设备接入标识已存在"),
    DEVICE_TYPE_INVALID(2003, "设备类型不合法"),
    ZONE_NOT_FOUND(2004, "DMA分区不存在"),
    DEVICE_HAS_RELATIONS(2005, "该设备存在关联数据，禁止删除"),

    // DMA 统计分析模块（3001~3099）
    STAT_DATE_INVALID(3001, "统计日期不合法"),
    STAT_NO_INFLOW_DATA(3002, "该分区无进水监测数据，无法计算产销差"),
    STAT_CONFIG_HOUR_INVALID(3003, "统计时段配置不合法，起始小时须小于结束小时"),
    STAT_PERIOD_INVALID(3004, "统计周期类型不合法"),
    STAT_TREND_DAYS_INVALID(3005, "趋势查询天数须在 1~365 范围内"),

    // 压力调度参数配置模块（3101~3199）
    PRESSURE_VALUE_OUT_OF_RANGE(3101, "压力数值超出合法范围（0~1.6MPa）"),
    PRESSURE_UPPER_LESS_THAN_LOWER(3102, "压力上限不能小于压力下限，请重新填写"),
    PRESSURE_CONFIG_IO_ERROR(3103, "配置文件操作异常，请检查文件权限"),

    // 抢修工单模块（3201~3299）
    ORDER_NOT_FOUND(3201, "抢修工单不存在"),
    ORDER_STATUS_INVALID(3202, "工单状态不合法"),
    ORDER_LEAK_LEVEL_INVALID(3203, "漏损等级不合法"),
    ORDER_STATUS_TRANSITION_INVALID(3204, "工单状态不允许此变更"),
    ORDER_NOT_ASSIGNED(3205, "请先指派处理人再开始处理"),
    PHOTO_REQUIRED(3206, "完成工单前需上传有效的到场照和完工照"),
    PHOTO_STAGE_INVALID(3207, "照片阶段只能是 BEFORE 或 AFTER"),
    PHOTO_INVALID(3208, "照片无效，请重新选择"),
    PHOTO_TYPE_NOT_ALLOWED(3209, "仅支持有效的 JPEG 或 PNG 图片"),
    PHOTO_TOO_LARGE(3210, "照片不能超过 8MB"),
    PHOTO_STORE_FAILED(3211, "照片保存失败，请重试"),
    PHOTO_DELETE_FORBIDDEN(3212, "工单完成后不能删除现场照片"),

    // 应急调度模块（3301~3399）
    EMERGENCY_BURST_LIMIT_EXCEEDED(3301, "爆管条数超过上限"),
    EMERGENCY_NODE_NOT_FOUND(3302, "管网节点不存在"),
    EMERGENCY_PIPE_NOT_FOUND(3303, "爆管管段在拓扑中不存在"),
    EMERGENCY_ZONE_NOT_FOUND(3304, "DMA分区不存在"),

    // 报表模块（3401~3499）
    REPORT_NOT_FOUND(3401, "报表不存在"),
    REPORT_EXPORT_FORMAT_INVALID(3402, "不支持的导出格式，仅支持 xlsx 与 pdf"),
    REPORT_PDF_FONT_MISSING(3403, "找不到可用的中文字体，无法导出 PDF"),

    INTERNAL_ERROR(500, "服务器内部错误");

    private final int code;
    private final String message;

    ErrorCode(int code, String message) {
        this.code = code;
        this.message = message;
    }

    public int getCode() {
        return code;
    }

    public String getMessage() {
        return message;
    }
}
