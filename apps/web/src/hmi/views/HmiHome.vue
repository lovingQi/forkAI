<template>
  <div data-testid="hmi-home" class="home">
    <section class="stage" :class="`tone-${stageTone}`">
      <div class="stage-visual">
        <div class="stage-head">
          <span class="state-chip" :class="stageTone">
            <span class="state-dot"></span>
            <span>{{ stateLabel }}</span>
          </span>
          <span class="model-tag hmi-num">{{ modelLabel }}</span>
        </div>

        <div class="hero-wrap">
          <svg class="platform-halo" viewBox="0 0 360 110" aria-hidden="true">
            <defs>
              <radialGradient id="hmi-halo-fill" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stop-color="currentColor" stop-opacity="0.24" />
                <stop offset="68%" stop-color="currentColor" stop-opacity="0.06" />
                <stop offset="100%" stop-color="currentColor" stop-opacity="0" />
              </radialGradient>
            </defs>
            <ellipse cx="180" cy="60" rx="164" ry="42" fill="url(#hmi-halo-fill)" />
            <ellipse cx="180" cy="60" rx="146" ry="34" fill="none" stroke="currentColor" stroke-opacity="0.28" stroke-width="1.4" />
            <ellipse cx="180" cy="60" rx="112" ry="23" fill="none" stroke="currentColor" stroke-opacity="0.16" stroke-width="1" stroke-dasharray="5 6" />
          </svg>
          <img :src="heroSrc" alt="车辆示意图" class="hero-img" />
        </div>
      </div>

      <div class="metrics">
        <div class="metric">
          <div class="metric-head">
            <span class="metric-label">电量</span>
            <span v-if="robot.charging" class="mini-badge ok">充电中</span>
          </div>
          <div class="metric-val hmi-num" :class="batteryTone">
            <strong>{{ batteryDisplay }}</strong>
            <span class="unit">%</span>
          </div>
          <div class="bar-track" aria-hidden="true">
            <div class="bar-fill" :class="batteryTone" :style="{ width: `${batteryPct}%` }"></div>
          </div>
        </div>

        <div class="metric">
          <div class="metric-head">
            <span class="metric-label">叉高</span>
            <HmiIcon name="fork" :size="16" class="metric-icon" />
          </div>
          <div class="metric-val hmi-num">
            <strong>{{ forkHeightNum }}</strong>
            <span class="unit">mm</span>
          </div>
          <div class="bar-track" aria-hidden="true">
            <div class="bar-fill accent" :style="{ width: `${forkPct}%` }"></div>
          </div>
        </div>

        <div class="metric">
          <div class="metric-head">
            <span class="metric-label">当前地图</span>
            <HmiIcon name="map" :size="16" class="metric-icon" />
          </div>
          <div class="metric-text" :title="robot.mapName || '-'">{{ robot.mapName || '-' }}</div>
        </div>

        <div class="metric" :class="{ alerted: hasAlarm }">
          <div class="metric-head">
            <span class="metric-label">系统告警</span>
            <HmiIcon :name="hasAlarm ? 'alert' : 'shield-ok'" :size="16" :class="hasAlarm ? 'tone-danger' : 'tone-ok'" />
          </div>
          <div class="metric-text" :class="hasAlarm ? 'tone-danger' : 'tone-ok'">{{ alarm }}</div>
        </div>
      </div>
    </section>

    <section class="entries">
      <HmiEntryTile
        featured
        icon="bolt"
        label="快速下发"
        subtitle="点位前往、取栈板、货叉升降一键执行"
        to="/hmi/quick"
      />
      <HmiEntryTile
        icon="list"
        label="任务清单"
        subtitle="启动、编辑或管理已保存搬运流程"
        to="/hmi/tasks"
      />
      <HmiEntryTile
        icon="flow"
        label="自定义任务"
        subtitle="按点位序列编排多步动作与循环"
        to="/hmi/tasks/new"
      />
    </section>

    <nav class="dock">
      <button class="dock-btn return-charge" type="button" @click="goCharge">
        <span class="dock-ico ok"><HmiIcon name="charge" :size="22" /></span>
        <span>返回充电桩</span>
      </button>
      <button class="dock-btn return-standby" type="button" @click="goStandby">
        <span class="dock-ico accent"><HmiIcon name="standby" :size="22" /></span>
        <span>返回待机点</span>
      </button>
      <span class="dock-sep" aria-hidden="true"></span>
      <button class="dock-btn" type="button" @click="go('/hmi/manual')">
        <span class="dock-ico"><HmiIcon name="manual" :size="22" /></span>
        <span>手动操作</span>
      </button>
      <button class="dock-btn" type="button" @click="go('/hmi/history')">
        <span class="dock-ico"><HmiIcon name="history" :size="22" /></span>
        <span>任务记录</span>
      </button>
      <button class="dock-btn" type="button" @click="go('/hmi/settings')">
        <span class="dock-ico"><HmiIcon name="settings" :size="22" /></span>
        <span>更多设置</span>
      </button>
    </nav>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { runAdhoc } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import { buildQuick } from '@/hmi/quickTemplates'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import HmiEntryTile from '@/hmi/components/HmiEntryTile.vue'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import heroLightUrl from '@/assets/vehicle/hero-light.png'
import heroDarkUrl from '@/assets/vehicle/hero-dark.png'

const hmi = useHmiStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const router = useRouter()
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }

const heroSrc = computed(() => (hmi.settings.theme === 'dark' ? heroDarkUrl : heroLightUrl))
const modelLabel = computed(() => (robot.robotType ? robot.robotType.toUpperCase() : 'R1500'))

const hasAlarm = computed(() => Boolean(robot.alarm && robot.alarm !== 'normal'))
const alarm = computed(() => (hasAlarm.value ? robot.alarm : '正常'))

const stageTone = computed(() => {
  if (!robot.connected) return 'muted'
  if (hasAlarm.value) return 'danger'
  if (robot.charging) return 'ok'
  return 'accent'
})

const stateLabel = computed(() => {
  if (!robot.connected) return '车端离线'
  if (hasAlarm.value) return `告警 · ${robot.alarm}`
  if (robot.charging) return '充电中'
  const raw = (robot.status || '').trim()
  if (!raw || /^(idle)(,\s*idle)*$/i.test(raw)) return '待命就绪'
  if (/running/i.test(raw)) return '运行中'
  if (/pause/i.test(raw)) return '已暂停'
  if (/charg/i.test(raw)) return '充电中'
  return raw
})

const batteryPct = computed(() => {
  if (robot.battery == null) return 0
  return Math.max(0, Math.min(100, Math.round(Number(robot.battery))))
})
const batteryDisplay = computed(() => (robot.battery == null ? '-' : String(batteryPct.value)))
const batteryTone = computed(() => {
  if (robot.charging) return 'ok'
  if (robot.battery != null && batteryPct.value < 20) return 'danger'
  if (robot.battery != null && batteryPct.value < 35) return 'warn'
  return 'ok'
})

const forkHeightRaw = computed(() => {
  const h = robot.forkInfo?.fork_height
  return h == null ? null : Math.round(Number(h))
})
const forkHeightNum = computed(() => (forkHeightRaw.value == null ? '-' : String(forkHeightRaw.value)))
const forkPct = computed(() => {
  if (forkHeightRaw.value == null) return 0
  const max = consoleStore.status?.limits?.forkLift?.max || 210
  return Math.max(4, Math.min(100, Math.round((forkHeightRaw.value / Math.max(max, 1)) * 100)))
})

function go(path: string) {
  router.push(path)
}

async function goCharge() {
  try {
    await ElMessageBox.confirm('确认周围无人后返回充电桩？', '返回充电桩', box)
  } catch {
    return
  }
  const built = buildQuick({ template: 'charge', point: '', forkPos: 0, angle: 0, endAction: 'none' })
  try {
    await runAdhoc(built.flow!)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '下发失败')
  }
}

async function goStandby() {
  if (!hmi.settings.standbyPoint) {
    ElMessage.warning('请先在设置里指定待机点')
    return
  }
  try {
    await ElMessageBox.confirm(`确认周围无人后前往 ${hmi.settings.standbyPoint}？`, '返回待机点', box)
  } catch {
    return
  }
  const built = buildQuick({
    template: 'goto',
    point: hmi.settings.standbyPoint,
    forkPos: 0,
    angle: 0,
    endAction: 'none'
  })
  try {
    await runAdhoc(built.flow!)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '下发失败')
  }
}
</script>

<style scoped>
.home {
  height: 100%;
  display: grid;
  grid-template-columns: 432px 1fr;
  grid-template-rows: 1fr auto;
  gap: 18px;
  padding: 18px;
  box-sizing: border-box;
}

/* 左侧数字车况舞台 */
.stage {
  grid-row: 1 / 3;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px;
  border-radius: 26px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  min-height: 0;
}

.stage-visual {
  position: relative;
  flex: 1;
  min-height: 0;
  border-radius: 20px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  padding: 14px 16px 10px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.stage-visual::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(280px 220px at 50% 44%, var(--hmi-accent-soft), transparent 72%);
  pointer-events: none;
}

.stage-head {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.state-chip {
  height: 32px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
}

.state-chip.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.state-chip.danger {
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
}

.state-chip.muted {
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
}

.state-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: currentColor;
}

.model-tag {
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.1em;
  color: var(--hmi-muted);
  padding: 4px 10px;
  border-radius: 8px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
}

.hero-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px 0 8px;
}

.platform-halo {
  position: absolute;
  bottom: 4px;
  left: 50%;
  width: 98%;
  max-width: 368px;
  transform: translateX(-50%);
  color: var(--hmi-accent);
  pointer-events: none;
}

.stage.tone-ok .platform-halo {
  color: var(--hmi-ok);
}

.stage.tone-danger .platform-halo {
  color: var(--hmi-danger);
  animation: halo-pulse 1.8s ease-in-out infinite;
}

.stage.tone-muted .platform-halo {
  color: var(--hmi-muted);
  opacity: 0.45;
}

@keyframes halo-pulse {
  0%, 100% { opacity: 0.7; }
  50% { opacity: 1; }
}

.hero-img {
  position: relative;
  z-index: 1;
  max-width: 90%;
  max-height: 100%;
  object-fit: contain;
  display: block;
}

/* 2x2 精密遥测数据格 */
.metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.metric {
  padding: 13px 15px;
  border-radius: 16px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.metric.alerted {
  background: var(--hmi-danger-soft);
  border-color: var(--hmi-danger);
}

.metric-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.metric-label {
  font-size: 14px;
  font-weight: 600;
  color: var(--hmi-muted);
}

.metric-icon {
  color: var(--hmi-muted);
}

.mini-badge {
  font-size: 12px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
}

.mini-badge.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.metric-val {
  display: flex;
  align-items: baseline;
  gap: 4px;
  line-height: 1.05;
}

.metric-val strong {
  font-size: 28px;
  font-weight: 800;
  color: var(--hmi-text);
}

.metric-val.danger strong {
  color: var(--hmi-danger);
}

.metric-val.warn strong {
  color: var(--hmi-warn);
}

.unit {
  font-size: 14px;
  font-weight: 600;
  color: var(--hmi-muted);
}

.bar-track {
  height: 6px;
  border-radius: 999px;
  background: var(--hmi-surface-inset);
  overflow: hidden;
  margin-top: 2px;
}

.bar-fill {
  height: 100%;
  border-radius: 999px;
  transition: width 240ms ease;
}

.bar-fill.ok { background: var(--hmi-ok); }
.bar-fill.warn { background: var(--hmi-warn); }
.bar-fill.danger { background: var(--hmi-danger); }
.bar-fill.accent { background: var(--hmi-accent); }

.metric-text {
  font-size: 20px;
  font-weight: 700;
  color: var(--hmi-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  line-height: 1.3;
}

.tone-ok { color: var(--hmi-ok); }
.tone-danger { color: var(--hmi-danger); }

/* 右侧主入口大卡（去掉多余外层套娃框） */
.entries {
  display: grid;
  grid-template-columns: 1.12fr 1fr 1fr;
  gap: 16px;
  min-height: 0;
}

/* 右下分组式 Dock */
.dock {
  grid-column: 2;
  display: flex;
  align-items: stretch;
  gap: 12px;
}

.dock-sep {
  width: 1px;
  margin: 10px 2px;
  background: var(--hmi-line-strong);
  flex-shrink: 0;
}

.dock-btn {
  flex: 1;
  min-height: 88px;
  min-width: 64px;
  padding: 12px 8px;
  border-radius: 20px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 18px;
  font-weight: 700;
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  cursor: pointer;
  white-space: nowrap;
  transition:
    transform 90ms cubic-bezier(0.2, 0.8, 0.2, 1),
    border-color 140ms ease,
    background-color 140ms ease;
}

.dock-btn:active {
  transform: scale(0.96);
  border-color: var(--hmi-accent-border);
}

.dock-ico {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
  display: grid;
  place-items: center;
}

.dock-ico.ok {
  background: var(--hmi-ok-soft);
  border-color: transparent;
  color: var(--hmi-ok);
}

.dock-ico.accent {
  background: var(--hmi-accent-soft);
  border-color: var(--hmi-accent-border);
  color: var(--hmi-accent);
}
</style>
