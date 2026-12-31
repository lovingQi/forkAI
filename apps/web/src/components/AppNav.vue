<template>
  <nav
    class="app-nav"
    :class="{ bottom, compact, collapsed: isCollapsed }"
    aria-label="主导航"
    data-testid="app-nav"
  >
    <!-- 桌面侧栏：分组导航 + 展开/折叠双形态 + 6 态交互反馈 -->
    <template v-if="!bottom">
      <div class="nav-scroll">
        <section v-for="(group, gIdx) in groups" :key="group.id" class="nav-group">
          <div v-if="!isCollapsed" class="group-head">
            <span class="group-title">{{ group.title }}</span>
            <span class="group-code">{{ group.code }}</span>
          </div>
          <div v-else-if="gIdx > 0" class="rail-divider" aria-hidden="true" />

          <div class="group-items">
            <el-tooltip
              v-for="item in group.items"
              :key="item.to"
              :disabled="!isCollapsed"
              placement="right"
              :offset="10"
              :show-after="100"
              popper-class="nav-rail-tooltip"
            >
              <template #content>
                <div class="rail-tip">
                  <div class="rail-tip-head">
                    <strong>{{ item.label }}</strong>
                    <span v-if="item.badge" class="rail-tip-badge">{{ item.badge }}</span>
                  </div>
                  <div class="rail-tip-desc">{{ item.desc }}</div>
                </div>
              </template>

              <a
                :href="item.to"
                class="nav-item"
                :class="{
                  on: route.path === item.path,
                  pending: pendingPath === item.path,
                  'is-rail': isCollapsed
                }"
                :aria-current="route.path === item.path ? 'page' : undefined"
                :data-testid="`nav-item-${item.id}`"
                @click="onNavClick($event, item.path)"
              >
                <span class="nav-indicator" aria-hidden="true" />
                <span class="nav-icon" aria-hidden="true">
                  <!-- 监控总览 -->
                  <svg v-if="item.id === 'dashboard'" viewBox="0 0 20 20" fill="none">
                    <rect x="2.75" y="2.75" width="6.25" height="6.25" rx="1.4" stroke="currentColor" stroke-width="1.6" />
                    <rect x="11" y="2.75" width="6.25" height="4.25" rx="1.4" stroke="currentColor" stroke-width="1.6" />
                    <rect x="11" y="9" width="6.25" height="8.25" rx="1.4" stroke="currentColor" stroke-width="1.6" />
                    <rect x="2.75" y="11" width="6.25" height="6.25" rx="1.4" stroke="currentColor" stroke-width="1.6" />
                  </svg>
                  <!-- 任务编排 -->
                  <svg v-else-if="item.id === 'flow'" viewBox="0 0 20 20" fill="none">
                    <rect x="2.5" y="3" width="5.5" height="4.5" rx="1.2" stroke="currentColor" stroke-width="1.6" />
                    <rect x="12" y="12.5" width="5.5" height="4.5" rx="1.2" stroke="currentColor" stroke-width="1.6" />
                    <rect x="12" y="3" width="5.5" height="4.5" rx="1.2" stroke="currentColor" stroke-width="1.6" />
                    <path d="M8 5.25H12M5.25 7.5V12.25C5.25 13.63 6.37 14.75 7.75 14.75H12" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
                  </svg>
                  <!-- 任务记录 -->
                  <svg v-else-if="item.id === 'history'" viewBox="0 0 20 20" fill="none">
                    <path d="M4 5.5H16M4 10H16M4 14.5H11.5" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" />
                    <circle cx="15" cy="14.5" r="2.2" stroke="currentColor" stroke-width="1.5" />
                  </svg>
                  <!-- 地图管理 -->
                  <svg v-else-if="item.id === 'mapping'" viewBox="0 0 20 20" fill="none">
                    <path d="M2.75 5.2L7.5 3.3L12.5 5.3L17.25 3.4V14.8L12.5 16.7L7.5 14.7L2.75 16.6V5.2Z" stroke="currentColor" stroke-width="1.55" stroke-linejoin="round" />
                    <path d="M7.5 3.5V14.7M12.5 5.3V16.5" stroke="currentColor" stroke-width="1.4" />
                  </svg>
                  <!-- 手动遥控 -->
                  <svg v-else-if="item.id === 'control'" viewBox="0 0 20 20" fill="none">
                    <rect x="2.5" y="5.25" width="15" height="9.5" rx="3.2" stroke="currentColor" stroke-width="1.6" />
                    <path d="M6.75 8.2V11.8M4.95 10H8.55" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
                    <circle cx="13.5" cy="9.1" r="1" fill="currentColor" />
                    <circle cx="15.1" cy="10.9" r="1" fill="currentColor" />
                  </svg>
                  <!-- 参数配置 -->
                  <svg v-else-if="item.id === 'params'" viewBox="0 0 20 20" fill="none">
                    <path d="M3 5.5H17M3 10H17M3 14.5H17" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" />
                    <circle cx="7" cy="5.5" r="2" fill="var(--hud-nav-bg)" stroke="currentColor" stroke-width="1.6" />
                    <circle cx="13.2" cy="10" r="2" fill="var(--hud-nav-bg)" stroke="currentColor" stroke-width="1.6" />
                    <circle cx="8.5" cy="14.5" r="2" fill="var(--hud-nav-bg)" stroke="currentColor" stroke-width="1.6" />
                  </svg>
                  <!-- 车辆标定 -->
                  <svg v-else-if="item.id === 'calibration'" viewBox="0 0 20 20" fill="none">
                    <circle cx="10" cy="10" r="5.5" stroke="currentColor" stroke-width="1.6" />
                    <circle cx="10" cy="10" r="1.7" fill="currentColor" />
                    <path d="M10 2.2V4.5M10 15.5V17.8M2.2 10H4.5M15.5 10H17.8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
                  </svg>
                  <!-- 故障诊断 -->
                  <svg v-else viewBox="0 0 20 20" fill="none">
                    <path d="M2.5 10.5H5.8L7.6 5.2L10.6 14.8L12.6 9.5L14.2 10.5H17.5" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" />
                  </svg>
                </span>

                <span class="nav-label">{{ isCollapsed ? item.short : item.label }}</span>

                <span v-if="!isCollapsed && item.badge" class="nav-badge">{{ item.badge }}</span>
                <span v-else-if="!isCollapsed && pendingPath === item.path" class="nav-pending-dot" aria-hidden="true" />
                <svg
                  v-else-if="!isCollapsed"
                  class="nav-chevron"
                  viewBox="0 0 14 14"
                  fill="none"
                  aria-hidden="true"
                >
                  <path d="M5.25 3.5L8.75 7L5.25 10.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
                </svg>
              </a>
            </el-tooltip>
          </div>
        </section>
      </div>

      <!-- 底部紧凑车端状态与折叠开关 -->
      <footer class="nav-footer">
        <div v-if="!isCollapsed" class="veh-card">
          <div class="veh-row">
            <span class="veh-dot" :class="{ ok: robot.connected }" />
            <span class="veh-name" :title="vehicleLabel">{{ vehicleLabel }}</span>
            <span class="veh-bat">{{ batteryText }}</span>
          </div>
          <div v-if="batteryPct !== null" class="bat-track" aria-hidden="true">
            <span class="bat-fill" :class="{ low: batteryPct < 20 }" :style="{ width: `${batteryPct}%` }" />
          </div>
        </div>
        <div v-else class="rail-status" :title="`${vehicleLabel} · ${robot.connected ? '在线' : '离线'} · ${batteryText}`">
          <span class="veh-dot" :class="{ ok: robot.connected }" />
          <span class="rail-status-txt">{{ robot.connected ? '在线' : '离线' }}</span>
        </div>

        <el-tooltip
          :disabled="!isCollapsed"
          content="展开侧边导航栏"
          placement="right"
          :offset="10"
          :show-after="100"
          popper-class="nav-rail-tooltip"
        >
          <button
            type="button"
            class="collapse-btn"
            data-testid="nav-collapse-toggle"
            :aria-label="isCollapsed ? '展开侧边导航栏' : '收起侧边导航栏'"
            :aria-expanded="!isCollapsed"
            @click="themeStore.toggleNavCollapsed()"
          >
            <svg class="collapse-ico" :class="{ flip: isCollapsed }" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M9.75 3.75L5.5 8L9.75 12.25" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
              <path d="M13 3.75V12.25" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" opacity="0.55" />
            </svg>
            <span v-if="!isCollapsed">收起侧栏</span>
          </button>
        </el-tooltip>
      </footer>
    </template>

    <!-- 平板 / 手机底部导航栏（< 1024px） -->
    <template v-else>
      <a
        v-for="item in flatItems"
        :key="item.to"
        :href="item.to"
        class="bottom-item"
        :class="{ on: route.path === item.path, pending: pendingPath === item.path }"
        :aria-current="route.path === item.path ? 'page' : undefined"
        :data-testid="`nav-item-${item.id}`"
        @click="onNavClick($event, item.path)"
      >
        <span class="bottom-icon" aria-hidden="true">
          <svg v-if="item.id === 'dashboard'" viewBox="0 0 20 20" fill="none">
            <rect x="2.75" y="2.75" width="6.25" height="6.25" rx="1.4" stroke="currentColor" stroke-width="1.6" />
            <rect x="11" y="2.75" width="6.25" height="4.25" rx="1.4" stroke="currentColor" stroke-width="1.6" />
            <rect x="11" y="9" width="6.25" height="8.25" rx="1.4" stroke="currentColor" stroke-width="1.6" />
            <rect x="2.75" y="11" width="6.25" height="6.25" rx="1.4" stroke="currentColor" stroke-width="1.6" />
          </svg>
          <svg v-else-if="item.id === 'flow'" viewBox="0 0 20 20" fill="none">
            <rect x="2.5" y="3" width="5.5" height="4.5" rx="1.2" stroke="currentColor" stroke-width="1.6" />
            <rect x="12" y="12.5" width="5.5" height="4.5" rx="1.2" stroke="currentColor" stroke-width="1.6" />
            <rect x="12" y="3" width="5.5" height="4.5" rx="1.2" stroke="currentColor" stroke-width="1.6" />
            <path d="M8 5.25H12M5.25 7.5V12.25C5.25 13.63 6.37 14.75 7.75 14.75H12" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
          </svg>
          <svg v-else-if="item.id === 'history'" viewBox="0 0 20 20" fill="none">
            <path d="M4 5.5H16M4 10H16M4 14.5H11.5" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" />
            <circle cx="15" cy="14.5" r="2.2" stroke="currentColor" stroke-width="1.5" />
          </svg>
          <svg v-else-if="item.id === 'mapping'" viewBox="0 0 20 20" fill="none">
            <path d="M2.75 5.2L7.5 3.3L12.5 5.3L17.25 3.4V14.8L12.5 16.7L7.5 14.7L2.75 16.6V5.2Z" stroke="currentColor" stroke-width="1.55" stroke-linejoin="round" />
            <path d="M7.5 3.5V14.7M12.5 5.3V16.5" stroke="currentColor" stroke-width="1.4" />
          </svg>
          <svg v-else-if="item.id === 'control'" viewBox="0 0 20 20" fill="none">
            <rect x="2.5" y="5.25" width="15" height="9.5" rx="3.2" stroke="currentColor" stroke-width="1.6" />
            <path d="M6.75 8.2V11.8M4.95 10H8.55" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
            <circle cx="13.5" cy="9.1" r="1" fill="currentColor" />
            <circle cx="15.1" cy="10.9" r="1" fill="currentColor" />
          </svg>
          <svg v-else-if="item.id === 'params'" viewBox="0 0 20 20" fill="none">
            <path d="M3 5.5H17M3 10H17M3 14.5H17" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" />
            <circle cx="7" cy="5.5" r="2" fill="var(--hud-nav-bg)" stroke="currentColor" stroke-width="1.6" />
            <circle cx="13.2" cy="10" r="2" fill="var(--hud-nav-bg)" stroke="currentColor" stroke-width="1.6" />
            <circle cx="8.5" cy="14.5" r="2" fill="var(--hud-nav-bg)" stroke="currentColor" stroke-width="1.6" />
          </svg>
          <svg v-else-if="item.id === 'calibration'" viewBox="0 0 20 20" fill="none">
            <circle cx="10" cy="10" r="5.5" stroke="currentColor" stroke-width="1.6" />
            <circle cx="10" cy="10" r="1.7" fill="currentColor" />
            <path d="M10 2.2V4.5M10 15.5V17.8M2.2 10H4.5M15.5 10H17.8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
          </svg>
          <svg v-else viewBox="0 0 20 20" fill="none">
            <path d="M2.5 10.5H5.8L7.6 5.2L10.6 14.8L12.6 9.5L14.2 10.5H17.5" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </span>
        <span class="bottom-label">{{ compact ? item.short : item.label }}</span>
      </a>
    </template>
  </nav>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useConsoleThemeStore } from '@/stores/consoleTheme'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'

interface NavItem {
  id: 'dashboard' | 'flow' | 'history' | 'mapping' | 'control' | 'params' | 'calibration' | 'diagnosis'
  label: string
  short: string
  to: string
  path: string
  desc: string
  badge?: string
}

interface NavGroup {
  id: string
  title: string
  code: string
  items: NavItem[]
}

const route = useRoute()
const router = useRouter()
const themeStore = useConsoleThemeStore()
const robot = useRobotStore()
const session = useSessionStore()

const bottom = ref(window.innerWidth < 1024)
const compact = ref(window.innerWidth < 768)
const pendingPath = ref('')
const isCollapsed = computed(() => !bottom.value && themeStore.navCollapsed)

const groups: NavGroup[] = [
  {
    id: 'ops',
    title: '运行调度',
    code: 'OPS',
    items: [
      {
        id: 'dashboard',
        label: '监控总览',
        short: '监控',
        to: '#/',
        path: '/',
        desc: '实时地图、任务状态、车况遥测与 AI 日志'
      },
      {
        id: 'flow',
        label: '任务编排',
        short: '编排',
        to: '#/flow',
        path: '/flow',
        desc: '可视化拖拽编排与组合叉车任务流'
      },
      {
        id: 'history',
        label: '任务记录',
        short: '记录',
        to: '#/history',
        path: '/history',
        desc: '历史任务统计看板、Trace 快照与清理'
      }
    ]
  },
  {
    id: 'ctrl',
    title: '建图操控',
    code: 'CTRL',
    items: [
      {
        id: 'mapping',
        label: '地图管理',
        short: '地图',
        to: '#/mapping',
        path: '/mapping',
        desc: '2D / 3D 在线建图、地图切换与点位编辑'
      },
      {
        id: 'control',
        label: '手动遥控',
        short: '遥控',
        to: '#/control',
        path: '/control',
        desc: '现场点动驾驶、遥控面板与货叉动作'
      }
    ]
  },
  {
    id: 'eng',
    title: '工程运维',
    code: 'ENG',
    items: [
      {
        id: 'params',
        label: '参数配置',
        short: '参数',
        to: '#/params',
        path: '/params',
        desc: '车端全局参数检索、快捷编辑与文件管理'
      },
      {
        id: 'calibration',
        label: '车辆标定',
        short: '标定',
        to: '#/calibration',
        path: '/calibration',
        desc: '3D 激光外参与运动学自动标定工作台'
      },
      {
        id: 'diagnosis',
        label: '故障诊断',
        short: '诊断',
        to: '#/diagnosis',
        path: '/diagnosis',
        desc: '故障列表、部件自检与诊断包导出',
        badge: '规划中'
      }
    ]
  }
]

const flatItems = groups.flatMap((g) => g.items)

const vehicleLabel = computed(() => {
  const name = robot.name || session.vehicleId || '未连接车辆'
  return String(name)
})

const batteryPct = computed<number | null>(() => {
  const v = robot.battery
  if (typeof v !== 'number' || Number.isNaN(v)) return null
  return Math.max(0, Math.min(100, Math.round(v)))
})

const batteryText = computed(() => (batteryPct.value !== null ? `${batteryPct.value}%` : '--'))

async function onNavClick(ev: MouseEvent, path: string) {
  if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return
  ev.preventDefault()
  if (route.path === path) return
  pendingPath.value = path
  try {
    await router.push(path)
  } catch {
    /* router.onError 已统一处理并提示/刷新恢复 */
  } finally {
    if (pendingPath.value === path) pendingPath.value = ''
  }
}

function onResize() {
  bottom.value = window.innerWidth < 1024
  compact.value = window.innerWidth < 768
}
onMounted(() => window.addEventListener('resize', onResize))
onBeforeUnmount(() => window.removeEventListener('resize', onResize))
</script>

<style scoped>
.app-nav {
  position: relative;
  z-index: 10;
  width: 204px;
  flex: none;
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--hud-line);
  background: var(--hud-nav-bg, var(--hud-bg-2));
  transition: width 200ms cubic-bezier(0.2, 0, 0, 1), background-color 180ms ease, border-color 180ms ease;
  user-select: none;
}
.app-nav.collapsed {
  width: 68px;
}

.nav-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 12px 10px 10px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.app-nav.collapsed .nav-scroll {
  padding: 10px 7px;
  gap: 8px;
}

.nav-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 8px 3px;
}
.group-title {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--hud-muted);
}
.group-code {
  font-family: var(--hud-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--hud-muted);
  opacity: 0.65;
}

.rail-divider {
  height: 1px;
  margin: 2px 10px 6px;
  background: var(--hud-line);
}

.group-items {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

/* ===== 导航项 6 态交互反馈（Default / Hover / Active / Current / Pending / Focus） ===== */
.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 10px 9px 12px;
  border-radius: var(--hud-radius-sm, 6px);
  border: 1px solid transparent;
  color: var(--hud-text-2, var(--hud-muted));
  text-decoration: none;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
  transition:
    background-color 150ms cubic-bezier(0.2, 0, 0, 1),
    border-color 150ms cubic-bezier(0.2, 0, 0, 1),
    color 150ms cubic-bezier(0.2, 0, 0, 1),
    transform 110ms ease,
    box-shadow 150ms ease;
}

/* 左侧指示条（默认隐藏，Hover 滑出半透明预选条，Current 全亮） */
.nav-indicator {
  position: absolute;
  left: 0;
  top: 7px;
  bottom: 7px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--hud-accent);
  opacity: 0;
  transform: scaleY(0.35);
  transition: opacity 150ms ease, transform 180ms cubic-bezier(0.2, 0, 0, 1);
}

.nav-icon {
  width: 18px;
  height: 18px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--hud-muted);
  flex: none;
  transition: color 150ms ease, transform 160ms cubic-bezier(0.2, 0, 0, 1);
}
.nav-icon svg {
  width: 18px;
  height: 18px;
}

.nav-label {
  flex: 1;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.nav-badge {
  font-size: 10px;
  line-height: 1;
  padding: 2px 5px;
  border-radius: 999px;
  border: 1px solid var(--hud-line);
  background: var(--hud-surface-inset);
  color: var(--hud-muted);
  flex: none;
}

.nav-chevron {
  width: 13px;
  height: 13px;
  color: var(--hud-muted);
  opacity: 0;
  transform: translateX(-4px);
  flex: none;
  transition: opacity 150ms ease, transform 160ms cubic-bezier(0.2, 0, 0, 1), color 150ms ease;
}

.nav-pending-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--hud-accent);
  flex: none;
  animation: nav-pulse 0.9s ease-in-out infinite;
}
@keyframes nav-pulse {
  0%, 100% { opacity: 0.3; transform: scale(0.85); }
  50% { opacity: 1; transform: scale(1.1); }
}

/* Hover 态：清晰高亮底 + 边框显影 + 图标微移 + 左预选条 + 右侧微箭 */
.nav-item:hover:not(.on) {
  background: var(--hud-surface-hover);
  border-color: var(--hud-line);
  color: var(--hud-text);
}
.nav-item:hover:not(.on) .nav-icon {
  color: var(--hud-text);
  transform: translateX(2px);
}
.nav-item:hover:not(.on) .nav-indicator {
  opacity: 0.55;
  transform: scaleY(0.65);
}
.nav-item:hover:not(.on) .nav-chevron {
  opacity: 0.85;
  transform: translateX(0);
}

/* Active 按压态：轻阻尼下压手感 */
.nav-item:active {
  transform: scale(0.985);
}

/* Focus-Visible 键盘聚焦态 */
.nav-item:focus-visible {
  outline: 2px solid var(--hud-accent);
  outline-offset: -2px;
}

/* Current 当前激活态 */
.nav-item.on {
  background: var(--hud-accent-soft);
  border-color: var(--hud-line-strong);
  color: var(--hud-accent);
  font-weight: 600;
  box-shadow: 0 2px 10px var(--hud-accent-glow);
}
.nav-item.on .nav-icon {
  color: var(--hud-accent);
}
.nav-item.on .nav-indicator {
  opacity: 1;
  transform: scaleY(1);
}
.nav-item.on .nav-chevron {
  opacity: 0.9;
  transform: translateX(0);
  color: var(--hud-accent);
}
.nav-item.on:hover {
  background: var(--hud-accent-hover);
}

/* Pending 跳转加载态 */
.nav-item.pending {
  background: var(--hud-surface-hover);
  border-color: var(--hud-line-strong);
  color: var(--hud-text);
}

/* ===== 折叠态图标窄轨模式 ===== */
.nav-item.is-rail {
  flex-direction: column;
  justify-content: center;
  align-items: center;
  gap: 3px;
  padding: 8px 4px;
  text-align: center;
}
.nav-item.is-rail .nav-indicator {
  top: 8px;
  bottom: 8px;
}
.nav-item.is-rail .nav-label {
  flex: none;
  font-size: 11px;
  line-height: 1.15;
}
.nav-item.is-rail:hover:not(.on) .nav-icon {
  transform: translateY(-1px);
}

/* ===== 底部紧凑车端状态卡与折叠按钮 ===== */
.nav-footer {
  flex: none;
  padding: 10px;
  border-top: 1px solid var(--hud-line);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.app-nav.collapsed .nav-footer {
  padding: 8px 7px;
  align-items: center;
}

.veh-card {
  padding: 8px 10px;
  border-radius: var(--hud-radius-sm, 6px);
  border: 1px solid var(--hud-line);
  background: var(--hud-surface-inset);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.veh-row {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
}
.veh-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--hud-danger);
  flex: none;
}
.veh-dot.ok {
  background: var(--hud-done);
  box-shadow: 0 0 8px var(--hud-done);
}
.veh-name {
  flex: 1;
  min-width: 0;
  font-family: var(--hud-mono);
  font-weight: 600;
  color: var(--hud-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.veh-bat {
  font-family: var(--hud-mono);
  font-size: 11px;
  color: var(--hud-muted);
  flex: none;
}
.bat-track {
  height: 4px;
  border-radius: 999px;
  background: var(--hud-line);
  overflow: hidden;
}
.bat-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--hud-accent);
  transition: width 240ms ease;
}
.bat-fill.low {
  background: var(--hud-danger);
}

.rail-status {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  padding: 4px 0;
}
.rail-status-txt {
  font-size: 10px;
  color: var(--hud-muted);
}

.collapse-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  height: 32px;
  padding: 0 8px;
  border-radius: var(--hud-radius-sm, 6px);
  border: 1px solid var(--hud-line);
  background: transparent;
  color: var(--hud-muted);
  font-size: 12px;
  cursor: pointer;
  transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease, transform 110ms ease;
}
.collapse-btn:hover {
  background: var(--hud-surface-hover);
  border-color: var(--hud-line-strong);
  color: var(--hud-text);
}
.collapse-btn:active {
  transform: scale(0.97);
}
.collapse-btn:focus-visible {
  outline: 2px solid var(--hud-accent);
  outline-offset: -2px;
}
.collapse-ico {
  width: 15px;
  height: 15px;
  transition: transform 200ms ease;
}
.collapse-ico.flip {
  transform: rotate(180deg);
}

/* ===== 平板 / 手机底部导航栏 (< 1024px) ===== */
.app-nav.bottom {
  width: auto;
  flex-direction: row;
  justify-content: space-around;
  overflow-x: auto;
  border-right: 0;
  border-top: 1px solid var(--hud-line);
  padding: 6px 8px max(6px, env(safe-area-inset-bottom, 0px));
  gap: 4px;
}
.app-nav.bottom .bottom-item {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  color: var(--hud-muted);
  text-decoration: none;
  font-size: 12px;
  white-space: nowrap;
  text-align: center;
  padding: 6px 8px;
  min-width: 46px;
  border-radius: var(--hud-radius-sm, 6px);
  border: 1px solid transparent;
  touch-action: manipulation;
  transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease, transform 110ms ease;
}
.app-nav.bottom .bottom-icon {
  width: 17px;
  height: 17px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.app-nav.bottom .bottom-icon svg {
  width: 17px;
  height: 17px;
}
.app-nav.bottom .bottom-label {
  line-height: 1.15;
}
.app-nav.bottom .bottom-item:active {
  transform: scale(0.95);
}
.app-nav.bottom .bottom-item:hover:not(.on) {
  background: var(--hud-surface-hover);
  color: var(--hud-text);
}
.app-nav.bottom .bottom-item.on {
  color: var(--hud-accent);
  background: var(--hud-accent-soft);
  border-color: var(--hud-line-strong);
  font-weight: 600;
}
.app-nav.bottom .bottom-item.pending {
  color: var(--hud-text);
  border-color: var(--hud-line);
  opacity: 0.78;
}
.app-nav.bottom.compact {
  display: flex;
  justify-content: flex-start;
  overflow-x: auto;
  scrollbar-width: none;
  -webkit-overflow-scrolling: touch;
  padding: 5px 6px max(5px, env(safe-area-inset-bottom, 0px));
  gap: 2px;
}
.app-nav.bottom.compact::-webkit-scrollbar {
  display: none;
}
.app-nav.bottom.compact .bottom-item {
  flex: 1 0 46px;
  font-size: 11px;
  padding: 5px 2px;
}
</style>

<style>
.nav-rail-tooltip.el-popper {
  background: var(--hud-surface-2, #151f32) !important;
  border: 1px solid var(--hud-line-strong) !important;
  color: var(--hud-text) !important;
  border-radius: var(--hud-radius-sm, 6px) !important;
  box-shadow: var(--hud-shadow, 0 8px 24px rgba(0, 0, 0, 0.32)) !important;
  padding: 8px 10px !important;
}
.nav-rail-tooltip .el-popper__arrow::before {
  background: var(--hud-surface-2, #151f32) !important;
  border-color: var(--hud-line-strong) !important;
}
.nav-rail-tooltip .rail-tip {
  display: flex;
  flex-direction: column;
  gap: 3px;
  max-width: 210px;
}
.nav-rail-tooltip .rail-tip-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--hud-text);
}
.nav-rail-tooltip .rail-tip-badge {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 999px;
  border: 1px solid var(--hud-line);
  color: var(--hud-muted);
}
.nav-rail-tooltip .rail-tip-desc {
  font-size: 11px;
  line-height: 1.35;
  color: var(--hud-muted);
}
</style>
