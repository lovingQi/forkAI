<template>
  <div data-testid="hmi-home" class="home">
    <section class="stage" :class="`tone-${stageTone}`">
      <div class="stage-visual">
        <div class="stage-head">
          <span data-testid="hmi-home-state" class="state-chip" :class="stageTone">
            <span class="state-dot"></span>
            <span>{{ stateLabel }}</span>
          </span>
          <div class="head-tags">
            <span v-if="isOnline && !avoidEnabled" class="sensor-chip warn">避障关</span>
            <span
              v-if="isOnline && forkLoaded !== null"
              data-testid="hmi-home-load"
              class="sensor-chip"
              :class="forkLoaded ? 'loaded' : 'empty'"
            >
              <HmiIcon name="pallet" :size="14" />
              <span>{{ forkLoaded ? '满载' : '空载' }}</span>
            </span>
            <span class="model-tag hmi-num">{{ modelLabel }}</span>
          </div>
        </div>

        <HmiVehicleStage
          :theme="hmi.settings.theme"
          :tone="stageTone"
          :obstacle-dir="obstacleDir"
          :perimeter-tone="perimeterTone"
          :loc-ring-tone="locRingTone"
          :charging="robot.charging"
          :online="isOnline"
        />

        <!-- Crown Gena 风格 Dynamic Coaching 动态处置引导条 -->
        <div
          v-if="coaching"
          data-testid="hmi-home-coaching"
          class="coaching-bar"
          :class="coaching.tone"
          role="alert"
          aria-live="polite"
        >
          <HmiIcon :name="coaching.icon" :size="18" />
          <span class="coaching-text">{{ coaching.text }}</span>
          <button
            v-if="coaching.action === 'charge'"
            type="button"
            class="coaching-btn"
            @click="goCharge"
          >
            去充电
          </button>
          <button
            v-else-if="coaching.action === 'faults'"
            type="button"
            class="coaching-btn"
            :class="coaching.tone"
            @click="hmi.faultDrawerOpen = true"
          >
            查看详情
          </button>
        </div>
      </div>

      <div class="metrics">
        <div class="metric">
          <div class="metric-head">
            <span class="metric-label">电量</span>
            <span v-if="isOnline && robot.charging" class="mini-badge ok">充电中</span>
          </div>
          <div class="metric-val hmi-num" :class="batteryTone">
            <strong>{{ batteryDisplay }}</strong>
            <span class="unit">%</span>
          </div>
          <div class="bar-track" aria-hidden="true">
            <div class="bar-fill" :class="batteryTone" :style="{ width: `${batteryPct}%` }"></div>
          </div>
        </div>

        <div class="metric fork-metric">
          <div class="fork-text">
            <span class="metric-label">叉高</span>
            <div class="metric-val hmi-num">
              <strong>{{ forkHeightNum }}</strong>
              <span class="unit">mm</span>
            </div>
            <span v-if="isOnline && forkBaffleTag" data-testid="hmi-home-baffle" class="range-hint tone-accent">
              {{ forkBaffleTag }}
            </span>
            <span v-else class="range-hint hmi-num">{{ forkMin }}–{{ forkMax }} mm</span>
          </div>
          <HmiForkGauge :height="forkHeightRaw" :min="forkMin" :max="forkMax" mode="compact" />
        </div>

        <div class="metric">
          <div class="metric-head">
            <span class="metric-label">当前地图</span>
            <HmiIcon name="map" :size="16" class="metric-icon" />
          </div>
          <div class="metric-text" :title="robot.mapName || '-'">{{ robot.mapName || '-' }}</div>
        </div>

        <button
          type="button"
          data-testid="hmi-home-alarm"
          class="metric metric-btn"
          :class="{ alerted: anyAlarm || Boolean(topActiveFault), warned: !anyAlarm && !topActiveFault && Boolean(unresetTaskError) }"
          @click="hmi.faultDrawerOpen = true"
        >
          <div class="metric-head">
            <span class="metric-label">系统告警</span>
            <span v-if="faultBadgeCount > 0" class="mini-badge danger hmi-num">
              {{ faultBadgeCount }} 项 ›
            </span>
            <HmiIcon
              v-else
              :name="!isOnline ? 'alert' : anyAlarm ? 'alert' : 'shield-ok'"
              :size="16"
              :class="!isOnline ? 'metric-icon' : anyAlarm ? 'tone-danger' : 'tone-ok'"
            />
          </div>
          <div class="metric-text" :class="alarmTextClass">{{ alarm }}</div>
          <span v-if="alarmSubText" class="range-hint hmi-mono">{{ alarmSubText }}</span>
        </button>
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
import { resolveTaskError, resolveVehicleFault, sortResolvedFaults } from '@/utils/faults'
import { OBSTACLE_META, resolveObstacleDir, type ObstacleDir } from '@/utils/truckState'
import HmiEntryTile from '@/hmi/components/HmiEntryTile.vue'
import HmiForkGauge from '@/hmi/components/HmiForkGauge.vue'
import HmiIcon, { type HmiIconName } from '@/hmi/components/HmiIcon.vue'
import HmiVehicleStage from '@/hmi/components/HmiVehicleStage.vue'

const hmi = useHmiStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const router = useRouter()
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }

const modelLabel = computed(() => (robot.robotType ? robot.robotType.toUpperCase() : 'R1500'))

// 单一严格告警优先级：离线 > 急停 > 定位丢失 > 避障受阻 > 其它告警 > 避障关 > 低电量 > 定位分低
const isOnline = computed(() => robot.connected)
const isEstop = computed(() => isOnline.value && robot.alarm === 'estop')
const isLost = computed(() => isOnline.value && !isEstop.value && robot.alarm === 'lost')
const avoidEnabled = computed(() => consoleStore.status?.avoidEnabled !== false && robot.safe !== false)

const obstacleDir = computed<ObstacleDir | null>(() => {
  if (!isOnline.value || isEstop.value || isLost.value) return null
  return resolveObstacleDir(robot.alarm, robot.truckState)
})
const obstacleAlert = computed(() => obstacleDir.value !== null)
const hasOtherAlarm = computed(() => isOnline.value && Boolean(robot.alarm && robot.alarm !== 'normal') && !isEstop.value && !isLost.value && !obstacleAlert.value)

// 车端活跃故障（排除仅做避障冗余的 ERROR0900，优先展示传感器超时与底层硬件故障）
const resolvedActiveFaults = computed(() =>
  isOnline.value
    ? sortResolvedFaults(robot.faults.active.map((f) => resolveVehicleFault(f, hmi.faultCatalog)))
    : []
)
const nonObsActiveFaults = computed(() => resolvedActiveFaults.value.filter((f) => f.code !== 'ERROR0900'))
const topActiveFault = computed(() => nonObsActiveFaults.value[0] || null)
const unresetTaskError = computed(() =>
  isOnline.value && robot.faults.taskError ? resolveTaskError(robot.faults.taskError, hmi.faultCatalog) : null
)
const faultBadgeCount = computed(() => {
  if (!isOnline.value) return 0
  const raw = resolvedActiveFaults.value.length + (unresetTaskError.value ? 1 : 0)
  if (raw > 0) return raw
  return isLost.value || hasOtherAlarm.value ? 1 : 0
})

const anyAlarm = computed(() =>
  isOnline.value && (isEstop.value || isLost.value || obstacleAlert.value || Boolean(topActiveFault.value) || hasOtherAlarm.value)
)

const perimeterTone = computed<'danger' | 'warn' | null>(() => {
  if (!isOnline.value) return null
  if (isEstop.value || obstacleDir.value === 'generic') return 'danger'
  if (topActiveFault.value) return topActiveFault.value.severity === 'warn' ? 'warn' : 'danger'
  if (!avoidEnabled.value && !obstacleAlert.value && !isLost.value) return 'warn'
  return null
})

const alarm = computed(() => {
  if (!isOnline.value) return '离线'
  if (isEstop.value) return '急停'
  if (isLost.value) return '定位丢失'
  if (obstacleDir.value) return OBSTACLE_META[obstacleDir.value].label
  if (topActiveFault.value) return topActiveFault.value.title
  if (hasOtherAlarm.value) return robot.alarm
  if (unresetTaskError.value) return unresetTaskError.value.title
  return '正常'
})

const alarmSubText = computed(() => {
  if (!isOnline.value || isEstop.value) return ''
  if (topActiveFault.value) return topActiveFault.value.code
  if (unresetTaskError.value && !obstacleAlert.value && !isLost.value) {
    return `${unresetTaskError.value.code} · 未复位`
  }
  return ''
})

const alarmTextClass = computed(() => {
  if (!isOnline.value) return 'tone-muted'
  if (anyAlarm.value) return 'tone-danger'
  if (unresetTaskError.value) return 'tone-warn'
  return 'tone-ok'
})

const locRingTone = computed<'ok' | 'warn' | 'danger'>(() => {
  if (!isOnline.value) return 'ok'
  if (isLost.value) return 'danger'
  if (robot.score > 0 && robot.score < 0.6) return 'warn'
  return 'ok'
})

const stageTone = computed(() => {
  if (!isOnline.value) return 'muted'
  if (anyAlarm.value) return 'danger'
  if (robot.charging) return 'ok'
  if (unresetTaskError.value || !avoidEnabled.value || locRingTone.value === 'warn') return 'warn'
  return 'accent'
})

const stateLabel = computed(() => {
  if (!isOnline.value) return '车端离线'
  if (isEstop.value) return '急停触发'
  if (isLost.value) return '定位丢失'
  if (obstacleDir.value) return OBSTACLE_META[obstacleDir.value].label
  if (topActiveFault.value) return `${topActiveFault.value.code} · ${topActiveFault.value.title}`
  if (hasOtherAlarm.value) return `告警 · ${robot.alarm}`
  if (unresetTaskError.value) return `待复位 · ${unresetTaskError.value.code}`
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

const coaching = computed<{ tone: 'danger' | 'warn'; icon: HmiIconName; text: string; action?: 'charge' | 'faults' } | null>(() => {
  if (!isOnline.value) {
    return { tone: 'danger', icon: 'alert', text: '车端通信断开，请检查电源与网络' }
  }
  if (isEstop.value) {
    return { tone: 'danger', icon: 'alert', text: '急停已触发，请确认现场安全后再解除' }
  }
  if (isLost.value) {
    return { tone: 'danger', icon: 'radar', text: '定位已丢失，请在后台地图重定位', action: faultBadgeCount.value ? 'faults' : undefined }
  }
  if (obstacleDir.value) {
    return { tone: 'danger', icon: 'alert', text: OBSTACLE_META[obstacleDir.value].guide }
  }
  if (topActiveFault.value) {
    return {
      tone: topActiveFault.value.severity === 'warn' ? 'warn' : 'danger',
      icon: 'alert',
      text: `${topActiveFault.value.code} ${topActiveFault.value.title}：${topActiveFault.value.suggestion}`,
      action: 'faults'
    }
  }
  if (hasOtherAlarm.value) {
    return { tone: 'danger', icon: 'alert', text: `告警 ${robot.alarm}，请检查车体状态`, action: 'faults' }
  }
  if (unresetTaskError.value) {
    return {
      tone: 'warn',
      icon: 'diag',
      text: `上次任务报错 ${unresetTaskError.value.code}（${unresetTaskError.value.title}），排查后请按车身复位键`,
      action: 'faults'
    }
  }
  if (!avoidEnabled.value) {
    return { tone: 'warn', icon: 'shield-off', text: '避障已关闭，请留意周边安全' }
  }
  if (robot.battery != null && batteryPct.value < 20 && !robot.charging) {
    return { tone: 'warn', icon: 'charge', text: '电量偏低，建议及时返航充电', action: 'charge' }
  }
  if (locRingTone.value === 'warn') {
    return { tone: 'warn', icon: 'radar', text: '定位分偏低，请检查雷达是否遮挡' }
  }
  return null
})

const forkMin = computed(() => {
  const down = Number(robot.forkInfo?.fork_down)
  const up = Number(robot.forkInfo?.fork_up)
  if (Number.isFinite(down) && Number.isFinite(up) && up > 0 && down >= 0 && down < up) return Math.round(down)
  return consoleStore.status?.limits?.forkLift?.min ?? 75
})
const forkMax = computed(() => {
  const down = Number(robot.forkInfo?.fork_down)
  const up = Number(robot.forkInfo?.fork_up)
  if (Number.isFinite(down) && Number.isFinite(up) && up > 0 && down >= 0 && down < up) return Math.round(up)
  return consoleStore.status?.limits?.forkLift?.max ?? 210
})
const forkHeightRaw = computed(() => {
  const h = robot.forkInfo?.fork_height
  return h == null ? null : Math.round(Number(h))
})
const forkHeightNum = computed(() => (forkHeightRaw.value == null ? '-' : String(forkHeightRaw.value)))
const forkLoaded = computed<boolean | null>(() =>
  typeof robot.forkInfo?.loaded === 'boolean' ? robot.forkInfo.loaded : null
)
const forkBaffleTag = computed(() => {
  const left = robot.forkInfo?.pallet_left === true
  const right = robot.forkInfo?.pallet_right === true
  if (left && right) return '双挡板触发'
  if (left) return '左挡板触发'
  if (right) return '右挡板触发'
  return ''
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
  padding: 14px 16px 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow: hidden;
}

.stage-visual::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(280px 220px at 50% 44%, var(--hmi-accent-soft), transparent 72%);
  pointer-events: none;
}

.stage.tone-danger .stage-visual::before {
  background: radial-gradient(280px 220px at 50% 44%, var(--hmi-danger-soft), transparent 72%);
}

.stage.tone-warn .stage-visual::before {
  background: radial-gradient(280px 220px at 50% 44%, var(--hmi-warn-soft), transparent 72%);
}

.stage-head {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.head-tags {
  display: flex;
  align-items: center;
  gap: 6px;
}

.sensor-chip {
  height: 28px;
  padding: 0 10px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.sensor-chip.warn {
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

.sensor-chip.loaded {
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
}

.sensor-chip.empty {
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-muted);
}

.state-chip {
  height: 32px;
  max-width: 72%;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
}

.state-chip.ok { background: var(--hmi-ok-soft); color: var(--hmi-ok); }
.state-chip.warn { background: var(--hmi-warn-soft); color: var(--hmi-warn); }
.state-chip.danger { background: var(--hmi-danger-soft); color: var(--hmi-danger); }
.state-chip.muted { background: var(--hmi-surface-inset); color: var(--hmi-muted); }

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

/* Dynamic Coaching 动态引导胶囊 */
.coaching-bar {
  position: relative;
  z-index: 2;
  padding: 9px 12px;
  border-radius: 13px;
  font-size: 14px;
  font-weight: 700;
  display: flex;
  align-items: center;
  gap: 8px;
}

.coaching-bar.warn {
  background: var(--hmi-warn-soft);
  border: 1px solid var(--hmi-warn);
  color: var(--hmi-warn);
}

.coaching-bar.danger {
  background: var(--hmi-danger-soft);
  border: 1px solid var(--hmi-danger);
  color: var(--hmi-danger);
}

.coaching-text {
  flex: 1;
  min-width: 0;
  line-height: 1.3;
}

.coaching-btn {
  min-height: 36px;
  padding: 0 12px;
  border: 0;
  border-radius: 10px;
  background: var(--hmi-warn);
  color: #18181b;
  font-size: 14px;
  font-weight: 800;
  cursor: pointer;
  flex-shrink: 0;
}

.coaching-btn.danger {
  background: var(--hmi-danger);
  color: #ffffff;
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

.metric.fork-metric {
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 10px 10px 10px 15px;
}

.fork-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.range-hint {
  font-size: 12px;
  font-weight: 600;
  color: var(--hmi-muted);
  white-space: nowrap;
}

.range-hint.tone-accent {
  color: var(--hmi-accent);
  font-weight: 700;
}

.metric.alerted {
  background: var(--hmi-danger-soft);
  border-color: var(--hmi-danger);
}

.metric.warned {
  background: var(--hmi-warn-soft);
  border-color: var(--hmi-warn);
}

.metric-btn {
  width: 100%;
  text-align: left;
  cursor: pointer;
  font-family: inherit;
  transition: transform 90ms ease, border-color 140ms ease;
}

.metric-btn:active {
  transform: scale(0.97);
}

.mini-badge.danger {
  background: var(--hmi-danger);
  color: #ffffff;
}

.tone-warn { color: var(--hmi-warn); }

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

.mini-badge.accent {
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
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

.metric-val.danger strong { color: var(--hmi-danger); }
.metric-val.warn strong { color: var(--hmi-warn); }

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
.tone-muted { color: var(--hmi-muted); }

/* 右侧主入口大卡 */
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
