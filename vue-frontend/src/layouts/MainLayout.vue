<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter, RouterView } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { resetDynamicRoutesFlag } from '@/router'
import { MENU_ICON_MAP } from '@/router/routes'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import { ElMessageBox } from 'element-plus'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

/** 当前激活菜单路径 */
const activeMenu = computed(() => route.path)

/**
 * 顶部横栏放不下 9 项，把「系统管理」这一类收进下拉。
 * 依据后端菜单 code 分组，不依赖中文名，菜单改名也不影响。
 */
const SYSTEM_CODES = ['menu:user', 'menu:role', 'menu:login-log']

const menuItems = computed(() =>
  auth.menus
    .filter((m): m is typeof m & { routePath: string } => !!m.routePath)
    .map((m) => ({
      code: m.code,
      name: m.name,
      path: m.routePath,
      icon: (ElementPlusIconsVue as Record<string, unknown>)[MENU_ICON_MAP[m.code] ?? 'Menu'],
    })),
)

const mainMenus = computed(() => menuItems.value.filter((m) => !SYSTEM_CODES.includes(m.code)))
const systemMenus = computed(() => menuItems.value.filter((m) => SYSTEM_CODES.includes(m.code)))
const systemActive = computed(() => systemMenus.value.some((m) => m.path === activeMenu.value))

const appTitle = import.meta.env.VITE_APP_TITLE ?? '智慧供水管网管理系统'

/** 用户名首字，用于头像圈 */
const userInitial = computed(() => (auth.username ?? '?').charAt(0).toUpperCase())

const settingIcon = (ElementPlusIconsVue as Record<string, unknown>).Setting
const arrowDownIcon = (ElementPlusIconsVue as Record<string, unknown>).ArrowDown
const screenIcon = (ElementPlusIconsVue as Record<string, unknown>).Monitor

async function handleLogout() {
  await ElMessageBox.confirm('确定退出当前账号？', '提示', { type: 'warning' })
  await auth.logout()
  resetDynamicRoutesFlag()
  router.push('/login')
}

/** 数字孪生大屏是独立全屏页，新开标签页打开，避免覆盖当前工作区 */
function openScreen() {
  window.open(router.resolve('/screen').href, '_blank')
}
</script>

<template>
  <div class="shell">
    <!--
      顶部导航：深海渐变横栏（原侧栏的品牌色搬上来），菜单水平居中，
      右侧数字大屏入口 + 账号区。内容区保持浅色工作区不变。
    -->
    <header class="topnav">
      <div class="topnav__brand">
        <span class="topnav__badge">
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
            <path
              d="M12 2.5c3.6 4.2 6.5 7.6 6.5 11a6.5 6.5 0 0 1-13 0c0-3.4 2.9-6.8 6.5-11z"
              fill="currentColor"
            />
          </svg>
        </span>
        <span class="topnav__brandtext">
          <strong>供水管网</strong>
          <em>{{ appTitle }}</em>
        </span>
      </div>

      <nav class="topnav__menu">
        <button
          v-for="item in mainMenus"
          :key="item.path"
          class="navitem"
          :class="{ 'navitem--active': item.path === activeMenu }"
          @click="router.push(item.path)"
        >
          <el-icon v-if="item.icon" class="navitem__icon"><component :is="item.icon" /></el-icon>
          <span>{{ item.name }}</span>
        </button>

        <el-dropdown v-if="systemMenus.length" trigger="click" @command="router.push">
          <button class="navitem" :class="{ 'navitem--active': systemActive }">
            <el-icon v-if="settingIcon" class="navitem__icon">
              <component :is="settingIcon" />
            </el-icon>
            <span>系统管理</span>
            <el-icon v-if="arrowDownIcon" class="navitem__caret">
              <component :is="arrowDownIcon" />
            </el-icon>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item
                v-for="item in systemMenus"
                :key="item.path"
                :command="item.path"
                :disabled="item.path === activeMenu"
              >
                {{ item.name }}
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </nav>

      <div class="topnav__right">
        <button class="screenbtn" @click="openScreen">
          <el-icon v-if="screenIcon"><component :is="screenIcon" /></el-icon>
          <span>数字大屏</span>
          <span class="screenbtn__dot" />
        </button>
        <span class="role-chip">{{ auth.roleName }}</span>
        <div class="user-chip">
          <span class="user-chip__avatar">{{ userInitial }}</span>
          <span class="user-chip__name">{{ auth.username }}</span>
        </div>
        <button class="logout-btn" @click="handleLogout">退出</button>
      </div>
    </header>

    <main class="content">
      <RouterView />
    </main>
  </div>
</template>

<style scoped lang="scss">
@use '@/styles/variables.scss' as *;

.shell {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
  background: $bg-base;
}

/* ---------- 顶部导航（深海渐变横栏） ---------- */
.topnav {
  flex: 0 0 auto;
  height: $topnav-height;
  display: flex;
  align-items: center;
  gap: 22px;
  padding: 0 22px;
  background: linear-gradient(95deg, $sidebar-bg-deep 0%, $sidebar-bg 55%, #06304f 100%);
  border-bottom: 1px solid rgba(55, 138, 221, 0.35);
  box-shadow: 0 2px 10px rgba(2, 25, 43, 0.35);
  z-index: 10;

  &__brand {
    display: flex;
    align-items: center;
    gap: 10px;
    flex: 0 0 auto;
  }

  &__badge {
    width: 32px;
    height: 32px;
    border-radius: 9px;
    display: flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    background: linear-gradient(145deg, $primary-hover, $primary-color);
    box-shadow: 0 3px 12px rgba(55, 138, 221, 0.45);
  }

  &__brandtext {
    display: flex;
    flex-direction: column;
    line-height: 1.2;

    strong {
      color: #fff;
      font-size: 15px;
      font-weight: 600;
      letter-spacing: 1px;
    }

    em {
      color: rgba(147, 184, 217, 0.75);
      font-size: 10px;
      font-style: normal;
      letter-spacing: 0.3px;
      white-space: nowrap;
    }
  }

  &__menu {
    display: flex;
    align-items: center;
    /* 菜单水平居中；窄屏放不下时 safe 退回起点，避免左端被裁 */
    justify-content: safe center;
    gap: 4px;
    flex: 1 1 auto;
    min-width: 0;
    overflow-x: auto;
    overflow-y: hidden;

    &::-webkit-scrollbar {
      height: 0;
    }
  }

  &__right {
    display: flex;
    align-items: center;
    gap: 12px;
    flex: 0 0 auto;
  }
}

/* 导航项：药丸式，激活态主色渐变 */
.navitem {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 7px;
  height: 36px;
  padding: 0 13px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: $sidebar-text;
  font-size: 13.5px;
  font-family: inherit;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background-color 0.16s,
    color 0.16s,
    border-color 0.16s;

  &:hover {
    color: #fff;
    background: $sidebar-hover-bg;
  }

  &--active {
    color: #fff;
    font-weight: 600;
    background: linear-gradient(135deg, $primary-hover, $primary-active);
    border-color: rgba(90, 165, 232, 0.5);
    box-shadow: 0 3px 12px rgba(24, 95, 165, 0.5);
  }

  &__icon {
    font-size: 15px;
  }

  &__caret {
    font-size: 11px;
    opacity: 0.7;
  }
}

/* 数字大屏入口：青绿描边按钮，与菜单区分 */
.screenbtn {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 34px;
  padding: 0 13px;
  border-radius: 8px;
  border: 1px solid rgba(93, 202, 165, 0.45);
  background: rgba(93, 202, 165, 0.1);
  color: #7fdcb8;
  font-size: 13px;
  font-family: inherit;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background-color 0.16s,
    border-color 0.16s;

  &:hover {
    background: rgba(93, 202, 165, 0.18);
    border-color: rgba(93, 202, 165, 0.6);
  }

  &__dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #34d399;
    box-shadow: 0 0 8px rgba(93, 202, 165, 0.9);
  }
}

/* 角色标签：深底上的半透明 chip（不用 el-tag，避免浅色主题样式打架） */
.role-chip {
  height: 24px;
  line-height: 22px;
  padding: 0 11px;
  border-radius: 99px;
  border: 1px solid rgba(147, 184, 217, 0.35);
  color: $sidebar-text;
  font-size: 12px;
  white-space: nowrap;
}

.user-chip {
  display: flex;
  align-items: center;
  gap: 8px;

  &__avatar {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 12.5px;
    font-weight: 600;
    color: #fff;
    background: linear-gradient(145deg, $primary-hover, $primary-color);
  }

  &__name {
    font-size: 13px;
    color: #e6f1fb;
  }
}

.logout-btn {
  border: none;
  background: transparent;
  color: rgba(147, 184, 217, 0.85);
  font-size: 13px;
  font-family: inherit;
  cursor: pointer;
  padding: 4px 6px;
  border-radius: 6px;
  transition: color 0.16s;

  &:hover {
    color: #fff;
  }
}

/* ---------- 内容区（浅色工作区，保持原样） ---------- */
.content {
  flex: 1 1 auto;
  overflow: auto;
  background: $page-bg;
}

@media (max-width: 1180px) {
  .topnav__brandtext em {
    display: none;
  }
}

@media (max-width: 900px) {
  .topnav__brandtext {
    display: none;
  }
  .user-chip__name {
    display: none;
  }
}
</style>
