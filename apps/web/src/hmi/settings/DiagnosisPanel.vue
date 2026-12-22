<template>
  <div class="panel">
    <div class="cards">
      <div class="card hmi-card">
        <span class="lbl">核心自检</span>
        <div class="chips">
          <span class="chip" :class="check.core?.ok ? 'ok' : 'danger'">core {{ check.core?.ok ? '正常' : '失败' }}</span>
          <span class="chip" :class="check.jarvis?.ok ? 'ok' : 'danger'">车端 {{ check.jarvis?.ok ? '正常' : '失败' }}</span>
          <span v-if="check.rosbridge?.detail" class="chip muted">{{ check.rosbridge.detail }}</span>
        </div>
      </div>

      <div class="card hmi-card">
        <span class="lbl">实时车况</span>
        <p class="val hmi-num">
          {{ robot.connected ? '在线' : robot.directOnline ? '主控启动中' : '离线' }} · 电量 {{ robot.effectiveBattery ?? '-' }}% · 告警 {{ robot.alarm }} · 叉高 {{ robot.forkInfo?.fork_height ?? '-' }}
        </p>
      </div>

      <div class="card hmi-card">
        <span class="lbl">建图服务</span>
        <p class="val">{{ mapping }}</p>
      </div>

      <div class="card hmi-card">
        <span class="lbl">语音模型</span>
        <p class="val">{{ models }}</p>
      </div>

      <div v-if="robot.effectiveDriverStatus" data-testid="hmi-diag-driver" class="card hmi-card">
        <span class="lbl">底层驱动状态{{ robot.usingDirectFallback ? '（ROS 直连）' : '' }}</span>
        <div class="chips">
          <span class="chip hmi-mono" :class="driverErr ? 'danger' : 'ok'">{{ driverErrorHex }}</span>
          <span class="val">{{ robot.effectiveDriverStatus.systemStatus || '-' }}</span>
        </div>
      </div>
    </div>

    <section data-testid="hmi-diag-faults" class="log-box hmi-panel">
      <div class="log-head">
        <h3>车端当前故障与任务异常</h3>
        <div class="head-right">
          <span class="hmi-num">{{ activeFaults.length }} 项活跃{{ taskError ? ' · 1 项未复位' : '' }}</span>
          <button type="button" class="drawer-btn" @click="hmi.faultDrawerOpen = true">故障抽屉</button>
        </div>
      </div>
      <div v-if="activeFaults.length || taskError || session.lastFlowFailure" class="fault-list">
        <div v-for="item in activeFaults" :key="`${item.source}-${item.code}`" class="fault-row">
          <span class="f-code hmi-mono">{{ item.code }}</span>
          <div class="f-body">
            <strong>{{ item.title }} <small>({{ sourceLabel(item.source) }})</small></strong>
            <span class="f-sug">{{ item.suggestion }}</span>
          </div>
        </div>
        <div v-if="taskError" class="fault-row warn">
          <span class="f-code warn hmi-mono">{{ taskError.code }}</span>
          <div class="f-body">
            <strong>{{ taskError.title }} <small>(车端任务错 · 未复位)</small></strong>
            <span class="f-sug">{{ taskError.suggestion }}</span>
          </div>
        </div>
        <div v-if="session.lastFlowFailure" class="fault-row warn">
          <span class="f-code hmi-mono">{{ session.lastFlowFailure.code }}</span>
          <div class="f-body">
            <strong>
              最近任务失败：{{ session.lastFlowFailure.title }}
              <small v-if="session.lastFlowFailure.flowName">
                ({{ session.lastFlowFailure.flowName }}<template v-if="session.lastFlowFailure.nodeLabel"> · {{ session.lastFlowFailure.nodeLabel }}</template>)
              </small>
            </strong>
            <span class="f-sug">{{ session.lastFlowFailure.suggestion }}</span>
          </div>
        </div>
      </div>
      <p v-else class="log-empty">当前无车端错误码或活跃故障</p>
    </section>

    <section class="log-box hmi-panel">
      <div class="log-head">
        <h3>最近事件（只读）</h3>
        <span class="hmi-num">{{ recent.length }} 条</span>
      </div>
      <ul v-if="recent.length" class="log-list hmi-mono">
        <li v-for="entry in recent" :key="entry.id">
          <span class="cat" :class="entry.cat === 'GUARD' ? 'warn' : 'accent'">{{ entry.cat }}</span>
          <span class="msg">{{ entry.msg }}</span>
        </li>
      </ul>
      <p v-else class="log-empty">暂无门控或连接异常记录</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { getSelfCheck, type SelfCheck } from '@/api/console'
import { getVoiceProviders } from '@/api/http'
import { mappingStatus } from '@/api/mapping'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import { formatDriverErrorHex, resolveTaskError, resolveVehicleFault, sortResolvedFaults, sourceLabel } from '@/utils/faults'

const hmi = useHmiStore()
const robot = useRobotStore()
const session = useSessionStore()
const trace = useTraceStore()
const check = ref<Partial<SelfCheck>>({})
const mapping = ref('读取中')
const models = ref('-')
const recent = computed(() => trace.entries.filter((entry) => entry.cat === 'GUARD' || entry.cat === 'LINK').slice(-50).reverse())
const activeFaults = computed(() =>
  sortResolvedFaults(robot.effectiveActiveFaults.map((f) => resolveVehicleFault(f, hmi.faultCatalog)))
)
const taskError = computed(() =>
  robot.connected && robot.faults.taskError ? resolveTaskError(robot.faults.taskError, hmi.faultCatalog) : null
)
const driverErr = computed(() => (robot.effectiveDriverStatus?.systemErrorCode ?? 0) !== 0)
const driverErrorHex = computed(() =>
  robot.effectiveDriverStatus ? formatDriverErrorHex(robot.effectiveDriverStatus.systemErrorCode) : '0x0000'
)

onMounted(async () => {
  try {
    check.value = await getSelfCheck()
  } catch {
    check.value = {}
  }
  try {
    const status = await mappingStatus()
    mapping.value = status.activeTaskId ? `建图中 ${status.activeTaskId}` : '空闲'
  } catch {
    mapping.value = '不可用'
  }
  try {
    const providers = await getVoiceProviders()
    models.value = `识别 ${providers.asr?.selected || '-'} · 合成 ${providers.tts?.selected || '-'} · 理解 ${providers.llm?.selected || '-'}`
  } catch {
    models.value = '读取失败'
  }
})
</script>

<style scoped>
.panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.cards {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.card {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.lbl {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.val {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  line-height: 1.45;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.chip {
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
}

.chip.ok { background: var(--hmi-ok-soft); color: var(--hmi-ok); }
.chip.danger { background: var(--hmi-danger-soft); color: var(--hmi-danger); }
.chip.muted { background: var(--hmi-surface-inset); color: var(--hmi-muted); }

.log-box {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.log-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--hmi-muted);
  font-size: 14px;
  font-weight: 700;
}

.log-head h3 {
  margin: 0;
  font-size: 18px;
  color: var(--hmi-text);
}

.log-list {
  list-style: none;
  margin: 0;
  padding: 12px;
  border-radius: 14px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  max-height: 240px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 14px;
}

.log-list li {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.cat {
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 800;
  flex-shrink: 0;
}

.cat.warn { background: var(--hmi-warn-soft); color: var(--hmi-warn); }
.cat.accent { background: var(--hmi-accent-soft); color: var(--hmi-accent); }

.msg {
  color: var(--hmi-text-2);
  word-break: break-all;
}

.log-empty {
  margin: 0;
  padding: 20px;
  text-align: center;
  color: var(--hmi-muted);
  border-radius: 14px;
  background: var(--hmi-surface-inset);
}

.head-right {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.drawer-btn {
  min-height: 40px;
  padding: 0 14px;
  border-radius: 10px;
  border: 1px solid var(--hmi-accent-border);
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}

.fault-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.fault-row {
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.f-code {
  padding: 4px 10px;
  border-radius: 8px;
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
  font-size: 13px;
  font-weight: 800;
  flex-shrink: 0;
}

.f-code.warn {
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

.f-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.f-body strong {
  font-size: 16px;
  color: var(--hmi-text);
}

.f-body small {
  font-weight: 600;
  color: var(--hmi-muted);
}

.f-sug {
  font-size: 14px;
  color: var(--hmi-text-2);
  line-height: 1.4;
}
</style>
