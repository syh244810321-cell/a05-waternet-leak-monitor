package com.waternet.backend.report.config;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.waternet.backend.auth.entity.SysPermission;
import com.waternet.backend.auth.entity.SysRolePermission;
import com.waternet.backend.auth.enums.PermissionType;
import com.waternet.backend.auth.enums.UserRole;
import com.waternet.backend.auth.mapper.SysPermissionMapper;
import com.waternet.backend.auth.mapper.SysRolePermissionMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.boot.CommandLineRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;

/**
 * 报表中心菜单与接口权限种子（幂等）。
 *
 * <p>菜单权限（{@code permission_type=1} 且带 {@code route_path}）是前端动态路由的来源：
 * 没有这一条，报表页即使代码写好了也不会出现在左侧菜单里。</p>
 */
@Slf4j
@Component
@Order(26)
@RequiredArgsConstructor
public class ReportPermissionSeeder implements CommandLineRunner {

    private final SysPermissionMapper permissionMapper;
    private final SysRolePermissionMapper rolePermissionMapper;

    @Override
    public void run(String... args) {
        Integer menuId = upsertMenuPerm("menu:report", "报表中心", "/report/list", 10);
        Integer listId = upsertApiPerm("api:report:list", "报表查询", "/api/report/list", 141);
        Integer generateId = upsertApiPerm("api:report:generate", "报表生成", "/api/report/generate", 142);
        Integer exportId = upsertApiPerm("api:report:export", "报表导出", "/api/report/*/export", 143);

        for (short roleId : new short[]{UserRole.NORMAL_USER.getId(), UserRole.SUPER_ADMIN.getId()}) {
            linkIfAbsent(roleId, menuId);
            linkIfAbsent(roleId, listId);
            linkIfAbsent(roleId, generateId);
            linkIfAbsent(roleId, exportId);
        }
    }

    private Integer upsertMenuPerm(String code, String name, String routePath, int sort) {
        SysPermission existing = permissionMapper.selectOne(new LambdaQueryWrapper<SysPermission>()
                .eq(SysPermission::getPermissionCode, code));
        if (existing != null) {
            return existing.getPermissionId();
        }
        SysPermission perm = new SysPermission();
        perm.setPermissionCode(code);
        perm.setPermissionName(name);
        perm.setPermissionType(PermissionType.MENU.getValue());
        perm.setRoutePath(routePath);
        perm.setSortOrder(sort);
        perm.setIsDelete(false);
        permissionMapper.insert(perm);
        log.info("报表菜单权限已补充: {} -> {}", code, routePath);
        return perm.getPermissionId();
    }

    private Integer upsertApiPerm(String code, String name, String apiPath, int sort) {
        SysPermission existing = permissionMapper.selectOne(new LambdaQueryWrapper<SysPermission>()
                .eq(SysPermission::getPermissionCode, code));
        if (existing != null) {
            return existing.getPermissionId();
        }
        SysPermission perm = new SysPermission();
        perm.setPermissionCode(code);
        perm.setPermissionName(name);
        perm.setPermissionType(PermissionType.API.getValue());
        perm.setApiPath(apiPath);
        perm.setSortOrder(sort);
        perm.setIsDelete(false);
        permissionMapper.insert(perm);
        log.info("报表接口权限已补充: {}", code);
        return perm.getPermissionId();
    }

    private void linkIfAbsent(short roleId, Integer permId) {
        if (permId == null) {
            return;
        }
        Long count = rolePermissionMapper.selectCount(new LambdaQueryWrapper<SysRolePermission>()
                .eq(SysRolePermission::getRoleId, roleId)
                .eq(SysRolePermission::getPermissionId, permId));
        if (count > 0) {
            return;
        }
        SysRolePermission rp = new SysRolePermission();
        rp.setRoleId(roleId);
        rp.setPermissionId(permId);
        rolePermissionMapper.insert(rp);
    }
}
