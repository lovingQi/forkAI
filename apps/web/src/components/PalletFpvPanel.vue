<template>
  <section
    class="fpv-panel"
    :class="{ expanded }"
    data-testid="pallet-fpv-panel"
    aria-label="栈板识别第一视角"
  >
    <header class="fpv-head">
      <div class="fpv-title">
        <span class="fpv-dot" :class="{ live: hasLiveFrame, mock: frameMeta.mock }" />
        <strong>栈板识别 · 第一视角</strong>
        <span v-if="frameMeta.mock" class="fpv-badge mock">模拟</span>
        <span v-else-if="status.backend === 'ros'" class="fpv-badge ros">ROS</span>
      </div>
      <div class="fpv-controls">
        <div class="mode-seg" role="group" aria-label="相机视图模式">
          <button
            type="button"
            class="seg-btn"
            :class="{ on: viewMode === 'rgb' }"
            data-testid="fpv-mode-rgb"
            @click="switchMode('rgb')"
          >
            RGB
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ on: viewMode === 'depth' }"
            data-testid="fpv-mode-depth"
            @click="switchMode('depth')"
          >
            深度
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ on: viewMode === 'detect' }"
            data-testid="fpv-mode-detect"
            title="pallet_process_node 带红框的 YOLO 检测调试图（任务中实时刷新，任务后保留末帧）"
            @click="switchMode('detect')"
          >
            检测
          </button>
        </div>
        <button
          type="button"
          class="fpv-btn"
          :class="{ on: showGuides && !!fpvGuides }"
          data-testid="fpv-toggle-guides"
          :disabled="!fpvGuides"
          :title="guidesButtonTitle"
          @click="showGuides = !showGuides"
        >
          引导线
        </button>
        <button
          type="button"
          class="fpv-btn"
          :class="{ on: status.previewEnabled }"
          data-testid="fpv-toggle-enable"
          :disabled="toggling || !!enableBlockReason"
          :title="enableBlockReason || (status.previewEnabled ? '关闭临时相机预览' : '空闲时临时调用相机开关预览画面')"
          @click="onToggleEnable"
        >
          {{ toggling ? '切换中...' : status.previewEnabled ? '关闭预览' : '开启预览' }}
        </button>
        <button
          type="button"
          class="fpv-btn icon"
          :title="expanded ? '缩小' : '放大'"
          @click="expanded = !expanded"
        >
          {{ expanded ? '缩' : '扩' }}
        </button>
        <button
          type="button"
          class="fpv-btn icon"
          data-testid="fpv-close"
          title="关闭第一视角"
          @click="emit('close')"
        >
          ×
        </button>
      </div>
    </header>

    <div class="fpv-stage" :style="{ aspectRatio: mediaAspect }">
      <div v-if="frameUrl" class="fpv-media" :style="{ aspectRatio: mediaAspect }">
        <img
          :src="frameUrl"
          alt="栈板相机实时画面"
          class="fpv-img"
          data-testid="fpv-frame-img"
        />
        <!-- 按相机标定内外参 3D 投影的双插齿轨迹、中轴线、灭点与距离标尺 -->
        <svg
          v-if="showGuides && fpvGuides"
          class="fpv-reticle"
          :viewBox="`0 0 ${fpvGuides.width} ${fpvGuides.height}`"
          preserveAspectRatio="none"
          data-testid="fpv-calibrated-guides"
          aria-hidden="true"
        >
          <line
            :x1="fpvGuides.centerLine.p1.x"
            :y1="fpvGuides.centerLine.p1.y"
            :x2="fpvGuides.centerLine.p2.x"
            :y2="fpvGuides.centerLine.p2.y"
            class="ret-axis"
          />
          <line
            :x1="fpvGuides.leftForkLine.p1.x"
            :y1="fpvGuides.leftForkLine.p1.y"
            :x2="fpvGuides.leftForkLine.p2.x"
            :y2="fpvGuides.leftForkLine.p2.y"
            class="ret-guide"
          />
          <line
            :x1="fpvGuides.rightForkLine.p1.x"
            :y1="fpvGuides.rightForkLine.p1.y"
            :x2="fpvGuides.rightForkLine.p2.x"
            :y2="fpvGuides.rightForkLine.p2.y"
            class="ret-guide"
          />
          <g v-for="tk in fpvGuides.distanceTicks" :key="tk.distMm">
            <line :x1="tk.p1.x" :y1="tk.p1.y" :x2="tk.p2.x" :y2="tk.p2.y" class="ret-tick" />
            <text :x="tk.p2.x + 6" :y="tk.p2.y + 4" class="ret-tick-label">{{ tk.label }}</text>
          </g>
          <g v-if="fpvGuides.vanishingPoint" class="ret-vp">
            <line
              :x1="fpvGuides.vanishingPoint.x - 16"
              :y1="fpvGuides.vanishingPoint.y"
              :x2="fpvGuides.vanishingPoint.x + 16"
              :y2="fpvGuides.vanishingPoint.y"
              class="ret-vp-cross"
            />
            <line
              :x1="fpvGuides.vanishingPoint.x"
              :y1="fpvGuides.vanishingPoint.y - 16"
              :x2="fpvGuides.vanishingPoint.x"
              :y2="fpvGuides.vanishingPoint.y + 16"
              class="ret-vp-cross"
            />
            <circle :cx="fpvGuides.vanishingPoint.x" :cy="fpvGuides.vanishingPoint.y" r="6" class="ret-center" />
          </g>
        </svg>
      </div>
      <div v-else class="fpv-empty" data-testid="fpv-empty-state">
        <p class="empty-main">{{ emptyHeadline }}</p>
        <p class="empty-sub">{{ emptyDetail }}</p>
        <button
          v-if="viewMode !== 'detect' && !livePalletTaskActive && !status.previewEnabled && !enableBlockReason"
          type="button"
          class="fpv-btn primary"
          :disabled="toggling"
          @click="onToggleEnable"
        >
          临时开启相机预览
        </button>
      </div>

      <!-- 左上角流信息 -->
      <div class="fpv-hud-tl">
        <span>{{ viewMode === 'detect' ? 'YOLO检测' : viewMode === 'depth' ? 'DEPTH' : 'RGB' }}</span>
        <span v-if="viewMode === 'detect' && detectFrameTag" class="hud-tag">{{ detectFrameTag }}</span>
        <span v-if="frameMeta.width">{{ frameMeta.width }}×{{ frameMeta.height }}</span>
        <span v-if="frameMeta.fps > 0">{{ frameMeta.fps.toFixed(1) }} FPS</span>
      </div>

      <!-- 右上角识别阶段 -->
      <div v-if="pallet" class="fpv-hud-tr" :class="{ active: pallet.active }">
        {{ stageText }}
      </div>
    </div>

    <!-- 底部同步观测与控制偏差读数条 -->
    <footer class="fpv-foot">
      <template v-if="pallet">
        <div class="foot-row">
          <span class="k">局部观测</span>
          <span class="v" v-if="pallet.rawLocal">
            X {{ Math.round(pallet.rawLocal.x) }} · Y {{ Math.round(pallet.rawLocal.y) }} mm · θ {{ pallet.rawLocal.th.toFixed(1) }}°
          </span>
          <span class="v muted" v-else>等待有效帧（{{ pallet.sampleCount }}/{{ pallet.needFrames }}）</span>
        </div>
        <div class="foot-row" v-if="alignment">
          <span class="k">中轴偏差</span>
          <span class="v">
            横偏 <strong :class="Math.abs(alignment.lateralMm) > 80 ? 'warn' : 'ok'">{{ signed(alignment.lateralMm, 0) }} mm</strong>
            · 航偏 <strong :class="Math.abs(alignment.headingDeg) > 7 ? 'warn' : 'ok'">{{ signed(alignment.headingDeg, 1) }}°</strong>
            · 距前沿 {{ Math.round(alignment.longitudinalMm) }} mm
          </span>
        </div>
        <div class="foot-row" v-if="pallet.timeSync" data-testid="fpv-time-sync-readout">
          <span class="k">时间同步</span>
          <span class="v">
            位姿时差 <strong :class="timeSyncSeverity(pallet.timeSync)">{{ formatSignedMs(pallet.timeSync.poseDiffMs) }}</strong>
            · 峰值 {{ pallet.timeSync.maxAbsPoseDiffMs }} ms
            · 延迟 {{ pallet.timeSync.camAgeMs }} ms
            <template v-if="pallet.timeSync.syncRejectCount > 0">
              · <strong class="bad">超限拒帧 {{ pallet.timeSync.syncRejectCount }}</strong>
            </template>
          </span>
        </div>
      </template>
      <div v-else class="foot-row">
        <span class="k">话题</span>
        <span class="v muted">{{ status.topic || '/vzense_camera_node/rgb/image_raw' }}</span>
      </div>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { config } from '@/config'
import { getPairToken } from '@/api/http'
import { consoleErrorMessage, getPalletCameraStatus, setPalletCameraEnable, type PalletCameraStatus } from '@/api/console'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { buildFpvForkGuides, computePalletAlignment, formatPalletStage, formatSignedMs, timeSyncSeverity } from '@/utils/pallet'

const emit = defineEmits<{ close: [] }>()

const robot = useRobotStore()
const session = useSessionStore()
const consoleStore = useConsoleStore()

const expanded = ref(false)
const showGuides = ref(true)
const viewMode = ref<'rgb' | 'depth' | 'detect'>('rgb')
const toggling = ref(false)
const frameUrl = ref('')
const wsConnected = ref(false)

const frameMeta = reactive({
  width: 0,
  height: 0,
  fps: 0,
  tsMs: 0,
  fileName: '',
  fileMtimeMs: 0,
  mock: false,
  mime: 'image/jpeg'
})

const status = reactive<PalletCameraStatus>({
  enabled: true,
  backend: 'ros',
  available: true,
  streaming: false,
  mode: 'rgb',
  topic: '/vzense_camera_node/rgb/image_raw',
  enableService: '/vzense_camera_node/enable',
  subscribers: 0,
  hasFrame: false,
  lastFrameTs: 0,
  width: 0,
  height: 0,
  fps: 0,
  previewEnabled: false,
  palletTaskActive: false,
  calibration: null,
  error: ''
})

let ws: WebSocket | null = null
let reconnectTimer = 0
let closedByUser = false
let lastFrameLocalMs = 0
let staleTimer = 0
const nowTick = ref(Date.now())

const pallet = computed(() => robot.palletDetect)
const stageText = computed(() =>
  pallet.value ? formatPalletStage(pallet.value.stage, pallet.value.active) : ''
)
const alignment = computed(() => {
  const target = pallet.value?.pose || pallet.value?.rawPose
  if (!target || !robot.connected) return null
  return computePalletAlignment(robot.pose, target)
})

const hasLiveFrame = computed(() => Boolean(frameUrl.value) && nowTick.value - lastFrameLocalMs < 3500)
const fpvGuides = computed(() => buildFpvForkGuides(status.calibration))
const mediaAspect = computed(() => {
  if (frameMeta.width > 0 && frameMeta.height > 0) {
    return `${frameMeta.width} / ${frameMeta.height}`
  }
  if (fpvGuides.value) {
    return `${fpvGuides.value.width} / ${fpvGuides.value.height}`
  }
  return '4 / 3'
})
const guidesButtonTitle = computed(() => {
  if (!fpvGuides.value) return '未读取到相机标定内外参，无法投影 3D 插齿引导线'
  const c = status.calibration
  const srcMap: Record<string, string> = {
    ros_topic: 'ROS 实时标定话题',
    ros_param: 'ROS 参数服务器',
    file: 'camera-pallet.json',
    mock: '开发机模拟标定'
  }
  const src = srcMap[c?.source || ''] || c?.source || '标定外参'
  return `${showGuides.value ? '隐藏' : '显示'}标定 3D 插齿引导线（来源：${src}，叉距 ${Math.round(c?.forkSpacingMm || 560)} mm）`
})
const livePalletTaskActive = computed(() => {
  if (robot.connected) {
    return (
      Boolean(pallet.value?.active) ||
      robot.mode === 'ModeAutoGetPallet' ||
      robot.mode === 'ModeFollowBack'
    )
  }
  return status.palletTaskActive
})

const enableBlockReason = computed(() => {
  if (livePalletTaskActive.value) {
    return '栈板识别任务进行中，相机由识别节点独占管理，禁止手动开关'
  }
  if (!consoleStore.isKiosk && !session.iAmHolder) {
    return '远程端手动开关相机预览需先点击右上角「现场解锁」'
  }
  return ''
})

const emptyHeadline = computed(() => {
  if (status.error) return '相机采集暂不可用'
  if (!wsConnected.value) return '正在连接第一视角画面通道...'
  if (viewMode.value === 'detect') {
    return livePalletTaskActive.value ? '等待 YOLO 检测调试帧...' : '暂无检测结果图'
  }
  if (livePalletTaskActive.value) return '等待栈板相机首帧图像...'
  if (status.previewEnabled) return '已开启预览，等待相机出图...'
  return '栈板相机待机中（任务运行时自动出图）'
})

const emptyDetail = computed(() => {
  if (status.error) return status.error
  if (viewMode.value === 'detect') {
    return '监听 pallet_process_node 输出的 *_rknn.jpg；执行栈板识别时自动实时刷新，结束后保留末帧便于复盘漏检/误检'
  }
  if (status.backend === 'mock') {
    return '当前为开发机模拟模式：执行「栈板识别」或点击「临时开启预览」即可查看模拟第一视角'
  }
  return `监听 ${status.topic}；空闲态可点击「临时开启预览」查看实时画面`
})

const detectFrameTag = computed(() => {
  if (frameMeta.fileMtimeMs > 0) {
    const d = new Date(frameMeta.fileMtimeMs)
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  }
  const fn = frameMeta.fileName || ''
  const m = fn.match(/^(\d{2}:\d{2}:\d{2})/)
  return m ? m[1] : ''
})

function signed(v: number, digits: number): string {
  const s = v.toFixed(digits)
  return v > 0 ? `+${s}` : s
}

function revokeFrame() {
  if (frameUrl.value) {
    URL.revokeObjectURL(frameUrl.value)
    frameUrl.value = ''
  }
}

function applyStatusPayload(raw: any) {
  if (!raw || typeof raw !== 'object') return
  if (typeof raw.enabled === 'boolean') status.enabled = raw.enabled
  if (typeof raw.backend === 'string') status.backend = raw.backend
  if (typeof raw.available === 'boolean') status.available = raw.available
  if (typeof raw.streaming === 'boolean') status.streaming = raw.streaming
  if (raw.mode === 'rgb' || raw.mode === 'depth' || raw.mode === 'detect') {
    status.mode = raw.mode
    viewMode.value = raw.mode
  }
  if (typeof raw.topic === 'string') status.topic = raw.topic
  if (typeof raw.enableService === 'string') status.enableService = raw.enableService
  if (typeof raw.previewEnabled === 'boolean') status.previewEnabled = raw.previewEnabled
  if (typeof raw.palletTaskActive === 'boolean') status.palletTaskActive = raw.palletTaskActive
  if ('calibration' in raw) status.calibration = raw.calibration ?? null
  if (typeof raw.error === 'string') status.error = raw.error
}

function handleBinaryFrame(buf: ArrayBuffer) {
  if (buf.byteLength < 8) return
  const dv = new DataView(buf)
  const headLen = dv.getUint32(0, false)
  if (headLen <= 0 || 4 + headLen >= buf.byteLength) return
  try {
    const headStr = new TextDecoder().decode(new Uint8Array(buf, 4, headLen))
    const meta = JSON.parse(headStr)
    if (typeof meta.mode === 'string' && meta.mode !== viewMode.value) return
    const imgBytes = new Uint8Array(buf, 4 + headLen)
    const mime = typeof meta.mime === 'string' && meta.mime ? meta.mime : 'image/jpeg'
    const blob = new Blob([imgBytes], { type: mime })
    const nextUrl = URL.createObjectURL(blob)
    revokeFrame()
    frameUrl.value = nextUrl
    frameMeta.width = Number(meta.width) || 0
    frameMeta.height = Number(meta.height) || 0
    frameMeta.fps = Number(meta.fps) || 0
    frameMeta.tsMs = Number(meta.tsMs) || Date.now()
    frameMeta.fileName = typeof meta.fileName === 'string' ? meta.fileName : ''
    frameMeta.fileMtimeMs = Number(meta.fileMtimeMs) || 0
    frameMeta.mock = Boolean(meta.mock)
    frameMeta.mime = mime
    lastFrameLocalMs = Date.now()
    nowTick.value = lastFrameLocalMs
  } catch {
    /* ignore malformed frame */
  }
}

function connectWs() {
  if (closedByUser) return
  if (ws) {
    try {
      ws.close()
    } catch {
      /* ignore */
    }
    ws = null
  }
  const base = config.wsBase.replace(/\/$/, '')
  const url = `${base}/console/pallet-camera?mode=${viewMode.value}`
  const sock = new WebSocket(url)
  sock.binaryType = 'arraybuffer'
  ws = sock
  sock.onopen = () => {
    wsConnected.value = true
    sock.send(JSON.stringify({ type: 'auth', pairToken: getPairToken(), mode: viewMode.value }))
  }
  sock.onmessage = (ev) => {
    if (typeof ev.data === 'string') {
      try {
        const msg = JSON.parse(ev.data)
        if (msg?.type === 'status') applyStatusPayload(msg)
      } catch {
        /* ignore */
      }
    } else if (ev.data instanceof ArrayBuffer) {
      handleBinaryFrame(ev.data)
    }
  }
  sock.onclose = (ev) => {
    wsConnected.value = false
    if (ws === sock) ws = null
    if (ev.code === 4401) {
      status.error = '配对凭证已失效，请重新配对后再打开第一视角'
      return
    }
    if (!closedByUser) {
      reconnectTimer = window.setTimeout(connectWs, 1500)
    }
  }
  sock.onerror = () => {
    /* onclose handles reconnect */
  }
}

function switchMode(mode: 'rgb' | 'depth' | 'detect') {
  if (viewMode.value === mode) return
  viewMode.value = mode
  revokeFrame()
  frameMeta.fileName = ''
  frameMeta.fileMtimeMs = 0
  frameMeta.fps = 0
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'mode', mode }))
  }
}

async function onToggleEnable() {
  if (toggling.value || enableBlockReason.value) return
  const next = !status.previewEnabled
  toggling.value = true
  try {
    const res = await setPalletCameraEnable(next)
    if (res?.status) applyStatusPayload(res.status)
    else status.previewEnabled = next
    if (!next) revokeFrame()
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  } finally {
    toggling.value = false
  }
}

onMounted(async () => {
  try {
    applyStatusPayload(await getPalletCameraStatus())
  } catch {
    /* ws will supply status */
  }
  connectWs()
  staleTimer = window.setInterval(() => {
    nowTick.value = Date.now()
  }, 1000)
})

onBeforeUnmount(() => {
  closedByUser = true
  if (reconnectTimer) clearTimeout(reconnectTimer)
  if (staleTimer) clearInterval(staleTimer)
  if (ws) {
    try {
      ws.close()
    } catch {
      /* ignore */
    }
    ws = null
  }
  revokeFrame()
})
</script>

<style scoped>
.fpv-panel {
  position: absolute;
  right: 12px;
  bottom: 12px;
  z-index: 12;
  width: min(380px, calc(100% - 24px));
  max-height: calc(100% - 88px);
  background: rgba(6, 10, 8, 0.94);
  border: 1px solid rgba(34, 211, 238, 0.55);
  border-radius: 6px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.55);
  color: #e2e8f0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  pointer-events: auto;
}
.fpv-panel.expanded {
  width: min(620px, calc(100% - 24px));
}
.fpv-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 8px;
  padding: 6px 8px;
  border-bottom: 1px solid rgba(34, 211, 238, 0.25);
  background: rgba(10, 18, 16, 0.95);
  font-size: 12px;
}
@media (max-width: 640px) {
  .fpv-panel {
    right: 8px;
    left: 8px;
    bottom: 8px;
    width: auto;
  }
  .fpv-panel.expanded {
    width: auto;
  }
  .fpv-head {
    gap: 4px 6px;
  }
}
.fpv-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.fpv-title strong {
  color: #67e8f9;
  white-space: nowrap;
}
.fpv-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #64748b;
  flex: none;
}
.fpv-dot.live {
  background: #22c55e;
  box-shadow: 0 0 8px rgba(34, 197, 94, 0.8);
}
.fpv-dot.live.mock {
  background: #f59e0b;
  box-shadow: 0 0 8px rgba(245, 158, 11, 0.7);
}
.fpv-badge {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  font-family: Consolas, monospace;
}
.fpv-badge.mock {
  background: rgba(245, 158, 11, 0.18);
  border: 1px solid rgba(245, 158, 11, 0.55);
  color: #fbbf24;
}
.fpv-badge.ros {
  background: rgba(34, 197, 94, 0.18);
  border: 1px solid rgba(34, 197, 94, 0.55);
  color: #4ade80;
}
.fpv-controls {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
.mode-seg {
  display: inline-flex;
  border: 1px solid rgba(148, 163, 184, 0.35);
  border-radius: 4px;
  overflow: hidden;
}
.seg-btn {
  border: 0;
  background: transparent;
  color: #94a3b8;
  font-size: 11px;
  padding: 2px 7px;
  cursor: pointer;
}
.seg-btn.on {
  background: rgba(34, 211, 238, 0.24);
  color: #67e8f9;
  font-weight: 700;
}
.fpv-btn {
  border: 1px solid rgba(148, 163, 184, 0.35);
  background: rgba(15, 23, 42, 0.75);
  color: #cbd5e1;
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 4px;
  cursor: pointer;
}
.fpv-btn:hover:not(:disabled) {
  border-color: #22d3ee;
  color: #e0f2fe;
}
.fpv-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.fpv-btn.on,
.fpv-btn.primary {
  border-color: rgba(34, 211, 238, 0.7);
  background: rgba(34, 211, 238, 0.2);
  color: #67e8f9;
}
.fpv-btn.icon {
  padding: 2px 6px;
}
.fpv-stage {
  position: relative;
  width: 100%;
  flex: 0 1 auto;
  min-height: 0;
  aspect-ratio: 4 / 3;
  background: #040706;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.fpv-media {
  position: relative;
  width: auto;
  height: 100%;
  max-width: 100%;
  max-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}
.fpv-img {
  width: 100%;
  height: 100%;
  object-fit: fill;
  display: block;
}
.fpv-empty {
  padding: 14px 16px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  z-index: 2;
}
.empty-main {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: #cbd5e1;
}
.empty-sub {
  margin: 0;
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.4;
}
.fpv-reticle {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
.ret-axis {
  stroke: rgba(34, 211, 238, 0.78);
  stroke-width: 1.8;
}
.ret-guide {
  stroke: rgba(250, 204, 21, 0.88);
  stroke-width: 2.1;
}
.ret-tick {
  stroke: rgba(74, 222, 128, 0.72);
  stroke-width: 1.3;
  stroke-dasharray: 5 3;
}
.ret-tick-label {
  fill: #4ade80;
  font-size: 13px;
  font-family: Consolas, monospace;
  font-weight: 700;
  paint-order: stroke;
  stroke: rgba(4, 8, 6, 0.88);
  stroke-width: 3px;
}
.ret-vp-cross {
  stroke: rgba(34, 211, 238, 0.75);
  stroke-width: 1.3;
}
.ret-center {
  fill: none;
  stroke: rgba(34, 211, 238, 0.92);
  stroke-width: 1.8;
}
.fpv-hud-tl,
.fpv-hud-tr {
  position: absolute;
  top: 6px;
  padding: 2px 6px;
  background: rgba(4, 8, 6, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.3);
  border-radius: 3px;
  font-family: Consolas, monospace;
  font-size: 10px;
  color: #cbd5e1;
  pointer-events: none;
}
.fpv-hud-tl {
  left: 6px;
  display: inline-flex;
  gap: 6px;
}
.fpv-hud-tr {
  right: 6px;
  color: #fbbf24;
  border-color: rgba(251, 191, 36, 0.5);
}
.fpv-hud-tr.active {
  color: #4ade80;
  border-color: rgba(74, 222, 128, 0.55);
}
.fpv-foot {
  padding: 6px 8px;
  border-top: 1px solid rgba(34, 211, 238, 0.22);
  background: rgba(8, 13, 11, 0.96);
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11px;
  font-family: Consolas, monospace;
}
.foot-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.foot-row .k {
  color: #94a3b8;
  flex: none;
}
.foot-row .v {
  color: #e2e8f0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.foot-row .v.muted {
  color: #64748b;
}
.foot-row strong.ok {
  color: #4ade80;
}
.foot-row strong.warn {
  color: #fbbf24;
}
.foot-row strong.bad {
  color: #f87171;
}
</style>
