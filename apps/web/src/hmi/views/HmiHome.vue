<template>
  <div data-testid="hmi-home" class="home">
    <section class="stage" :class="`tone-${stageTone}`">
      <div class="stage-visual">
        <div class="stage-head">
          <span data-testid="hmi-home-state" class="state-chip" :class="stageTone" :title="stateLabel">
            <span class="state-dot"></span>
            <span class="state-label">{{ stateLabel }}</span>
          </span>
          <div class="head-tags">
            <span v-if="isOnline && !avoidEnabled" class="sensor-chip warn">避障关</span>
            <span
              v-if="isOnline && robot.autoMode !== null"
              data-testid="hmi-home-auto-mode"
              class="sensor-chip"
              :class="robot.isManualMode ? 'manual' : 'auto'"
            >
              <HmiIcon :name="robot.isManualMode ? 'manual' : 'control'" :size="14" />
              <span>{{ robot.isManualMode ? '手动模式' : '自动模式' }}</span>
            </span>
            <span
              v-if="isOnline && forkLoaded !== null"
              data-testid="hmi-home-load"
              class="sensor-chip"
              :class="forkLoaded ? 'loaded' : 'empty'"
            >
              <HmiIcon name="pallet" :size="14" />
              <span>{{ forkLoaded ? '满载' : '空载' }}</span>
            </span>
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
          <button
            v-else-if="coaching.action === 'auto_localize'"
            type="button"
            data-testid="hmi-home-auto-localize"
            class="coaching-btn"
            :class="coaching.tone"
            @click="hmi.openAutoLocalize(true)"
          >
            一键自动定位
          </button>
        </div>
      </div>

      <!-- 方案 A：宽幅联体车速 + 舵轮转向角仪表带 -->
      <HmiDriveCluster
        :speed-mmps="robot.vel[0]"
        :steer-angle="robot.steerAngle"
        :max-speed-mmps="maxDriveSpeed"
        :online="isOnline"
      />

      <!-- 底部精简遥测：叉高 + 系统告警 + 通栏可点击当前地图条 -->
      <div class="metrics">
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

        <button
          type="button"
          data-testid="hmi-home-map"
          class="map-bar"
          :title="robot.mapName || '-'"
          @click="go('/hmi/maps')"
        >
          <span class="map-ico" aria-hidden="true">
            <HmiIcon name="map" :size="18" />
          </span>
          <div class="map-info">
            <span class="map-kicker">当前地图</span>
            <span class="map-name">{{ mapDisplay.name }}</span>
          </div>
          <span v-if="mapDisplay.dim" class="dim-badge hmi-num" :class="mapDisplay.dim === '3D' ? 'is-3d' : 'is-2d'">
            {{ mapDisplay.dim }}
          </span>
          <HmiIcon name="chevron-right" :size="18" class="map-arrow" />
        </button>
      </div>
    </section>

    <section class="entries">
      <HmiEntryTile
        featured
        icon="bolt"
        label="快速下发"
        subtitle="点位前往、取栈板、货叉升降一键执行"
        :meta="quickMeta"
        to="/hmi/quick"
      />
      <HmiEntryTile
        icon="list"
        label="任务清单"
        subtitle="启动、编辑或管理已保存搬运流程"
        :meta="taskListMeta"
        to="/hmi/tasks"
      />
      <HmiEntryTile
        icon="flow"
        label="自定义任务"
        subtitle="可视化节点连线编排动作与循环"
        :meta="customTaskMeta"
        to="/hmi/tasks/new"
      />
    </section>

    <nav class="dock">
      <button class="dock-btn action-btn return-charge" type="button" @click="goCharge">
        <span class="dock-ico ok"><HmiIcon name="charge" :size="22" /></span>
        <span>返回充电桩</span>
      </button>
      <button class="dock-btn action-btn return-standby" type="button" @click="goStandby">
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
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { listFlows, type FlowSummary } from '@/api/flows'
import { consoleErrorMessage } from '@/api/console'
import { runAdhoc } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import { buildQuick } from '@/hmi/quickTemplates'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { resolveTaskError, resolveVehicleFault, sortResolvedFaults } from '@/utils/faults'
import { evaluateLocalizationStatus } from '@/utils/localization'
import { formatMapDisplay } from '@/utils/telemetry'
import { OBSTACLE_META, resolveObstacleDir, type ObstacleDir } from '@/utils/truckState'
import HmiDriveCluster from '@/hmi/components/HmiDriveCluster.vue'
import HmiEntryTile from '@/hmi/components/HmiEntryTile.vue'
import HmiForkGauge from '@/hmi/components/HmiForkGauge.vue'
import HmiIcon, { type HmiIconName } from '@/hmi/components/HmiIcon.vue'
import HmiVehicleStage from '@/hmi/components/HmiVehicleStage.vue'

const hmi = useHmiStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const router = useRouter()
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }

const savedFlows = ref<FlowSummary[] | null>(null)

// 单一严格告警优先级：离线 > 急停 > 定位丢失 > 避障受阻 > 其它告警 > 避障关 > 低电量 > 定位异常
const isOnline = computed(() => robot.connected)
const isEstop = computed(() => isOnline.value && robot.alarm === 'estop')
const locSummary = computed(() =>
  evaluateLocalizationStatus({
    connected: robot.connected,
    localizationMode: robot.localizationMode,
    localizationState: robot.localizationState,
    lastSuccessAtMs: robot.lastLocStateSuccessAtMs,
    score: robot.score,
    alarm: robot.alarm
  })
)
const isLoc3dError = computed(() => locSummary.value.phaseCode === 100)
const isLost = computed(() => isOnline.value && !isEstop.value && robot.alarm === 'lost')
const avoidEnabled = computed(() => consoleStore.status?.avoidEnabled !== false && robot.safe !== false)

const obstacleDir = computed<ObstacleDir | null>(() => {
  if (!isOnline.value || isEstop.value || isLost.value) return null
  return resolveObstacleDir(robot.alarm, robot.truckState)
})
const obstacleAlert = computed(() => obstacleDir.value !== null)
const hasOtherAlarm = computed(() => isOnline.value && Boolean(robot.alarm && robot.alarm !== 'normal') && !isEstop.value && !isLost.value && !obstacleAlert.value)

// 车端活跃故障（包含 jarvis-g 离线时的 ROS 底层驱动直连故障；排除仅做避障冗余的 ERROR0900）
const resolvedActiveFaults = computed(() =>
  sortResolvedFaults(robot.effectiveActiveFaults.map((f) => resolveVehicleFault(f, hmi.faultCatalog)))
)
const nonObsActiveFaults = computed(() => resolvedActiveFaults.value.filter((f) => f.code !== 'ERROR0900'))
const topActiveFault = computed(() => nonObsActiveFaults.value[0] || null)
const unresetTaskError = computed(() =>
  isOnline.value && robot.faults.taskError ? resolveTaskError(robot.faults.taskError, hmi.faultCatalog) : null
)
const faultBadgeCount = computed(() => {
  const raw = resolvedActiveFaults.value.length + (unresetTaskError.value ? 1 : 0)
  if (raw > 0) return raw
  if (!isOnline.value) return 0
  return isLost.value || hasOtherAlarm.value ? 1 : 0
})

const anyAlarm = computed(
  () =>
    Boolean(topActiveFault.value) ||
    isLoc3dError.value ||
    (isOnline.value && (isEstop.value || isLost.value || obstacleAlert.value || hasOtherAlarm.value))
)

const perimeterTone = computed<'danger' | 'warn' | null>(() => {
  if (topActiveFault.value) return topActiveFault.value.severity === 'warn' ? 'warn' : 'danger'
  if (!isOnline.value) return null
  if (isEstop.value || obstacleDir.value === 'generic') return 'danger'
  if (!avoidEnabled.value && !obstacleAlert.value && !isLost.value) return 'warn'
  return null
})

const alarm = computed(() => {
  if (isEstop.value) return '急停'
  if (isLost.value) return '定位丢失'
  if (obstacleDir.value) return OBSTACLE_META[obstacleDir.value].label
  if (topActiveFault.value) return topActiveFault.value.title
  if (isLoc3dError.value) return '3D 定位异常'
  if (!isOnline.value) return robot.directOnline ? '正常' : '离线'
  if (hasOtherAlarm.value) return robot.alarm
  if (unresetTaskError.value) return unresetTaskError.value.title
  return '正常'
})

const alarmSubText = computed(() => {
  if (isEstop.value) return ''
  if (topActiveFault.value) {
    return robot.usingDirectFallback ? `${topActiveFault.value.code} · 直连` : topActiveFault.value.code
  }
  if (!isOnline.value) return robot.directOnline ? '驱动直连正常' : ''
  if (unresetTaskError.value && !obstacleAlert.value && !isLost.value) {
    return `${unresetTaskError.value.code} · 未复位`
  }
  return ''
})

const alarmTextClass = computed(() => {
  if (anyAlarm.value) return 'tone-danger'
  if (!isOnline.value) return robot.directOnline ? 'tone-ok' : 'tone-muted'
  if (unresetTaskError.value) return 'tone-warn'
  return 'tone-ok'
})

const locRingTone = computed<'ok' | 'warn' | 'danger'>(() => {
  if (!isOnline.value) return 'ok'
  if (locSummary.value.tone === 'danger') return 'danger'
  if (locSummary.value.tone === 'warn') return 'warn'
  return 'ok'
})

const stageTone = computed(() => {
  if (anyAlarm.value || isLoc3dError.value) return 'danger'
  if (!isOnline.value) return robot.directOnline ? 'warn' : 'muted'
  if (robot.charging) return 'ok'
  if (robot.isManualMode || unresetTaskError.value || !avoidEnabled.value || locRingTone.value === 'warn') return 'warn'
  return 'accent'
})

const stateLabel = computed(() => {
  if (isEstop.value) return '急停触发'
  if (isLost.value) return '定位丢失'
  if (obstacleDir.value) return OBSTACLE_META[obstacleDir.value].label
  if (topActiveFault.value) return `${topActiveFault.value.code} · ${topActiveFault.value.title}`
  if (isLoc3dError.value) return '3D 定位异常'
  if (!isOnline.value) return robot.directOnline ? '主控启动中' : '车端离线'
  if (hasOtherAlarm.value) return `告警 · ${robot.alarm}`
  if (unresetTaskError.value) return `待复位 · ${unresetTaskError.value.code}`
  if (locSummary.value.kind === 'loading') return locSummary.value.shortLabel
  if (locSummary.value.showDetail) return locSummary.value.shortLabel
  if (robot.charging) return '充电中'
  const raw = (robot.status || '').trim()
  if (!raw || /^(idle|stop|stopped)(\s*,\s*(idle|stop|stopped))*$/i.test(raw)) return '待命就绪'
  if (/pause/i.test(raw)) return '已暂停'
  if (/charg/i.test(raw)) return '充电中'
  if (/running|moving|drive|focklift|follow|pallet|head|goto|route/i.test(raw)) return '运行中'
  return raw
})

const batteryPct = computed(() => robot.effectiveBattery)

const coaching = computed<{
  tone: 'danger' | 'warn'
  icon: HmiIconName
  text: string
  action?: 'charge' | 'faults' | 'auto_localize'
} | null>(() => {
  if (isEstop.value) {
    return { tone: 'danger', icon: 'alert', text: '急停已触发，请确认现场安全后再解除' }
  }
  if (isLost.value) {
    const detailText = locSummary.value.reason ? `：${locSummary.value.reason}` : ''
    return {
      tone: 'danger',
      icon: 'radar',
      text: `${locSummary.value.stageLabel}${detailText}`,
      action:
        locSummary.value.canAutoLocalize && !locSummary.value.blockAutoLocalizeReason
          ? 'auto_localize'
          : undefined
    }
  }
  if (obstacleDir.value) {
    return { tone: 'danger', icon: 'alert', text: OBSTACLE_META[obstacleDir.value].guide }
  }
  if (topActiveFault.value) {
    const prefix = robot.usingDirectFallback ? '底层驱动直连：' : ''
    return {
      tone: topActiveFault.value.severity === 'warn' ? 'warn' : 'danger',
      icon: 'alert',
      text: `${prefix}${topActiveFault.value.code} ${topActiveFault.value.title}：${topActiveFault.value.suggestion}`,
      action: 'faults'
    }
  }
  if (isLoc3dError.value) {
    return {
      tone: 'danger',
      icon: 'radar',
      text: `${locSummary.value.stageLabel}：${locSummary.value.reason}。${locSummary.value.suggestion}`
    }
  }
  if (!isOnline.value) {
    if (robot.directOnline) {
      return { tone: 'warn', icon: 'diag', text: '车端主控正在启动中，底层驱动直连正常，请稍候发车', action: 'faults' }
    }
    return { tone: 'danger', icon: 'alert', text: '车端通信断开，请检查电源与网络' }
  }
  if (hasOtherAlarm.value) {
    return { tone: 'danger', icon: 'alert', text: `告警 ${robot.alarm}，请检查车体状态`, action: 'faults' }
  }
  // 现场切图/校准高频处于手动模式，定位异常与一键自动定位必须高于手动模式提示，不被遮蔽
  if (locSummary.value.showDetail) {
    const detailText = locSummary.value.reason ? `：${locSummary.value.reason}` : ''
    return {
      tone: locSummary.value.tone === 'danger' ? 'danger' : 'warn',
      icon: 'radar',
      text: `${locSummary.value.stageLabel}${detailText}`,
      action:
        locSummary.value.canAutoLocalize && !locSummary.value.blockAutoLocalizeReason
          ? 'auto_localize'
          : undefined
    }
  }
  if (robot.isManualMode) {
    return {
      tone: 'warn',
      icon: 'manual',
      text: '当前处于手动模式，无法执行自动任务，请将车身开关切回自动模式'
    }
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
  if (batteryPct.value != null && batteryPct.value < 20 && !robot.charging) {
    return { tone: 'warn', icon: 'charge', text: '电量偏低，建议及时返航充电', action: 'charge' }
  }
  return null
})

const maxDriveSpeed = computed(() => {
  const raw = Number(consoleStore.status?.limits?.trans?.max)
  return Number.isFinite(raw) && raw > 0 ? raw : 1500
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

const mapDisplay = computed(() => {
  const base = formatMapDisplay(robot.mapName, robot.localizationMode)
  if (robot.localizationMode === '3d') {
    const dirName =
      locSummary.value.activeMapDir ||
      (base.name !== '-' ? base.name : locSummary.value.activeMapName)
    if (dirName) {
      return { ...base, name: dirName, dim: '3D' as const }
    }
  }
  return base
})

const mapPointCount = computed(() => {
  const list = robot.map?.data?.Objs?.PathPoint
  if (!Array.isArray(list)) return 0
  const names = new Set<string>()
  for (const pp of list) {
    const n = String(pp?.name || '').trim()
    if (n) names.add(n)
  }
  return names.size
})

const quickMeta = computed(() =>
  mapPointCount.value > 0 ? `当前地图 ${mapPointCount.value} 个点位` : '5 种常用搬运动作'
)

const taskListMeta = computed(() => {
  if (savedFlows.value === null) return '已保存搬运流程'
  return savedFlows.value.length > 0 ? `共 ${savedFlows.value.length} 条任务` : '暂无已保存任务'
})

const customTaskMeta = computed(() => {
  if (savedFlows.value === null) return '节点编排 · 支持循环'
  const hmiCount = savedFlows.value.filter((f) => f.meta?.source === 'hmi').length
  return hmiCount > 0 ? `车载自建 ${hmiCount} 条` : '节点编排 · 支持循环'
})

onMounted(async () => {
  try {
    savedFlows.value = await listFlows()
  } catch {
    savedFlows.value = null
  }
})

function go(path: string) {
  router.push(path)
}

async function goCharge() {
  if (robot.isManualMode) {
    ElMessage.warning('当前处于手动模式，请切回自动模式后再下发指令')
    return
  }
  try {
    await ElMessageBox.confirm('确认周围无人后返回充电桩？', '返回充电桩', box)
  } catch {
    return
  }
  const built = buildQuick({ template: 'charge', point: '', forkPos: 0, angle: 0, endAction: 'none' })
  try {
    await runAdhoc(built.flow!)
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function goStandby() {
  if (robot.isManualMode) {
    ElMessage.warning('当前处于手动模式，请切回自动模式后再下发指令')
    return
  }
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
    ElMessage.error(consoleErrorMessage(e))
  }
}
</script>

<style scoped>
.home {
  height: 100%;
  display: grid;
  grid-template-columns: 432px 1fr;
  grid-template-rows: 1fr auto;
  gap: 16px;
  padding: 16px 18px;
  box-sizing: border-box;
}

/* 左侧数字车况舞台 */
.stage {
  grid-row: 1 / 3;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  border-radius: 26px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  min-height: 0;
}

.stage-visual {
  position: relative;
  flex: 1;
  min-height: 220px;
  border-radius: 20px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  padding: 12px 14px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow: hidden;
}

.stage-visual::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(280px 200px at 50% 44%, var(--hmi-accent-soft), transparent 72%);
  pointer-events: none;
}

.stage.tone-danger .stage-visual::before {
  background: radial-gradient(280px 200px at 50% 44%, var(--hmi-danger-soft), transparent 72%);
}

.stage.tone-warn .stage-visual::before {
  background: radial-gradient(280px 200px at 50% 44%, var(--hmi-warn-soft), transparent 72%);
}

.stage-head {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}

.head-tags {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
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
  white-space: nowrap;
  flex-shrink: 0;
}

.sensor-chip.warn {
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

.sensor-chip.auto {
  background: var(--hmi-ok-soft);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-ok);
}

.sensor-chip.manual {
  background: var(--hmi-warn-soft);
  border: 1px solid var(--hmi-warn);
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
  flex: 0 1 auto;
  min-width: 0;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  overflow: hidden;
  white-space: nowrap;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
}

.state-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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
  flex-shrink: 0;
}

/* Dynamic Coaching 动态引导胶囊 */
.coaching-bar {
  position: relative;
  z-index: 2;
  padding: 8px 12px;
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

/* 底部 2+1 精密遥测格：叉高 + 系统告警 / 通栏可点击当前地图 */
.metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  flex-shrink: 0;
}

.metric {
  padding: 11px 14px;
  border-radius: 16px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 5px;
  min-width: 0;
  min-height: 92px;
  box-sizing: border-box;
}

.metric.fork-metric {
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 10px 10px 10px 14px;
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

.mini-badge {
  font-size: 12px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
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

.metric-val {
  display: flex;
  align-items: baseline;
  gap: 4px;
  line-height: 1.05;
}

.metric-val strong {
  font-size: 26px;
  font-weight: 800;
  color: var(--hmi-text);
}

.unit {
  font-size: 13px;
  font-weight: 600;
  color: var(--hmi-muted);
}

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

/* 通栏可点击当前地图条（≥64px 触控目标） */
.map-bar {
  grid-column: 1 / -1;
  min-height: 64px;
  padding: 0 14px;
  border-radius: 16px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
  display: flex;
  align-items: center;
  gap: 11px;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: transform 90ms ease, border-color 140ms ease, background-color 140ms ease;
}

.map-bar:active {
  transform: scale(0.985);
  border-color: var(--hmi-accent-border);
  background: var(--hmi-surface-hover);
}

.map-ico {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.map-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.map-kicker {
  font-size: 12px;
  font-weight: 600;
  color: var(--hmi-muted);
  line-height: 1.15;
}

.map-name {
  font-size: 18px;
  font-weight: 700;
  color: var(--hmi-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  line-height: 1.25;
}

.dim-badge {
  height: 24px;
  padding: 0 8px;
  border-radius: 7px;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.04em;
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}

.dim-badge.is-3d {
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
}

.dim-badge.is-2d {
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
}

.map-arrow {
  color: var(--hmi-muted);
  flex-shrink: 0;
}

/* 右侧主入口大卡 */
.entries {
  display: grid;
  grid-template-columns: 1.12fr 1fr 1fr;
  gap: 16px;
  min-height: 0;
}

/* 右下分组式 Dock：左侧发车动作组 vs 右侧工具页面组 */
.dock {
  grid-column: 2;
  display: flex;
  align-items: stretch;
  gap: 12px;
}

.dock-sep {
  width: 2px;
  margin: 12px 4px;
  border-radius: 999px;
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

/* 发车类快捷动作组：语义浅色底座与边框，与纯页面跳转按钮明确拉开层次 */
.dock-btn.return-charge {
  background: linear-gradient(180deg, var(--hmi-surface-2) 0%, var(--hmi-ok-soft) 100%);
  border-color: color-mix(in srgb, var(--hmi-ok) 36%, var(--hmi-line));
}

.dock-btn.return-standby {
  background: linear-gradient(180deg, var(--hmi-surface-2) 0%, var(--hmi-accent-soft) 100%);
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
