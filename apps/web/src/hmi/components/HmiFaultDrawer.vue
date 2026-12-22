<template>
  <div
    v-if="hmi.faultDrawerOpen"
    data-testid="hmi-fault-drawer"
    class="drawer-backdrop"
    role="dialog"
    aria-modal="true"
    aria-labelledby="hmi-fault-drawer-title"
    @click.self="close"
  >
    <aside class="drawer">
      <header class="drawer-head">
        <div class="head-title">
          <span class="head-ico" :class="totalCount > 0 ? 'danger' : 'ok'">
            <HmiIcon :name="totalCount > 0 ? 'alert' : 'shield-ok'" :size="24" />
          </span>
          <div>
            <h2 id="hmi-fault-drawer-title">车辆故障与排查</h2>
            <p class="head-sub">
              {{
                robot.usingDirectFallback
                  ? activeItems.length > 0
                    ? `主控启动中 · 底层驱动直连发现 ${activeItems.length} 项故障`
                    : '主控启动中 · 底层驱动直连正常'
                  : !robot.connected
                    ? '车端离线，以下为最近同步状态'
                    : activeItems.length > 0
                      ? `发现 ${activeItems.length} 项活跃故障${taskErrorItem || lastFailure ? ' · 含任务异常' : ''}`
                      : taskErrorItem || lastFailure
                        ? '当前无活跃故障 · 含未复位任务异常'
                        : '当前无活跃故障，车辆状态正常'
              }}
            </p>
          </div>
        </div>
        <button type="button" class="close-btn" data-testid="hmi-fault-drawer-close" @click="close">
          <HmiIcon name="close" :size="24" />
          <span>关闭</span>
        </button>
      </header>

      <div class="drawer-body">
        <!-- 区块 1：当前活跃故障 -->
        <section class="group">
          <div class="group-head">
            <h3>当前车端活跃故障</h3>
            <span class="count-pill hmi-num" :class="activeItems.length ? 'danger' : 'ok'">
              {{ activeItems.length }} 项
            </span>
          </div>

          <div v-if="activeItems.length" class="cards">
            <article
              v-for="item in activeItems"
              :key="`${item.source}-${item.code}`"
              class="fault-card"
              :class="`sev-${item.severity}`"
            >
              <div class="fc-top">
                <span class="code-chip hmi-mono">{{ item.code }}</span>
                <span class="sev-chip" :class="item.severity">{{ severityLabel(item.severity) }}</span>
                <span class="cat-chip">{{ item.category }}</span>
                <span v-if="sourceLabel(item.source) && sourceLabel(item.source) !== item.category" class="src-txt">{{ sourceLabel(item.source) }}</span>
                <span v-if="formatFaultTime(item.ts)" class="ts-txt hmi-num">{{ formatFaultTime(item.ts) }}</span>
              </div>
              <h4 class="fc-title">{{ item.title }}</h4>
              <p v-if="item.detail && item.detail !== item.title" class="fc-detail">{{ item.detail }}</p>
              <div class="fc-guide">
                <HmiIcon name="diag" :size="16" />
                <span>{{ item.suggestion }}</span>
              </div>
            </article>
          </div>

          <div v-else class="empty-box ok">
            <HmiIcon name="shield-ok" :size="26" />
            <span>
              {{
                robot.connected
                  ? '当前无传感器、定位或底层硬件故障'
                  : robot.directOnline
                    ? '车端主控正在启动，底层驱动直连无故障'
                    : '车端当前离线，请检查通信链路'
              }}
              <template v-if="robot.effectiveDriverStatus">
                （底层驱动{{ robot.usingDirectFallback ? '直连' : '' }}：{{ robot.effectiveDriverStatus.systemStatus || '-' }} · {{ formatDriverErrorHex(robot.effectiveDriverStatus.systemErrorCode) }}）
              </template>
            </span>
          </div>
        </section>

        <!-- 区块 2：最近任务异常（未复位车端 task_error / 最近失败任务流） -->
        <section class="group">
          <div class="group-head">
            <h3>最近任务异常</h3>
            <span v-if="taskErrorItem" class="count-pill warn">车端未复位</span>
          </div>

          <div v-if="taskErrorItem || lastFailure" class="cards">
            <article
              v-if="taskErrorItem"
              data-testid="hmi-fault-drawer-task-error"
              class="fault-card sev-error"
            >
              <div class="fc-top">
                <span class="code-chip hmi-mono">{{ taskErrorItem.code }}</span>
                <span class="sev-chip warn">车端任务错</span>
                <span class="cat-chip">{{ taskErrorItem.category }}</span>
                <span v-if="formatFaultTime(taskErrorItem.ts)" class="ts-txt hmi-num">
                  {{ formatFaultTime(taskErrorItem.ts) }}
                </span>
              </div>
              <h4 class="fc-title">{{ taskErrorItem.title }}</h4>
              <p v-if="taskErrorItem.detail && taskErrorItem.detail !== taskErrorItem.title" class="fc-detail">
                {{ taskErrorItem.detail }}
              </p>
              <div class="fc-guide">
                <HmiIcon name="diag" :size="16" />
                <span>{{ taskErrorItem.suggestion }}（排查后请按车身复位键清除车端错误状态）</span>
              </div>
            </article>

            <article
              v-if="showDistinctFlowFailure && lastFailure"
              data-testid="hmi-fault-drawer-flow-failure"
              class="fault-card sev-error"
            >
              <div class="fc-top">
                <span class="code-chip hmi-mono">{{ lastFailure.code }}</span>
                <span class="sev-chip error">最近任务流失败</span>
                <span class="cat-chip">{{ lastFailure.category }}</span>
                <span v-if="formatFaultTime(lastFailure.ts || lastFailure.occurredAt)" class="ts-txt hmi-num">
                  {{ formatFaultTime(lastFailure.ts || lastFailure.occurredAt) }}
                </span>
              </div>
              <h4 class="fc-title">{{ lastFailure.title }}</h4>
              <p class="fc-detail">
                任务：{{ lastFailure.flowName || lastFailure.flowId || '-' }}
                <template v-if="lastFailure.nodeLabel"> · 步骤：{{ lastFailure.nodeLabel }}</template>
                <template v-if="lastFailure.detail && lastFailure.detail !== lastFailure.title">
                  · {{ lastFailure.detail }}
                </template>
              </p>
              <div class="fc-guide">
                <HmiIcon name="diag" :size="16" />
                <span>{{ lastFailure.suggestion }}</span>
              </div>
            </article>
          </div>

          <div v-else class="empty-box muted">
            <HmiIcon name="info" :size="22" />
            <span>暂无未复位任务报错记录</span>
          </div>
        </section>
      </div>

      <footer class="drawer-foot">
        <button type="button" class="foot-btn" @click="goHistory">
          <HmiIcon name="history" :size="20" />
          <span>查看任务记录</span>
        </button>
        <button type="button" class="foot-btn" @click="goDiagnosis">
          <HmiIcon name="diag" :size="20" />
          <span>进入系统诊断</span>
        </button>
      </footer>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import {
  formatDriverErrorHex,
  formatFaultTime,
  resolveTaskError,
  resolveVehicleFault,
  severityLabel,
  sortResolvedFaults,
  sourceLabel,
  type ResolvedFault
} from '@/utils/faults'
import { OBSTACLE_META, resolveObstacleDir } from '@/utils/truckState'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const router = useRouter()
const hmi = useHmiStore()
const robot = useRobotStore()
const session = useSessionStore()

const activeItems = computed<ResolvedFault[]>(() => {
  const list = robot.effectiveActiveFaults.map((item) => resolveVehicleFault(item, hmi.faultCatalog))
  const codes = new Set(list.map((i) => i.code))
  if (robot.connected) {
    if (robot.alarm === 'lost' && !codes.has('ERROR0508') && !codes.has('ERROR0603')) {
      list.push({
        code: 'ERROR0508',
        title: '定位丢失',
        category: '定位导航',
        severity: 'fatal',
        detail: '车端上报定位丢失状态',
        suggestion: '核对当前地图是否正确，随后在后台执行重定位',
        source: 'runtime',
        ts: '',
        level: 2
      })
    }
    const dir = resolveObstacleDir(robot.alarm, robot.truckState)
    if (dir && !codes.has('ERROR0900')) {
      list.push({
        code: 'ERROR0900',
        title: OBSTACLE_META[dir].label,
        category: '安全避障',
        severity: 'warn',
        detail: OBSTACLE_META[dir].guide,
        suggestion: OBSTACLE_META[dir].guide,
        source: 'runtime',
        ts: '',
        level: 1
      })
    }
  }
  return sortResolvedFaults(list)
})

const taskErrorItem = computed(() =>
  robot.faults.taskError ? resolveTaskError(robot.faults.taskError, hmi.faultCatalog) : null
)
const lastFailure = computed(() => session.lastFlowFailure)
const showDistinctFlowFailure = computed(() => {
  if (!lastFailure.value) return false
  if (!taskErrorItem.value) return true
  return (
    lastFailure.value.code !== taskErrorItem.value.code ||
    Boolean(lastFailure.value.nodeLabel)
  )
})

const totalCount = computed(() => activeItems.value.length + (taskErrorItem.value ? 1 : 0))

function close() {
  hmi.faultDrawerOpen = false
}

function goHistory() {
  hmi.faultDrawerOpen = false
  if (session.activeFailure) session.dismissFailure()
  void router.push('/hmi/history')
}

function goDiagnosis() {
  hmi.faultDrawerOpen = false
  if (session.activeFailure) session.dismissFailure()
  void router.push('/hmi/settings/diagnosis')
}
</script>

<style scoped>
.drawer-backdrop {
  position: fixed;
  inset: 0;
  z-index: 58;
  display: flex;
  justify-content: flex-end;
  background: rgba(15, 23, 42, 0.56);
  backdrop-filter: blur(5px);
}

.drawer {
  width: min(620px, 92vw);
  height: 100%;
  background: var(--hmi-surface-1);
  border-left: 1px solid var(--hmi-line-strong);
  box-shadow: -18px 0 48px rgba(0, 0, 0, 0.28);
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.drawer-head {
  padding: 20px 24px;
  border-bottom: 1px solid var(--hmi-line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-shrink: 0;
}

.head-title {
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.head-ico {
  width: 48px;
  height: 48px;
  border-radius: 15px;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.head-ico.danger {
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
}

.head-ico.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.drawer-head h2 {
  margin: 0;
  font-size: 22px;
  font-weight: 800;
  color: var(--hmi-text);
}

.head-sub {
  margin: 4px 0 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--hmi-muted);
}

.close-btn {
  min-height: 64px;
  min-width: 112px;
  padding: 0 18px;
  border-radius: 16px;
  border: 1px solid var(--hmi-line-strong);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 17px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  cursor: pointer;
}

.close-btn:active {
  transform: scale(0.96);
}

.drawer-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 22px;
}

.group {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.group-head h3 {
  margin: 0;
  font-size: 16px;
  font-weight: 800;
  color: var(--hmi-text-2);
}

.count-pill {
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 800;
}

.count-pill.danger { background: var(--hmi-danger-soft); color: var(--hmi-danger); }
.count-pill.warn { background: var(--hmi-warn-soft); color: var(--hmi-warn); }
.count-pill.ok { background: var(--hmi-ok-soft); color: var(--hmi-ok); }

.cards {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.fault-card {
  position: relative;
  overflow: hidden;
  padding: 16px 18px 16px 22px;
  border-radius: 18px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.fault-card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 6px;
  background: var(--hmi-danger);
}

.fault-card.sev-warn::before {
  background: var(--hmi-warn);
}

.fc-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.code-chip {
  padding: 3px 10px;
  border-radius: 8px;
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
  font-size: 14px;
  font-weight: 800;
}

.sev-warn .code-chip {
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

.sev-chip {
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 800;
}

.sev-chip.fatal,
.sev-chip.error {
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
}

.sev-chip.warn {
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

.cat-chip {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--hmi-surface-inset);
  color: var(--hmi-text-2);
  font-size: 12px;
  font-weight: 700;
}

.src-txt,
.ts-txt {
  font-size: 13px;
  color: var(--hmi-muted);
  font-weight: 600;
}

.ts-txt {
  margin-left: auto;
}

.fc-title {
  margin: 0;
  font-size: 20px;
  font-weight: 800;
  color: var(--hmi-text);
  line-height: 1.25;
}

.fc-detail {
  margin: 0;
  font-size: 15px;
  color: var(--hmi-muted);
  line-height: 1.4;
  word-break: break-word;
}

.fc-guide {
  padding: 10px 13px;
  border-radius: 12px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
  font-size: 15px;
  font-weight: 600;
  line-height: 1.45;
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.fc-guide :deep(.hmi-icon) {
  margin-top: 2px;
  color: var(--hmi-accent);
}

.empty-box {
  padding: 18px 20px;
  border-radius: 16px;
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 16px;
  font-weight: 700;
}

.empty-box.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.empty-box.muted {
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
}

.drawer-foot {
  padding: 16px 24px;
  border-top: 1px solid var(--hmi-line);
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  flex-shrink: 0;
}

.foot-btn {
  min-height: 64px;
  border-radius: 16px;
  border: 1px solid var(--hmi-line-strong);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 17px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  cursor: pointer;
}

.foot-btn:active {
  transform: scale(0.97);
}
</style>
