package com.waternet.backend.auth.config;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.waternet.backend.auth.entity.SysPermission;
import com.waternet.backend.auth.entity.SysRole;
import com.waternet.backend.auth.entity.SysRolePermission;
import com.waternet.backend.auth.enums.PermissionType;
import com.waternet.backend.auth.enums.UserRole;
import com.waternet.backend.auth.mapper.SysPermissionMapper;
import com.waternet.backend.auth.mapper.SysRoleMapper;
import com.waternet.backend.auth.mapper.SysRolePermissionMapper;
import com.waternet.backend.entity.SysUser;
import com.waternet.backend.mapper.SysUserMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.annotation.Order;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 首次启动时初始化角色、权限及默认管理员账号。
 */
@Slf4j
@Component
@Order(10)
@RequiredArgsConstructor
public class AuthDataInitializer implements CommandLineRunner {

    private final SysRoleMapper roleMapper;
    private final SysPermissionMapper permissionMapper;
    private final SysRolePermissionMapper rolePermissionMapper;
    private final SysUserMapper userMapper;
    private final PasswordEncoder passwordEncoder;

    @Override
    public void run(String... args) {
        if (roleMapper.selectCount(null) > 0) {
            return;
        }
        log.info("初始化 RBAC 角色与权限数据...");
        seedRoles();
        Map<String, Integer> permIds = seedPermissions();
        seedRolePermissions(permIds);
        seedAdminUser();
        log.info("RBAC 初始化完成。默认管理员: admin / Admin@12345");
    }

    private void seedRoles() {
        insertRole(UserRole.NORMAL_USER.getId(), UserRole.NORMAL_USER.getCode(),
                UserRole.NORMAL_USER.getName(), null, "普通业务用户");
        insertRole(UserRole.SUPER_ADMIN.getId(), UserRole.SUPER_ADMIN.getCode(),
                UserRole.SUPER_ADMIN.getName(), UserRole.NORMAL_USER.getId(), "继承普通用户权限并拥有管理权限");
    }

    private void insertRole(short id, String code, String name, Short parentId, String remark) {
        SysRole role = new SysRole();
        role.setRoleId(id);
        role.setRoleCode(code);
        role.setRoleName(name);
        role.setParentRoleId(parentId);
        role.setRoleRemark(remark);
        role.setIsDelete(false);
        roleMapper.insert(role);
    }

    private Map<String, Integer> seedPermissions() {
        Map<String, Integer> ids = new HashMap<>();

        // 菜单权限
        ids.put("menu:dashboard", insertPerm("menu:dashboard", "系统首页", PermissionType.MENU, null, "/dashboard", null, 1));
        ids.put("menu:user", insertPerm("menu:user", "用户管理", PermissionType.MENU, null, "/system/user", null, 2));
        ids.put("menu:role", insertPerm("menu:role", "角色权限", PermissionType.MENU, null, "/system/role", null, 3));
        ids.put("menu:gis", insertPerm("menu:gis", "管网GIS", PermissionType.MENU, null, "/gis/map", null, 4));
        ids.put("menu:login-log", insertPerm("menu:login-log", "登录日志", PermissionType.MENU, null, "/system/login-log", null, 5));
        ids.put("menu:device", insertPerm("menu:device", "设备台账", PermissionType.MENU, null, "/asset/device", null, 6));

        // 按钮权限（挂在用户管理菜单下）
        Integer menuUserId = ids.get("menu:user");
        ids.put("btn:user:create", insertPerm("btn:user:create", "新增用户", PermissionType.BUTTON, menuUserId, null, null, 10));
        ids.put("btn:user:edit", insertPerm("btn:user:edit", "编辑用户", PermissionType.BUTTON, menuUserId, null, null, 11));
        ids.put("btn:user:delete", insertPerm("btn:user:delete", "删除用户", PermissionType.BUTTON, menuUserId, null, null, 12));
        ids.put("btn:user:reset-pwd", insertPerm("btn:user:reset-pwd", "重置密码", PermissionType.BUTTON, menuUserId, null, null, 13));

        // 接口权限
        ids.put("api:user:list", insertPerm("api:user:list", "用户列表", PermissionType.API, null, null, "/api/users", 20));
        ids.put("api:user:view", insertPerm("api:user:view", "用户详情", PermissionType.API, null, null, "/api/users/*", 21));
        ids.put("api:user:create", insertPerm("api:user:create", "创建用户", PermissionType.API, null, null, "/api/users", 22));
        ids.put("api:user:update", insertPerm("api:user:update", "更新用户", PermissionType.API, null, null, "/api/users/*", 23));
        ids.put("api:user:delete", insertPerm("api:user:delete", "删除用户", PermissionType.API, null, null, "/api/users/*", 24));
        ids.put("api:user:reset-pwd", insertPerm("api:user:reset-pwd", "重置密码", PermissionType.API, null, null, "/api/users/*/reset-password", 25));
        ids.put("api:user:assign-role", insertPerm("api:user:assign-role", "分配角色", PermissionType.API, null, null, "/api/users/*/role", 26));
        ids.put("api:role:list", insertPerm("api:role:list", "角色列表", PermissionType.API, null, null, "/api/roles", 30));
        ids.put("api:role:assign-perm", insertPerm("api:role:assign-perm", "分配权限", PermissionType.API, null, null, "/api/roles/*/permissions", 31));
        ids.put("api:perm:list", insertPerm("api:perm:list", "权限列表", PermissionType.API, null, null, "/api/permissions", 32));
        ids.put("api:login-log:list", insertPerm("api:login-log:list", "登录日志", PermissionType.API, null, null, "/api/login-logs", 33));
        ids.put("api:user:batch-assign-role", insertPerm("api:user:batch-assign-role", "批量分配角色", PermissionType.API, null, null, "/api/users/batch-role", 34));
        ids.put("api:role-change-log:list", insertPerm("api:role-change-log:list", "角色变更日志", PermissionType.API, null, null, "/api/role-change-logs", 35));

        // 管网设备接口权限
        ids.put("api:device:create", insertPerm("api:device:create", "新增设备", PermissionType.API, null, null, "/api/device", 50));
        ids.put("api:device:view", insertPerm("api:device:view", "设备详情", PermissionType.API, null, null, "/api/device/*", 51));
        ids.put("api:device:list", insertPerm("api:device:list", "设备列表", PermissionType.API, null, null, "/api/device/list", 52));
        ids.put("api:device:page", insertPerm("api:device:page", "设备分页", PermissionType.API, null, null, "/api/device/page", 53));
        ids.put("api:device:update", insertPerm("api:device:update", "修改设备", PermissionType.API, null, null, "/api/device/*", 54));
        ids.put("api:device:update-status", insertPerm("api:device:update-status", "修改设备状态", PermissionType.API, null, null, "/api/device/status/*", 55));
        ids.put("api:device:delete", insertPerm("api:device:delete", "删除设备", PermissionType.API, null, null, "/api/device/*", 56));
        ids.put("api:device:batch-delete", insertPerm("api:device:batch-delete", "批量删除设备", PermissionType.API, null, null, "/api/device/batch", 57));
        ids.put("api:device:zone-list", insertPerm("api:device:zone-list", "分区设备查询", PermissionType.API, null, null, "/api/device/zone/*", 58));
        ids.put("api:device:check-mqtt", insertPerm("api:device:check-mqtt", "MQTT标识校验", PermissionType.API, null, null, "/api/device/check-mqtt", 59));
        ids.put("api:device:statistics", insertPerm("api:device:statistics", "设备数量统计", PermissionType.API, null, null, "/api/device/statistics", 60));

        // 按钮权限（挂在设备台账菜单下）
        Integer menuDeviceId = ids.get("menu:device");
        ids.put("btn:device:create", insertPerm("btn:device:create", "新增设备", PermissionType.BUTTON, menuDeviceId, null, null, 61));
        ids.put("btn:device:edit", insertPerm("btn:device:edit", "编辑设备", PermissionType.BUTTON, menuDeviceId, null, null, 62));
        ids.put("btn:device:delete", insertPerm("btn:device:delete", "删除设备", PermissionType.BUTTON, menuDeviceId, null, null, 63));

        // 数据权限示例
        ids.put("data:order:own", insertPerm("data:order:own", "仅查看本人工单", PermissionType.DATA, null, null, null, 40));

        // ── DMA 分区漏损统计模块菜单 ─────────────────────────────
        ids.put("menu:dma-stat", insertPerm("menu:dma-stat", "漏损统计分析", PermissionType.MENU, null, "/dma/stat", null, 7));

        // DMA 接口权限
        Integer menuDmaId = ids.get("menu:dma-stat");
        ids.put("api:dma:zone-list",        insertPerm("api:dma:zone-list",        "DMA分区列表",       PermissionType.API, null, null, "/api/dma/list",              70));
        ids.put("api:dma:flow-single-day",  insertPerm("api:dma:flow-single-day",  "单日夜间流量统计",   PermissionType.API, null, null, "/api/dma/flow/single/day",   71));
        ids.put("api:dma:flow-single-trend",insertPerm("api:dma:flow-single-trend","夜间流量趋势查询",   PermissionType.API, null, null, "/api/dma/flow/single/trend", 72));
        ids.put("api:dma:flow-all-day",     insertPerm("api:dma:flow-all-day",     "全分区夜间流量统计", PermissionType.API, null, null, "/api/dma/flow/all/day",      73));
        ids.put("api:dma:balance-single",   insertPerm("api:dma:balance-single",   "单分区产销差计算",   PermissionType.API, null, null, "/api/dma/balance/single",    74));
        ids.put("api:dma:balance-all",      insertPerm("api:dma:balance-all",      "全分区产销差统计",   PermissionType.API, null, null, "/api/dma/balance/all",       75));
        ids.put("api:dma:balance-trend",    insertPerm("api:dma:balance-trend",    "产销差趋势查询",     PermissionType.API, null, null, "/api/dma/balance/trend",     76));
        ids.put("api:dma:config-view",      insertPerm("api:dma:config-view",      "查看统计配置",       PermissionType.API, null, null, "/api/dma/config",            77));
        ids.put("api:dma:config-update",    insertPerm("api:dma:config-update",    "修改统计配置",       PermissionType.API, null, null, "/api/dma/config",            78));

        // DMA 按钮权限
        ids.put("btn:dma:flow-stat",    insertPerm("btn:dma:flow-stat",    "触发流量统计",   PermissionType.BUTTON, menuDmaId, null, null, 79));
        ids.put("btn:dma:balance-stat", insertPerm("btn:dma:balance-stat", "触发产销差计算", PermissionType.BUTTON, menuDmaId, null, null, 80));
        ids.put("btn:dma:config-edit",  insertPerm("btn:dma:config-edit",  "修改统计配置",   PermissionType.BUTTON, menuDmaId, null, null, 81));

        // ── 管网压力调度参数配置模块菜单 ─────────────────────────
        ids.put("menu:pressure-config", insertPerm("menu:pressure-config", "压力调度配置", PermissionType.MENU, null, "/pressure/config", null, 8));

        Integer menuPressureId = ids.get("menu:pressure-config");
        ids.put("api:pressure:global-view",   insertPerm("api:pressure:global-view",   "查看全局压力参数",   PermissionType.API, null, null, "/api/pressure/global",        90));
        ids.put("api:pressure:zone-view",     insertPerm("api:pressure:zone-view",     "查看分区压力参数",   PermissionType.API, null, null, "/api/pressure/zone/*",        91));
        ids.put("api:pressure:zone-list",     insertPerm("api:pressure:zone-list",     "分页查询分区参数",   PermissionType.API, null, null, "/api/pressure/zone/list",   92));
        ids.put("api:pressure:global-update", insertPerm("api:pressure:global-update", "修改全局压力参数",   PermissionType.API, null, null, "/api/pressure/global",        93));
        ids.put("api:pressure:zone-update",   insertPerm("api:pressure:zone-update",   "修改分区压力参数",   PermissionType.API, null, null, "/api/pressure/zone/*",        94));
        ids.put("api:pressure:status-update", insertPerm("api:pressure:status-update", "切换分区参数状态",   PermissionType.API, null, null, "/api/pressure/status/*",    95));
        ids.put("api:pressure:reset-global",  insertPerm("api:pressure:reset-global",  "重置全局压力参数",   PermissionType.API, null, null, "/api/pressure/reset/global",  96));
        ids.put("api:pressure:reset-zone",    insertPerm("api:pressure:reset-zone",    "重置分区压力参数",   PermissionType.API, null, null, "/api/pressure/reset/*",       97));

        ids.put("btn:pressure:config-edit", insertPerm("btn:pressure:config-edit", "编辑压力参数", PermissionType.BUTTON, menuPressureId, null, null, 98));
        ids.put("btn:pressure:reset",       insertPerm("btn:pressure:reset",       "重置压力参数", PermissionType.BUTTON, menuPressureId, null, null, 99));

        // ── ZeroMQ 跨语言消息订阅模块 ────────────────────────────
        ids.put("api:zmq:status",    insertPerm("api:zmq:status",    "ZeroMQ连接状态", PermissionType.API, null, null, "/api/zmq/status",    100));
        ids.put("api:zmq:dashboard", insertPerm("api:zmq:dashboard", "实时看板快照",   PermissionType.API, null, null, "/api/zmq/dashboard", 101));

        // ── 抢修工单查询模块（联调 / 前端只读） ───────────────────
        ids.put("menu:repair-order", insertPerm("menu:repair-order", "抢修工单", PermissionType.MENU, null, "/order/list", null, 9));

        ids.put("api:order:page",       insertPerm("api:order:page",       "工单分页查询", PermissionType.API, null, null, "/api/order/page",       110));
        ids.put("api:order:view",       insertPerm("api:order:view",       "工单详情",     PermissionType.API, null, null, "/api/order/*",          111));
        ids.put("api:order:device-list",insertPerm("api:order:device-list","设备工单查询", PermissionType.API, null, null, "/api/order/device/*",   112));
        ids.put("api:order:statistics", insertPerm("api:order:statistics", "工单数量统计", PermissionType.API, null, null, "/api/order/statistics", 113));
        ids.put("api:order:assign",     insertPerm("api:order:assign",     "工单指派",     PermissionType.API, null, null, "/api/order/*/assign",   114));
        ids.put("api:order:update-status", insertPerm("api:order:update-status", "工单状态更新", PermissionType.API, null, null, "/api/order/*/status", 115));
        ids.put("api:order:photo-view", insertPerm("api:order:photo-view", "查看现场照片", PermissionType.API, null, null, "/api/order/*/photos", 116));
        ids.put("api:order:photo-upload", insertPerm("api:order:photo-upload", "上传现场照片", PermissionType.API, null, null, "/api/order/*/photos", 117));
        ids.put("api:order:photo-delete", insertPerm("api:order:photo-delete", "删除现场照片", PermissionType.API, null, null, "/api/order/*/photos/*", 118));

        // ── IoT 数据接入模块 ─────────────────────────────────────
        ids.put("api:iot:status",     insertPerm("api:iot:status",     "IoT接入状态",   PermissionType.API, null, null, "/api/iot/status",          120));
        ids.put("api:iot:reload",     insertPerm("api:iot:reload",     "IoT设备表刷新", PermissionType.API, null, null, "/api/iot/reload-devices", 121));
        ids.put("api:iot:timeseries", insertPerm("api:iot:timeseries", "IoT时序曲线",   PermissionType.API, null, null, "/api/iot/timeseries",      122));

        // ── 应急调度（爆管关阀 / 停水推演） ─────────────────────
        ids.put("api:emergency:simulate", insertPerm("api:emergency:simulate", "爆管停水推演", PermissionType.API, null, null, "/api/emergency/simulate", 130));

        return ids;
    }

    private Integer insertPerm(String code, String name, PermissionType type,
                               Integer parentId, String route, String api, int sort) {
        SysPermission p = new SysPermission();
        p.setPermissionCode(code);
        p.setPermissionName(name);
        p.setPermissionType(type.getValue());
        p.setParentId(parentId);
        p.setRoutePath(route);
        p.setApiPath(api);
        p.setSortOrder(sort);
        p.setIsDelete(false);
        permissionMapper.insert(p);
        return p.getPermissionId();
    }

    private void seedRolePermissions(Map<String, Integer> permIds) {
        // 普通用户：首页 + GIS + 设备只读 + DMA漏损统计只读 + 数据权限
        List<String> normalPerms = List.of(
                "menu:dashboard", "menu:gis", "menu:device", "menu:dma-stat", "menu:pressure-config", "menu:repair-order",
                "data:order:own",
                "api:device:view", "api:device:list", "api:device:page",
                "api:device:zone-list", "api:device:statistics",
                "api:dma:zone-list", "api:dma:flow-single-day", "api:dma:flow-single-trend",
                "api:dma:flow-all-day", "api:dma:balance-single", "api:dma:balance-all",
                "api:dma:balance-trend", "api:dma:config-view",
                "api:pressure:global-view", "api:pressure:zone-view", "api:pressure:zone-list",
                "api:zmq:dashboard",
                "api:zmq:status",
                "api:iot:status", "api:iot:timeseries",
                "api:order:page", "api:order:view", "api:order:device-list", "api:order:statistics",
                "api:order:update-status", "api:order:photo-view", "api:order:photo-upload", "api:order:photo-delete",
                "api:emergency:simulate"
        );
        for (String code : normalPerms) {
            linkRole(UserRole.NORMAL_USER.getId(), permIds.get(code));
        }

        // 超级管理员：全部权限
        for (Integer permId : permIds.values()) {
            linkRole(UserRole.SUPER_ADMIN.getId(), permId);
        }
    }

    private void linkRole(short roleId, Integer permId) {
        SysRolePermission rp = new SysRolePermission();
        rp.setRoleId(roleId);
        rp.setPermissionId(permId);
        rolePermissionMapper.insert(rp);
    }

    private void seedAdminUser() {
        Long count = userMapper.selectCount(new LambdaQueryWrapper<SysUser>()
                .eq(SysUser::getUserName, "admin"));
        if (count > 0) {
            return;
        }
        SysUser admin = new SysUser();
        admin.setUserName("admin");
        admin.setUserPwd(passwordEncoder.encode("Admin@12345"));
        admin.setUserRole(UserRole.SUPER_ADMIN.getId());
        admin.setUserStatus(true);
        admin.setIsDelete(false);
        admin.setLoginErrorCount((short) 0);
        admin.setMustChangePwd(false);
        admin.setCreateTime(LocalDateTime.now());
        userMapper.insert(admin);
    }
}
