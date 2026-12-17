<template>
  <div
    v-if="visible && failure"
    data-testid="hmi-task-failure-modal"
    class="backdrop"
    role="alertdialog"
    aria-modal="true"
    aria-labelledby="hmi-fail-title"
  >
    <article class="card">
      <div class="top-band" aria-hidden="true"></div>

      <header class="head">
        <div class="head-left">
          <span class="kicker">
            <HmiIcon name="alert" :size="20" />
            <span>任务未完成</span>
          </span>
          <span data-testid="hmi-failure-code" class="code-badge hmi-mono">{{ failure.code }}</span>
          <span class="meta-chip">{{ failure.category || '任务执行' }}</span>
          <span v-if="sourceText && sourceText !== (failure.category || '任务执行')" class="meta-chip muted">{{ sourceText }}</span>
        </div>
        <span v-if="timeText" class="time hmi-num">
          <HmiIcon name="clock" :size="16" />
          <span>{{ timeText }}</span>
        </span>
      </header>

      <h1 id="hmi-fail-title" data-testid="hmi-failure-title" class="title">
        {{ failure.title }}
      </h1>

      <div class="ctx-grid">
        <div class="ctx-cell">
          <span class="ctx-lbl">失败任务</span>
          <strong class="ctx-val">{{ failure.flowName || failure.flowId || '临时任务' }}</strong>
        </div>
        <div class="ctx-cell">
          <span class="ctx-lbl">失败步骤</span>
          <strong class="ctx-val">{{ failure.nodeLabel || failure.nodeId || '执行阶段' }}</strong>
        </div>
        <div v-if="showDetail" class="ctx-cell wide">
          <span class="ctx-lbl">原始说明 / 实测偏差</span>
          <strong class="ctx-val detail">{{ failure.detail }}</strong>
        </div>
      </div>

      <section class="guide-box">
        <div class="guide-head">
          <HmiIcon name="diag" :size="20" />
          <span>现场排查建议</span>
        </div>
        <p data-testid="hmi-failure-suggestion" class="guide-text">
          {{ failure.suggestion || '请检查车体状态与故障详情，排查完成后复位重试。' }}
        </p>
      </section>

      <footer class="actions">
        <button
          type="button"
          class="btn secondary"
          data-testid="hmi-failure-open-faults"
          @click="openFaults"
        >
          <HmiIcon name="alert" :size="20" />
          <span>{{ hasVehicleFaults ? `查看当前故障 (${vehicleFaultCount})` : '查看车辆故障' }}</span>
        </button>
        <button
          type="button"
          class="btn secondary"
          data-testid="hmi-failure-open-history"
          @click="openHistory"
        >
          <HmiIcon name="history" :size="20" />
          <span>任务记录</span>
        </button>
        <button
          type="button"
          class="btn primary"
          data-testid="hmi-failure-dismiss"
          @click="dismiss"
        >
          <HmiIcon name="check" :size="22" />
          <span>知道了，返回首页</span>
        </button>
      </footer>
    </article>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import { formatFaultTime, sourceLabel } from '@/utils/faults'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const router = useRouter()
const hmi = useHmiStore()
const robot = useRobotStore()
const session = useSessionStore()
const trace = useTraceStore()

const flowBusy = computed(() => session.flowStatus === 'running' || session.flowStatus === 'paused')
const externalBusy = computed(
  () =>
    trace.mission?.source === 'external' &&
    (trace.mission.status === 'running' || trace.mission.status === 'paused')
)
const failure = computed(() => session.activeFailure)
const visible = computed(() => !flowBusy.value && !externalBusy.value && Boolean(failure.value))

const sourceText = computed(() => sourceLabel(failure.value?.source))
const timeText = computed(() => formatFaultTime(failure.value?.ts || failure.value?.occurredAt))
const showDetail = computed(() => {
  const d = (failure.value?.detail || '').trim()
  const t = (failure.value?.title || '').trim()
  return Boolean(d) && d !== t
})

const vehicleFaultCount = computed(() => {
  const active = robot.faults.active.length
  const task = robot.faults.taskError ? 1 : 0
  return active + task
})
const hasVehicleFaults = computed(() => vehicleFaultCount.value > 0)

function dismiss() {
  session.dismissFailure()
  if (router.currentRoute.value.name !== 'hmi-home') {
    void router.push('/hmi')
  }
}

function openFaults() {
  hmi.faultDrawerOpen = true
}

function openHistory() {
  session.dismissFailure()
  void router.push('/hmi/history')
}
</script>

<style scoped>
.backdrop {
  position: fixed;
  inset: 0;
  z-index: 56;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 28px 36px;
  background: rgba(15, 23, 42, 0.72);
  backdrop-filter: blur(8px);
  box-sizing: border-box;
}

:global([data-hmi-kiosk="1"]) .backdrop {
  background: rgba(15, 23, 42, 0.84);
  backdrop-filter: none;
}

.card {
  position: relative;
  overflow: hidden;
  width: 100%;
  max-width: 960px;
  padding: 30px 34px 28px;
  border-radius: 28px;
  background: var(--hmi-surface-1);
  border: 2px solid var(--hmi-danger);
  box-shadow: var(--hmi-chamfer), 0 28px 68px rgba(0, 0, 0, 0.36);
  display: flex;
  flex-direction: column;
  gap: 20px;
  box-sizing: border-box;
}

.top-band {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 7px;
  background: linear-gradient(90deg, var(--hmi-danger) 0%, #f97316 50%, var(--hmi-danger) 100%);
}

.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.head-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.kicker {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 14px;
  border-radius: 999px;
  background: var(--hmi-danger);
  color: #ffffff;
  font-size: 16px;
  font-weight: 800;
}

.code-badge {
  padding: 6px 14px;
  border-radius: 10px;
  background: var(--hmi-danger-soft);
  border: 1.5px solid var(--hmi-danger);
  color: var(--hmi-danger);
  font-size: 18px;
  font-weight: 800;
  letter-spacing: 0.04em;
}

.meta-chip {
  padding: 5px 12px;
  border-radius: 999px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
  font-size: 14px;
  font-weight: 700;
}

.meta-chip.muted {
  color: var(--hmi-muted);
}

.time {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 15px;
  font-weight: 600;
  color: var(--hmi-muted);
}

.title {
  margin: 0;
  font-size: 36px;
  font-weight: 800;
  line-height: 1.18;
  color: var(--hmi-text);
  letter-spacing: -0.015em;
}

.ctx-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.ctx-cell {
  padding: 14px 18px;
  border-radius: 16px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.ctx-cell.wide {
  grid-column: 1 / -1;
}

.ctx-lbl {
  font-size: 14px;
  font-weight: 600;
  color: var(--hmi-muted);
}

.ctx-val {
  font-size: 20px;
  font-weight: 700;
  color: var(--hmi-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ctx-val.detail {
  white-space: normal;
  word-break: break-word;
  font-size: 18px;
  color: var(--hmi-text-2);
}

.guide-box {
  padding: 18px 22px;
  border-radius: 18px;
  background: var(--hmi-warn-soft);
  border: 1.5px solid var(--hmi-warn);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.guide-head {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--hmi-warn);
  font-size: 16px;
  font-weight: 800;
}

.guide-text {
  margin: 0;
  font-size: 21px;
  font-weight: 700;
  line-height: 1.45;
  color: var(--hmi-text);
}

.actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 14px;
  margin-top: 4px;
}

.btn {
  min-height: 66px;
  padding: 0 24px;
  border-radius: 18px;
  font-size: 19px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  cursor: pointer;
  transition: transform 90ms ease, filter 120ms ease;
}

.btn:active {
  transform: scale(0.97);
}

.btn.secondary {
  border: 1px solid var(--hmi-line-strong);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  box-shadow: var(--hmi-chamfer);
}

.btn.primary {
  margin-left: auto;
  min-width: 260px;
  border: 0;
  background: var(--hmi-danger);
  color: #ffffff;
  box-shadow: 0 10px 24px rgba(220, 38, 38, 0.34);
}
</style>
