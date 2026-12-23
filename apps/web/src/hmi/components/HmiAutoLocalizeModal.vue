<template>
  <div
    v-if="hmi.autoLocalizeOpen"
    data-testid="hmi-auto-localize-modal"
    class="aloc-backdrop"
    :class="{ 'below-header': props.belowHeader }"
    role="dialog"
    aria-modal="true"
    aria-labelledby="hmi-aloc-title"
    @click.self="close"
  >
    <section class="aloc-card hmi-card">
      <header class="aloc-head">
        <div class="head-left">
          <span class="head-ico" :class="locSummary.tone">
            <HmiIcon name="radar" :size="24" />
          </span>
          <div>
            <h2 id="hmi-aloc-title">定位状态与一键自动定位</h2>
            <p class="head-sub">
              基于主激光（laser）轮廓比对当前底图，自动计算位姿并闭环验证
            </p>
          </div>
        </div>
        <button
          type="button"
          class="close-btn"
          data-testid="hmi-auto-loc-close"
          :disabled="busy"
          @click="close"
        >
          <HmiIcon name="close" :size="22" />
          <span>关闭</span>
        </button>
      </header>

      <div class="aloc-body">
        <!-- 定位状态卡片：正常仅简显「定位成功」，加载/初始化简显「定位中」，异常展开具体阶段与说明 -->
        <div
          class="status-box"
          :class="locSummary.tone"
          data-testid="hmi-auto-loc-status"
        >
          <div class="status-top">
            <span class="status-pill" :class="locSummary.tone">
              {{ locSummary.shortLabel }}
            </span>
            <span v-if="displayMapName" class="status-map hmi-mono">
              地图：{{ displayMapName }}
            </span>
          </div>
          <div
            v-if="locSummary.showDetail"
            class="status-detail"
            data-testid="hmi-auto-loc-anomaly-detail"
          >
            <div class="detail-stage">当前阶段：<strong>{{ locSummary.stageLabel }}</strong></div>
            <div v-if="locSummary.reason" class="detail-reason">{{ locSummary.reason }}</div>
            <div v-if="locSummary.suggestion" class="detail-tip">{{ locSummary.suggestion }}</div>
          </div>
        </div>

        <!-- 结果反馈条 -->
        <div
          v-if="feedback.text"
          class="feedback-bar"
          :class="feedback.tone"
          data-testid="hmi-auto-loc-feedback"
        >
          {{ feedback.text }}
        </div>

        <!-- 预览画布（当存在待确认候选时叠加底图 + 对齐主激光轮廓 + 车体位置） -->
        <div v-if="preview && activeCandidate" class="preview-block" data-testid="hmi-auto-loc-preview">
          <div class="preview-canvas-wrap">
            <canvas ref="previewCanvas" class="preview-canvas" width="680" height="300"></canvas>
            <div class="preview-legend">
              <span><i class="swatch map-sw"></i>底图障碍</span>
              <span><i class="swatch laser-sw"></i>对齐主激光</span>
              <span><i class="swatch robot-sw"></i>候选车位</span>
            </div>
          </div>

          <div class="cand-metrics hmi-num">
            <span>重合率 <strong>{{ Math.round(activeCandidate.inlierRatio * 100) }}%</strong></span>
            <span>平均误差 <strong>{{ activeCandidate.meanErrorMm }} mm</strong></span>
            <span>
              位姿 <strong>({{ activeCandidate.poseX }}, {{ activeCandidate.poseY }}, {{ activeCandidate.poseTh }}°)</strong>
            </span>
          </div>

          <div v-if="preview.candidates.length > 1" class="cand-tabs">
            <button
              v-for="(cand, idx) in preview.candidates"
              :key="idx"
              type="button"
              class="cand-btn"
              :class="{ active: idx === selectedIdx }"
              :data-testid="`hmi-auto-cand-${idx}`"
              :disabled="busy"
              @click="selectCandidate(idx)"
            >
              候选 #{{ idx + 1 }}（{{ Math.round(cand.score * 100) }}%）
            </button>
          </div>
        </div>
      </div>

      <footer class="aloc-foot">
        <template v-if="preview && activeCandidate">
          <button
            type="button"
            class="hmi-btn primary foot-btn"
            data-testid="hmi-auto-loc-confirm"
            :disabled="busy || !!blockReason"
            @click="onConfirm"
          >
            {{ busy ? '闭环验证中...' : '确认并闭环定位' }}
          </button>
          <button
            type="button"
            class="hmi-btn ghost foot-btn"
            :disabled="busy || !!blockReason"
            @click="onRun"
          >
            重新扫描
          </button>
        </template>
        <template v-else>
          <button
            type="button"
            class="hmi-btn primary foot-btn"
            data-testid="hmi-auto-loc-run"
            :disabled="busy || !!blockReason"
            @click="onRun"
          >
            {{ busy ? '主激光比对与闭环中...' : '一键自动定位' }}
          </button>
        </template>
        <span v-if="blockReason" class="block-hint">{{ blockReason }}</span>
      </footer>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import {
  confirmAutoLocalize,
  runAutoLocalize,
  type AutoLocalizeCandidate
} from '@/hmi/api/hmi'
import { useConsoleStore } from '@/stores/console'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { evaluateLocalizationStatus } from '@/utils/localization'
import { extractMapDirName } from '@/utils/telemetry'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const props = withDefaults(
  defineProps<{
    /** 非车载屏路由（如 PC/手机 /mapping）避开顶部软件急停栏，确保任何时候均可触发急停 */
    belowHeader?: boolean
  }>(),
  { belowHeader: false }
)

const hmi = useHmiStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const session = useSessionStore()

const busy = ref(false)
let opSeq = 0
let unmounted = false
const previewCanvas = ref<HTMLCanvasElement | null>(null)
const preview = ref<{
  sessionId: string
  mapName: string
  candidates: AutoLocalizeCandidate[]
} | null>(null)
const selectedIdx = ref(0)
const feedback = reactive<{ tone: 'ok' | 'warn' | 'danger'; text: string }>({ tone: 'ok', text: '' })

const activeCandidate = computed<AutoLocalizeCandidate | null>(() => {
  if (!preview.value) return null
  return preview.value.candidates[selectedIdx.value] || preview.value.candidates[0] || null
})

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

const displayMapName = computed(() => {
  if (robot.localizationMode === '3d') {
    return (
      locSummary.value.activeMapDir ||
      extractMapDirName(robot.mapName) ||
      locSummary.value.activeMapName
    )
  }
  return extractMapDirName(robot.mapName)
})

const blockReason = computed(() => {
  if (!robot.connected) return '车端离线，无法自动定位'
  if (!consoleStore.isKiosk && !session.iAmHolder) return '远程端需先点击右上角「现场解锁」再执行一键自动定位'
  if (session.flowStatus === 'running') return '任务流执行中，禁止自动定位'
  if (session.flowStatus === 'paused') return '任务流暂停中，禁止自动定位'
  if (!robot.routesKnown) return '暂时无法确认车端路线状态'
  const routes = robot.currentRoutes?.routes
  const modeLow = String(robot.mode || '').trim().toLowerCase()
  const velStill = Math.abs(robot.vel[0]) <= 10 && Math.abs(robot.vel[1]) <= 1 && Math.abs(robot.vel[2]) <= 10
  const activeModeIdle =
    routes === 'ActiveMode' &&
    (modeLow === 'idle' || modeLow === 'stop' || modeLow === 'stopped') &&
    velStill
  if (routes !== '' && routes !== 'TEMP_DEFAULT' && !activeModeIdle) return '车端正在执行路线，禁止自动定位'
  if (locSummary.value.blockAutoLocalizeReason) return locSummary.value.blockAutoLocalizeReason
  return ''
})

function close() {
  if (busy.value) return
  opSeq += 1
  preview.value = null
  selectedIdx.value = 0
  feedback.text = ''
  hmi.closeAutoLocalize()
}

function selectCandidate(idx: number) {
  selectedIdx.value = idx
  void nextTick(drawPreviewCanvas)
}

function drawPreviewCanvas() {
  const cv = previewCanvas.value
  const cand = activeCandidate.value
  if (!cv || !cand) return
  const ctx = cv.getContext('2d')
  if (!ctx) return

  const w = cv.width
  const h = cv.height
  const hasHmiTheme = typeof document !== 'undefined' && Boolean(document.documentElement.dataset.hmiTheme)
  const isDark = hasHmiTheme ? hmi.settings.theme === 'dark' : true

  const pts = cand.previewPoints || []
  // 计算以候选车体+激光轮廓为中心的视野包围盒（至少覆盖半径 8m）
  let minX = cand.poseX - 8000
  let maxX = cand.poseX + 8000
  let minY = cand.poseY - 6000
  let maxY = cand.poseY + 6000
  for (let i = 0; i + 1 < pts.length; i += 2) {
    minX = Math.min(minX, pts[i] - 1200)
    maxX = Math.max(maxX, pts[i] + 1200)
    minY = Math.min(minY, pts[i + 1] - 1200)
    maxY = Math.max(maxY, pts[i + 1] + 1200)
  }
  const spanX = Math.max(1000, maxX - minX)
  const spanY = Math.max(1000, maxY - minY)
  const pad = 20
  const scale = Math.min((w - pad * 2) / spanX, (h - pad * 2) / spanY)
  const cx = (minX + maxX) * 0.5
  const cy = (minY + maxY) * 0.5
  const toSx = (wx: number) => w * 0.5 + (wx - cx) * scale
  const toSy = (wy: number) => h * 0.5 - (wy - cy) * scale

  // 1. 使用 ImageData 像素缓冲直写背景与地图障碍点，避免 28 万点地图在无 GPU 屏上矢量路径爆内存卡顿
  const img = ctx.createImageData(w, h)
  const buf = img.data
  const bgR = isDark ? 0x0b : 0xf1
  const bgG = isDark ? 0x12 : 0xf5
  const bgB = isDark ? 0x20 : 0xf9
  for (let p = 0; p < buf.length; p += 4) {
    buf[p] = bgR
    buf[p + 1] = bgG
    buf[p + 2] = bgB
    buf[p + 3] = 0xff
  }
  const obs = robot.map?.data?.ObsPoints
  if (Array.isArray(obs)) {
    const obR = isDark ? 0x94 : 0x33
    const obG = isDark ? 0xa3 : 0x41
    const obB = isDark ? 0xb8 : 0x55
    for (const row of obs) {
      if (!Array.isArray(row) || row.length < 2) continue
      const ox = Number(row[0])
      if (ox < minX || ox > maxX) continue
      const px = Math.round(toSx(ox))
      if (px < 0 || px >= w) continue
      for (let i = 1; i < row.length; i++) {
        const oy = Number(row[i])
        if (oy < minY || oy > maxY) continue
        const py = Math.round(toSy(oy))
        if (py < 0 || py >= h) continue
        for (let dy = 0; dy <= 1; dy++) {
          const yy = py + dy
          if (yy >= h) continue
          for (let dx = 0; dx <= 1; dx++) {
            const xx = px + dx
            if (xx >= w) continue
            const idx = (yy * w + xx) * 4
            buf[idx] = obR
            buf[idx + 1] = obG
            buf[idx + 2] = obB
            buf[idx + 3] = 0xff
          }
        }
      }
    }
  }
  ctx.putImageData(img, 0, 0)

  // 2. 对齐后的主激光轮廓点
  ctx.fillStyle = isDark ? '#22d3ee' : '#0284c7'
  ctx.beginPath()
  for (let i = 0; i + 1 < pts.length; i += 2) {
    const sx = toSx(pts[i])
    const sy = toSy(pts[i + 1])
    ctx.rect(sx - 2, sy - 2, 4, 4)
  }
  ctx.fill()

  // 3. 候选车体中心与车头朝向
  const rx = toSx(cand.poseX)
  const ry = toSy(cand.poseY)
  const rad = (cand.poseTh * Math.PI) / 180
  ctx.strokeStyle = '#22c55e'
  ctx.fillStyle = 'rgba(34, 197, 94, 0.25)'
  ctx.lineWidth = 2.5
  ctx.beginPath()
  ctx.arc(rx, ry, 11, 0, Math.PI * 2)
  ctx.fill()
  ctx.stroke()
  ctx.beginPath()
  ctx.moveTo(rx, ry)
  ctx.lineTo(rx + Math.cos(rad) * 26, ry - Math.sin(rad) * 26)
  ctx.stroke()
}

async function onRun() {
  if (busy.value || blockReason.value) return
  const seq = ++opSeq
  const startMap = robot.mapName
  busy.value = true
  feedback.text = ''
  try {
    const res = await runAutoLocalize('auto')
    if (unmounted || !hmi.autoLocalizeOpen || seq !== opSeq || (startMap && robot.mapName && robot.mapName !== startMap)) {
      return
    }
    if (res.verification?.localizationState) {
      robot.recordLocalizationState(res.verification.localizationState)
    }
    if (res.status === 'succeeded') {
      preview.value = null
      feedback.tone = 'ok'
      feedback.text = res.message || '自动定位成功'
    } else if (res.status === 'needs_confirm' && res.candidates?.length && res.sessionId) {
      preview.value = {
        sessionId: res.sessionId,
        mapName: res.mapName || robot.mapName,
        candidates: res.candidates
      }
      selectedIdx.value = 0
      feedback.tone = 'warn'
      feedback.text = res.message || res.decisionReason || '存在对称歧义或置信度偏低，请核对主激光轮廓后确认'
      await nextTick()
      drawPreviewCanvas()
    } else {
      preview.value = null
      feedback.tone = 'danger'
      feedback.text = res.message || '未找到匹配的主激光轮廓，请在后台地图手动重定位'
    }
  } catch (e: any) {
    if (!unmounted && hmi.autoLocalizeOpen && seq === opSeq) {
      const msg = e?.response?.data?.message || e?.response?.data?.error || e?.message || '自动定位请求失败'
      feedback.tone = 'danger'
      feedback.text = String(msg)
    }
  } finally {
    if (seq === opSeq) busy.value = false
  }
}

async function onConfirm() {
  const prev = preview.value
  if (!prev || busy.value || blockReason.value) return
  const seq = ++opSeq
  busy.value = true
  try {
    const res = await confirmAutoLocalize(prev.sessionId, selectedIdx.value)
    if (unmounted || !hmi.autoLocalizeOpen || seq !== opSeq) return
    if (res.verification?.localizationState) {
      robot.recordLocalizationState(res.verification.localizationState)
    }
    if (res.status === 'succeeded') {
      preview.value = null
      feedback.tone = 'ok'
      feedback.text = res.message || '自动定位成功'
    } else {
      feedback.tone = 'warn'
      feedback.text = res.message || '重定位后未能确认收敛，请切换候选或手动重定位'
    }
  } catch (e: any) {
    if (!unmounted && hmi.autoLocalizeOpen && seq === opSeq) {
      const code = e?.response?.data?.error
      if (code === 'session_expired' || code === 'map_changed' || code === 'pose_stale_rescan_required') {
        preview.value = null
      }
      const msg = e?.response?.data?.message || code || e?.message || '确认下发失败'
      feedback.tone = 'danger'
      feedback.text = String(msg)
    }
  } finally {
    if (seq === opSeq) busy.value = false
  }
}

watch(
  () => [robot.mapVersion, hmi.settings.theme] as const,
  () => {
    if (hmi.autoLocalizeOpen && preview.value && activeCandidate.value) {
      void nextTick(drawPreviewCanvas)
    }
  }
)

watch(
  () => robot.mapName,
  (nextName, prevName) => {
    if (nextName && prevName && nextName !== prevName && preview.value) {
      opSeq += 1
      preview.value = null
      selectedIdx.value = 0
    }
  }
)

watch(
  () => hmi.autoLocalizeOpen,
  async (open) => {
    if (!open) {
      opSeq += 1
      busy.value = false
      return
    }
    feedback.text = ''
    preview.value = null
    selectedIdx.value = 0
    if (!robot.map?.data && robot.connected) {
      void robot.refreshMap(robot.mapName || undefined)
    }
    if (hmi.autoLocalizeAutoStart && !blockReason.value) {
      await nextTick()
      void onRun()
    }
  }
)

onBeforeUnmount(() => {
  unmounted = true
  opSeq += 1
  if (hmi.autoLocalizeOpen) hmi.closeAutoLocalize()
})
</script>

<style scoped>
.aloc-backdrop {
  position: fixed;
  inset: 0;
  z-index: 57;
  background: rgba(15, 23, 42, 0.58);
  display: grid;
  place-items: center;
  padding: 20px;
}

.aloc-backdrop.below-header {
  top: 56px;
}

.aloc-card {
  width: min(760px, 94vw);
  max-height: 100%;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 20px 22px;
  border-radius: 22px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-shadow);
  overflow: hidden;
}

.aloc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.head-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.head-ico {
  width: 44px;
  height: 44px;
  border-radius: 14px;
  display: grid;
  place-items: center;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
}
.head-ico.ok { background: var(--hmi-ok-soft); color: var(--hmi-ok); }
.head-ico.warn { background: var(--hmi-warn-soft); color: var(--hmi-warn); }
.head-ico.danger { background: var(--hmi-danger-soft); color: var(--hmi-danger); }

.aloc-head h2 {
  margin: 0;
  font-size: 20px;
  color: var(--hmi-text);
}

.head-sub {
  margin: 3px 0 0;
  font-size: 13px;
  color: var(--hmi-muted);
}

.close-btn {
  min-height: 46px;
  padding: 0 14px;
  border-radius: 12px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 15px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.aloc-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow-y: auto;
  min-height: 0;
}

.status-box {
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.status-box.warn { border-color: var(--hmi-warn); background: var(--hmi-warn-soft); }
.status-box.danger { border-color: var(--hmi-danger); background: var(--hmi-danger-soft); }

.status-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.status-pill {
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 15px;
  font-weight: 800;
  background: var(--hmi-surface-1);
  color: var(--hmi-text);
}
.status-pill.ok { background: var(--hmi-ok-soft); color: var(--hmi-ok); }
.status-pill.warn { background: var(--hmi-warn); color: #18181b; }
.status-pill.danger { background: var(--hmi-danger); color: #ffffff; }

.status-map {
  font-size: 13px;
  color: var(--hmi-muted);
}

.status-detail {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 14px;
  color: var(--hmi-text);
  line-height: 1.4;
}

.detail-tip {
  font-size: 13px;
  color: var(--hmi-muted);
}

.feedback-bar {
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 14px;
  font-weight: 700;
  line-height: 1.4;
}
.feedback-bar.ok { background: var(--hmi-ok-soft); color: var(--hmi-ok); border: 1px solid var(--hmi-ok); }
.feedback-bar.warn { background: var(--hmi-warn-soft); color: var(--hmi-warn); border: 1px solid var(--hmi-warn); }
.feedback-bar.danger { background: var(--hmi-danger-soft); color: var(--hmi-danger); border: 1px solid var(--hmi-danger); }

.preview-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.preview-canvas-wrap {
  position: relative;
  border-radius: 14px;
  overflow: hidden;
  border: 1px solid var(--hmi-line);
}

.preview-canvas {
  display: block;
  width: 100%;
  height: auto;
  max-height: 290px;
}

.preview-legend {
  position: absolute;
  left: 10px;
  bottom: 8px;
  display: flex;
  gap: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(15, 23, 42, 0.78);
  color: #e2e8f0;
  font-size: 12px;
}

.swatch {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
  margin-right: 5px;
  vertical-align: middle;
}
.map-sw { background: #94a3b8; }
.laser-sw { background: #22d3ee; }
.robot-sw { background: #22c55e; border-radius: 50%; }

.cand-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 14px;
  color: var(--hmi-muted);
}
.cand-metrics strong {
  color: var(--hmi-text);
}

.cand-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.cand-btn {
  min-height: 44px;
  padding: 0 14px;
  border-radius: 12px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}
.cand-btn.active {
  border-color: var(--hmi-accent);
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
}

.aloc-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 4px;
}

.foot-btn {
  min-height: 50px;
  padding: 0 22px;
  font-size: 16px;
}

.block-hint {
  font-size: 13px;
  color: var(--hmi-warn);
  font-weight: 600;
}
</style>
