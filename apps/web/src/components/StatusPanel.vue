<template>
  <div class="status-panel">
    <section>
      <div class="group">SYSTEM · 运行状态</div>
      <div class="kv-grid">
        <span>设备名称</span><b>{{ store.name || '-' }}</b>
        <span>IP 地址</span><b>{{ store.ip || '-' }}</b>
        <span>车型</span><b>{{ store.robotType || '-' }}</b>
        <span>地图</span><b :title="store.mapName || '-'">{{ mapDisplayLabel }}</b>
        <span>定位状态</span>
        <b data-testid="status-localization" :class="locToneClass" class="span-3">
          {{ locSummary.shortLabel }}
        </b>
        <div
          v-if="locSummary.showDetail"
          data-testid="status-localization-detail"
          class="loc-detail-box"
          :class="locSummary.tone"
        >
          <div class="loc-detail-head">
            <strong>{{ locSummary.stageLabel }}</strong>
            <span v-if="locDetailMapLabel" class="loc-detail-map">{{ locDetailMapLabel }}</span>
          </div>
          <div v-if="locSummary.reason" class="loc-detail-reason">{{ locSummary.reason }}</div>
          <div v-if="locSummary.suggestion" class="loc-detail-tip">{{ locSummary.suggestion }}</div>
        </div>
        <span>模式/状态</span><b>{{ statusText }}</b>
        <span>手自动</span><b data-testid="status-auto-mode" :class="autoModeClass">{{ autoModeLabel }}</b>
        <span>告警</span><b :class="{ bad: alarmBad }" class="span-3">{{ alarmText }}</b>
        <template v-if="store.effectiveDriverStatus">
          <span>{{ store.usingDirectFallback ? '底层(直连)' : '底层状态' }}</span><b :class="{ bad: driverErr }" class="span-3">{{ store.effectiveDriverStatus.systemStatus || '-' }}</b>
          <span>系统错误码</span><b :class="{ bad: driverErr }" class="span-3">{{ driverErrorHex }}</b>
        </template>
        <template v-if="faultSummary">
          <span>错误码</span><b class="bad span-3">{{ faultSummary }}</b>
        </template>
      </div>
    </section>
    <section>
      <div class="group">TELEMETRY · 实时数据</div>
      <div class="kv-grid">
        <span>电量</span><b>{{ store.effectiveBattery == null ? '-' : `${store.effectiveBattery}%` }}</b>
        <span>定位分</span><b>{{ store.score }}</b>
        <span>充电</span><b>{{ store.charging ? '是' : '否' }}</b>
        <span>电机</span><b>{{ store.motor ? '使能' : '断开' }}</b>
        <span>X (mm)</span><b>{{ store.pose[0].toFixed(0) }}</b>
        <span>Y (mm)</span><b>{{ store.pose[1].toFixed(0) }}</b>
        <span>θ (°)</span><b>{{ store.pose[2].toFixed(1) }}</b>
        <span>V (mm/s)</span><b>{{ store.vel[0].toFixed(0) }}</b>
        <span>W</span><b>{{ store.vel[1].toFixed(1) }}</b>
        <span>安全模式</span><b>{{ store.safe ? '开' : '关' }}</b>
      </div>
    </section>
    <section v-if="hasFork">
      <div class="group">FORK · 叉车信息</div>
      <div class="kv-grid">
        <span>叉高 (mm)</span><b>{{ store.forkInfo.fork_height ?? '-' }}</b>
        <span>最高 (mm)</span><b>{{ store.forkInfo.fork_up ?? '-' }}</b>
        <span>载货状态</span><b data-testid="status-fork-load" :class="{ accent: forkLoaded === true }">{{ forkLoadLabel }}</b>
        <span>托盘挡板</span><b data-testid="status-fork-baffle" :class="{ accent: baffleTriggered }">{{ baffleLabel }}</b>
        <span>挡板使能</span><b>{{ store.forkInfo.flap ? '启用' : '关闭' }}</b>
        <span>控制权</span><b>{{ store.forkInfo.ctrl_flag ? '有' : '无' }}</b>
      </div>
    </section>
    <section>
      <div class="group">IO</div>
      <div class="io-row">
        <span class="io-label">输入</span>
        <span v-for="(bit, i) in store.io.input" :key="'in' + i" class="io-bit" :class="{ on: bit }">{{ i }}</span>
      </div>
      <div class="io-row">
        <span class="io-label">输出</span>
        <span v-for="(bit, i) in store.io.output" :key="'out' + i" class="io-bit" :class="{ on: bit }">{{ i }}</span>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRobotStore } from '@/stores/robot'
import { formatDriverErrorHex } from '@/utils/faults'
import { evaluateLocalizationStatus } from '@/utils/localization'
import { extractMapDirName } from '@/utils/telemetry'
import { stuckAlarmLabel } from '@/utils/truckState'

const store = useRobotStore()
const locSummary = computed(() =>
  evaluateLocalizationStatus({
    connected: store.connected,
    localizationMode: store.localizationMode,
    localizationState: store.localizationState,
    lastSuccessAtMs: store.lastLocStateSuccessAtMs,
    score: store.score,
    alarm: store.alarm
  })
)
const mapDisplayLabel = computed(() => {
  if (store.localizationMode === '3d') {
    return (
      locSummary.value.activeMapDir ||
      extractMapDirName(store.mapName) ||
      locSummary.value.activeMapName ||
      '-'
    )
  }
  return extractMapDirName(store.mapName) || '-'
})
const locDetailMapLabel = computed(() => {
  if (store.localizationMode !== '3d') return ''
  return (
    locSummary.value.activeMapDir ||
    extractMapDirName(store.mapName) ||
    locSummary.value.activeMapName
  )
})
const locToneClass = computed(() => {
  if (locSummary.value.tone === 'ok') return 'ok'
  if (locSummary.value.tone === 'warn') return 'warn'
  if (locSummary.value.tone === 'danger') return 'bad'
  return ''
})
const hasFork = computed(() => store.forkInfo && Object.keys(store.forkInfo).length > 0)
const forkLoaded = computed<boolean | null>(() =>
  typeof store.forkInfo?.loaded === 'boolean' ? store.forkInfo.loaded : null
)
const forkLoadLabel = computed(() => {
  if (forkLoaded.value === true) return '满载'
  if (forkLoaded.value === false) return '空载'
  return '-'
})
const palletLeft = computed<boolean | null>(() =>
  typeof store.forkInfo?.pallet_left === 'boolean' ? store.forkInfo.pallet_left : null
)
const palletRight = computed<boolean | null>(() =>
  typeof store.forkInfo?.pallet_right === 'boolean' ? store.forkInfo.pallet_right : null
)
const baffleTriggered = computed(() => palletLeft.value === true || palletRight.value === true)
const baffleLabel = computed(() => {
  if (palletLeft.value === null && palletRight.value === null) return '-'
  if (palletLeft.value && palletRight.value) return '左右触发'
  if (palletLeft.value) return '仅左触发'
  if (palletRight.value) return '仅右触发'
  return '未触发'
})
const statusText = computed(() => {
  if (store.connected) return store.status || '-'
  if (store.directOnline) return '主控启动中（驱动直连）'
  return store.status || '离线'
})
const autoModeLabel = computed(() => {
  if (store.autoMode === true) return '自动模式'
  if (store.autoMode === false) return '手动模式'
  return '-'
})
const autoModeClass = computed(() => {
  if (store.autoMode === false) return 'warn'
  if (store.autoMode === true) return 'ok'
  return ''
})
const driverErr = computed(() => (store.effectiveDriverStatus?.systemErrorCode ?? 0) !== 0)
const driverErrorHex = computed(() =>
  store.effectiveDriverStatus ? formatDriverErrorHex(store.effectiveDriverStatus.systemErrorCode) : '0x0000'
)
const faultSummary = computed(() => {
  const codes = store.effectiveActiveFaults.map((f) => f.code)
  if (store.connected && store.faults.taskError) codes.push(`${store.faults.taskError.code}(任务)`)
  return codes.join(', ')
})
const alarmBad = computed(() => (!!store.alarm && store.alarm !== 'normal') || driverErr.value || Boolean(faultSummary.value))
const alarmText = computed(() => {
  switch (store.alarm) {
    case 'estop':
      return '急停'
    case 'lost':
      return '定位丢失'
    case 'stuck':
      return stuckAlarmLabel(store.truckState)
    case 'normal':
      return '正常'
    default:
      return store.alarm || '正常'
  }
})
</script>

<style scoped>
.status-panel { display: flex; flex-direction: column; gap: 10px; }
.group {
  font-family: var(--hud-mono);
  font-size: 11px;
  letter-spacing: 0.08em;
  color: var(--hud-accent);
  margin-bottom: 4px;
}
.kv-grid {
  display: grid;
  grid-template-columns: 72px 1fr 72px 1fr;
  gap: 3px 8px;
  font-size: 12px;
}
.kv-grid span { color: var(--hud-muted); }
.kv-grid b { font-family: var(--hud-mono); font-weight: 600; color: var(--hud-text); }
.kv-grid b.accent { color: var(--hud-accent); }
.kv-grid b.ok { color: var(--hud-done); }
.kv-grid b.warn { color: var(--hud-warn); }
.kv-grid b.bad { color: var(--hud-danger); }
.kv-grid b.span-3 { grid-column: 2 / -1; word-break: break-word; }
.loc-detail-box {
  grid-column: 1 / -1;
  padding: 6px 8px;
  border-radius: 4px;
  border: 1px solid rgba(251, 191, 36, 0.45);
  background: rgba(251, 191, 36, 0.09);
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 11px;
  line-height: 1.35;
}
.loc-detail-box.danger {
  border-color: rgba(248, 113, 113, 0.55);
  background: rgba(248, 113, 113, 0.11);
}
.loc-detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.loc-detail-head strong {
  color: #fbbf24;
  font-weight: 700;
}
.loc-detail-box.danger .loc-detail-head strong {
  color: var(--hud-danger);
}
.loc-detail-map {
  font-family: var(--hud-mono);
  color: var(--hud-muted);
  font-size: 10px;
}
.loc-detail-reason {
  color: var(--hud-text);
  word-break: break-word;
}
.loc-detail-tip {
  color: var(--hud-muted);
}
.io-row { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; margin-bottom: 4px; }
.io-label { width: 36px; color: var(--hud-muted); font-size: 12px; }
.io-bit {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  font-size: 10px;
  border: 1px solid var(--hud-line);
  color: var(--hud-muted);
}
.io-bit.on { background: var(--hud-accent); color: #06100a; border-color: var(--hud-accent); }
</style>
