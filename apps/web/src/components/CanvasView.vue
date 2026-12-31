<template>
  <div ref="wrap" class="canvas-wrap" :data-follow="followVehicle ? '1' : '0'">
    <canvas ref="cv" class="canvas-el" :class="{ 'relocate-cursor': relocateMode || routeNavMode }"></canvas>
    <div class="canvas-top-stack">
      <div class="canvas-toolbar">
        <el-tag
          v-if="store.connected"
          size="small"
          :type="locTagType"
          data-testid="canvas-loc-status"
          :title="locSummary.showDetail ? `${locSummary.stageLabel}：${locSummary.reason}` : locSummary.shortLabel"
        >
          {{ locSummary.shortLabel }}
        </el-tag>
        <el-button
          v-if="enableRelocate"
          size="small"
          data-testid="btn-auto-localize"
          :type="autoPreview ? 'warning' : 'success'"
          :loading="autoLocBusy"
          :disabled="!!autoLocBlockReason"
          :title="autoLocBlockReason || '比对主激光轮廓并自动重定位闭环'"
          @click="onAutoLocalize"
        >{{ autoLocBusy ? '自动定位中...' : '一键自动定位' }}</el-button>
        <el-button
          v-if="enableRelocate"
          size="small"
          :type="relocateMode ? 'primary' : 'default'"
          :disabled="!!relocateBlockReason || autoLocBusy"
          :title="relocateBlockReason"
          @click="enterRelocate"
        >重定位</el-button>
        <el-button
          v-if="enableRouteNav"
          size="small"
          :type="routeNavMode ? 'primary' : 'default'"
          :disabled="!!routeBlockReason"
          :title="routeBlockReason"
          @click="enterRouteNav"
        >自由导航</el-button>
        <el-tag v-if="store.routePlan.status !== 'idle'" size="small" type="warning">
          规划 {{ routeStatusText }}
        </el-tag>
        <el-button
          v-if="showFpvToggle"
          size="small"
          data-testid="btn-pallet-fpv"
          :type="fpvOpen ? 'primary' : 'default'"
          title="打开/关闭栈板识别相机第一视角"
          @click="fpvOpen = !fpvOpen"
        >{{ fpvOpen ? '关闭第一视角' : '第一视角' }}</el-button>
        <el-button
          v-if="visiblePallet"
          size="small"
          type="warning"
          plain
          data-testid="btn-clear-pallet"
          title="清除当前地图上的栈板标注（下次识别自动重新显示）"
          @click="clearPalletOverlay"
        >清除栈板</el-button>
        <el-button
          size="small"
          data-testid="btn-follow-vehicle"
          :type="followVehicle ? 'primary' : 'default'"
          :aria-pressed="followVehicle"
          :title="followVehicle ? '视角正在跟随车辆，点击切回自由视角（拖动画布也会自动退出跟随）' : '开启视角跟随，镜头实时锁定车辆中心'"
          @click="toggleFollowVehicle"
        >{{ followVehicle ? '跟随中' : '视角跟随' }}</el-button>
        <el-button size="small" data-testid="btn-recenter" @click="recenter">回中</el-button>
        <el-button size="small" @click="zoom(1.2)">放大</el-button>
        <el-button size="small" @click="zoom(1 / 1.2)">缩小</el-button>
        <el-tag size="small" type="info">{{ (scale * 1000).toFixed(1) }} px/m</el-tag>
      </div>

      <!-- 定位异常展开提示条（流式排在工具栏下方，彻底避免移动端/窄屏重叠） -->
      <div
        v-if="enableRelocate && locSummary.showDetail && !autoPreview"
        data-testid="canvas-loc-anomaly"
        class="loc-anomaly-bar"
        :class="locSummary.tone"
      >
        <div class="loc-anomaly-body">
          <strong>{{ locSummary.stageLabel }}</strong>
          <span>{{ locSummary.reason }}</span>
          <small v-if="locSummary.suggestion">{{ locSummary.suggestion }}</small>
        </div>
        <el-button
          v-if="locSummary.canAutoLocalize"
          size="small"
          type="warning"
          :loading="autoLocBusy"
          :disabled="!!autoLocBlockReason"
          @click="onAutoLocalize"
        >
          一键自动定位
        </el-button>
      </div>

      <!-- 一键自动定位：对称歧义 / 低置信度时的主激光轮廓预览与候选确认条 -->
      <div
        v-if="autoPreview && activeCandidate"
        data-testid="auto-localize-preview-bar"
        class="auto-preview-bar"
      >
        <div class="ap-head">
          <strong>主激光轮廓对齐预览（待确认）</strong>
          <span class="ap-meta">
            重合率 {{ Math.round(activeCandidate.inlierRatio * 100) }}% · 误差 {{ activeCandidate.meanErrorMm }} mm ·
            ({{ activeCandidate.poseX }}, {{ activeCandidate.poseY }}, {{ activeCandidate.poseTh }}°)
          </span>
        </div>
        <div class="ap-reason" data-testid="auto-localize-preview-reason">{{ autoPreview.message }}</div>
        <div v-if="autoPreview.candidates.length > 1" class="ap-cands">
          <button
            v-for="(cand, idx) in autoPreview.candidates"
            :key="idx"
            type="button"
            class="ap-cand-btn"
            :class="{ active: idx === autoPreviewIndex }"
            :data-testid="`auto-cand-${idx}`"
            @click="selectAutoCandidate(idx)"
          >
            候选 #{{ idx + 1 }}（{{ Math.round(cand.score * 100) }}%）
          </button>
        </div>
        <div class="ap-actions">
          <el-button
            size="small"
            type="success"
            data-testid="btn-auto-localize-confirm"
            :loading="autoLocBusy"
            :disabled="!!autoLocBlockReason"
            @click="onConfirmAutoLocalize"
          >
            确认并闭环定位
          </el-button>
          <el-button size="small" :disabled="autoLocBusy" @click="switchToManualRelocate">
            改用手动重定位
          </el-button>
          <el-button size="small" :disabled="autoLocBusy" @click="cancelAutoPreview">取消</el-button>
        </div>
      </div>
      <!-- 栈板识别诊断读数条（区分观测偏差 vs 控制跟踪偏差） -->
      <div
        v-if="visiblePallet && !autoPreview"
        data-testid="pallet-diag-bar"
        class="pallet-diag-bar"
        :class="{ active: visiblePallet.active, failed: visiblePallet.stage === 'Failed' }"
      >
        <div class="pd-row">
          <strong class="pd-title">栈板观测 · {{ palletStageText }}</strong>
          <span class="pd-chip">{{ visiblePallet.filtered ? 'KF融合' : `攒帧 ${visiblePallet.sampleCount}/${visiblePallet.needFrames}` }}</span>
          <span class="pd-chip muted">{{ visiblePallet.sourceFrame }}→{{ visiblePallet.frame }}</span>
          <span class="pd-chip muted">
            {{ Math.round(visiblePallet.palletWidth) }}×{{ visiblePallet.palletLength > 0 ? Math.round(visiblePallet.palletLength) : '1200(默认)' }}mm
          </span>
          <span
            v-if="visiblePallet.timeSync"
            class="pd-chip"
            :class="`sync-${timeSyncSeverity(visiblePallet.timeSync)}`"
            data-testid="pallet-time-sync-chip"
          >
            时差 {{ formatSignedMs(visiblePallet.timeSync.poseDiffMs) }}
          </span>
        </div>
        <div class="pd-metrics">
          <span v-if="palletDisplayPose">
            前沿中心 ({{ Math.round(palletDisplayPose.x) }}, {{ Math.round(palletDisplayPose.y) }}, {{ palletDisplayPose.th.toFixed(1) }}°)
          </span>
          <span v-else>等待有效栈板观测…</span>
          <span v-if="palletAlignment" data-testid="pallet-alignment-readout">
            · 横偏 <strong :class="Math.abs(palletAlignment.lateralMm) > 80 ? 'warn' : 'ok'">{{ signedVal(palletAlignment.lateralMm, 0) }}mm</strong>
            · 航偏 <strong :class="Math.abs(palletAlignment.headingDeg) > 7 ? 'warn' : 'ok'">{{ signedVal(palletAlignment.headingDeg, 1) }}°</strong>
          </span>
          <span v-if="visiblePallet.rawLocal">
            · 局部 ({{ Math.round(visiblePallet.rawLocal.x) }}, {{ Math.round(visiblePallet.rawLocal.y) }}, {{ visiblePallet.rawLocal.th.toFixed(1) }}°)
          </span>
          <span v-if="visiblePallet.timeSync" data-testid="pallet-time-sync-readout">
            · 时间同步 <strong :class="timeSyncSeverity(visiblePallet.timeSync)">{{ formatSignedMs(visiblePallet.timeSync.poseDiffMs) }}</strong>（峰值 {{ visiblePallet.timeSync.maxAbsPoseDiffMs }}ms · 延迟 {{ visiblePallet.timeSync.camAgeMs }}ms<template v-if="visiblePallet.timeSync.syncRejectCount > 0"> · <strong class="bad">拒帧 {{ visiblePallet.timeSync.syncRejectCount }}</strong></template>）
          </span>
        </div>
      </div>
    </div>
    <div class="canvas-legend" v-if="store.laserNames.length || hasChargePoints || hasCraftSlots || visiblePallet">
      <div v-if="visiblePallet" class="legend-item">
        <span class="legend-swatch pallet-swatch"></span>
        <span>融合栈板</span>
      </div>
      <div v-if="visiblePallet && (visiblePallet.rawSamples.length || visiblePallet.rawPose)" class="legend-item">
        <span class="legend-swatch pallet-raw-swatch"></span>
        <span>原始观测</span>
      </div>
      <div v-if="visiblePallet && visiblePallet.refLine" class="legend-item">
        <span class="legend-swatch pallet-ref-swatch"></span>
        <span>进叉参考线</span>
      </div>
      <div v-if="hasCraftSlots" class="legend-item" data-testid="canvas-legend-slot">
        <span class="legend-swatch slot-swatch"></span>
        <span>库位点</span>
      </div>
      <div v-if="hasChargePoints" class="legend-item">
        <span class="legend-swatch charge-swatch"></span>
        <span>充电点</span>
      </div>
      <div v-for="(name, i) in store.laserNames" :key="i" class="legend-item">
        <span class="legend-swatch" :style="{ background: LASER_COLORS[i % LASER_COLORS.length] }"></span>
        <span>{{ name || `组${i + 1}` }}</span>
      </div>
    </div>
    <PalletFpvPanel v-if="fpvOpen && showFpvToggle" @close="fpvOpen = false" />
    <div
      v-if="ctxMenu.visible"
      class="ctx-menu"
      :style="{ left: ctxMenu.x + 'px', top: ctxMenu.y + 'px' }"
    >
      <div class="ctx-menu-item" @click="onAutoDrive">到达 {{ ctxMenu.name }}</div>
      <div v-if="ctxMenu.slot" class="ctx-menu-item" @click="onRouteSlot">规划入库 {{ ctxMenu.name }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useConsoleStore } from '@/stores/console'
import { useConsoleThemeStore } from '@/stores/consoleTheme'
import { useRobotStore, type Point } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { TOP_VIEW, topCenterZ, vehicleTopImage } from '@/vehicle/topView'
import { control } from '@/api/http'
import {
  confirmAutoLocalize,
  runAutoLocalize,
  type AutoLocalizeCandidate
} from '@/hmi/api/hmi'
import { evaluateLocalizationStatus } from '@/utils/localization'
import {
  buildPalletGeometry,
  computePalletAlignment,
  formatPalletStage,
  formatSignedMs,
  timeSyncSeverity
} from '@/utils/pallet'
import {
  describePointCraft,
  drawCanvasSlotLabel,
  drawCanvasSlotMarker,
  findPointProfile,
  type PointCraftInfo
} from '@/utils/pointCraft'
import PalletFpvPanel from '@/components/PalletFpvPanel.vue'

export interface ReplayPoint extends Point {
  timeMs?: number
  frameIndex?: number
  timestamp?: string
  title?: string
  level?: string
}

const props = withDefaults(
  defineProps<{
    showMap?: boolean
    showAvoidBox?: boolean
    enableRelocate?: boolean
    enableRouteNav?: boolean
    enableFpv?: boolean
    trajectory?: ReplayPoint[]
    eventPoints?: ReplayPoint[]
  }>(),
  {
    showMap: true,
    showAvoidBox: false,
    enableRelocate: false,
    enableRouteNav: false,
    enableFpv: true,
    trajectory: () => [],
    eventPoints: () => []
  }
)
const emit = defineEmits<{ (e: 'select-replay-point', point: ReplayPoint): void }>()

const store = useRobotStore()
const session = useSessionStore()
const consoleStore = useConsoleStore()
const consoleTheme = useConsoleThemeStore()
const fpvOpen = ref(false)
const showFpvToggle = computed(() => props.enableFpv && !consoleStore.isKiosk)
const visiblePallet = computed(() => store.visiblePalletDetect)
const palletStageText = computed(() =>
  visiblePallet.value ? formatPalletStage(visiblePallet.value.stage, visiblePallet.value.active) : ''
)
const palletDisplayPose = computed(
  () => visiblePallet.value?.pose || visiblePallet.value?.rawPose || null
)
const palletAlignment = computed(() => {
  if (!palletDisplayPose.value || !store.connected) return null
  return computePalletAlignment(store.pose, palletDisplayPose.value)
})

function signedVal(v: number, digits: number): string {
  const s = v.toFixed(digits)
  return v > 0 ? `+${s}` : s
}

function clearPalletOverlay() {
  store.dismissPalletOverlay()
  scheduleRender(true)
}
let autoLocSeq = 0
let canvasUnmounted = false

const MIN_RELOCATE_PX = 24
const relocateMode = ref(false)
const routeNavMode = ref(false)
let aimKind: 'relocate' | 'route' | '' = ''
let relocateDragging = false
let relocateStartScreen: Point | null = null
let relocateStartWorld: Point | null = null
let relocateGhost: { x: number; y: number; th: number; aimed: boolean } | null = null

const RELOCATE_ERRORS: Record<string, string> = {
  flow_running: '任务执行中，不能下发',
  flow_paused: '任务暂停，不能下发',
  manual_mode: '当前处于手动模式，请切回自动模式后再下发指令',
  route_unknown: '暂时无法确认车是不是在跑路线',
  route_busy: '车端正在跑路线，不能下发',
  invalid_pose: '位姿无效',
  invalid_goal: '目标无效'
}

function motionBlock(action: string): string {
  if (session.flowStatus === 'running') return `任务执行中，不能${action}`
  if (session.flowStatus === 'paused') return `任务暂停，不能${action}`
  if (!store.routesKnown) return '暂时无法确认车是不是在跑路线'
  const routes = store.currentRoutes?.routes
  const modeLow = String(store.mode || '').trim().toLowerCase()
  const velStill = Math.abs(store.vel[0]) <= 10 && Math.abs(store.vel[1]) <= 1 && Math.abs(store.vel[2]) <= 10
  const activeModeIdle =
    routes === 'ActiveMode' &&
    (modeLow === 'idle' || modeLow === 'stop' || modeLow === 'stopped') &&
    velStill
  if (routes !== '' && routes !== 'TEMP_DEFAULT' && !activeModeIdle) return `车端正在跑路线，不能${action}`
  return ''
}

const relocateBlockReason = computed(() => (props.enableRelocate ? motionBlock('重定位') : ''))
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
const locTagType = computed<'success' | 'warning' | 'danger' | 'info'>(() => {
  if (locSummary.value.tone === 'ok') return 'success'
  if (locSummary.value.tone === 'danger') return 'danger'
  if (locSummary.value.tone === 'warn') return 'warning'
  return 'info'
})

const autoLocBusy = ref(false)
const autoPreview = ref<{
  sessionId: string
  mapName: string
  message: string
  candidates: AutoLocalizeCandidate[]
} | null>(null)
const autoPreviewIndex = ref(0)
const activeCandidate = computed<AutoLocalizeCandidate | null>(() => {
  if (!autoPreview.value) return null
  return autoPreview.value.candidates[autoPreviewIndex.value] || autoPreview.value.candidates[0] || null
})
const autoLocBlockReason = computed(() => {
  if (!props.enableRelocate) return ''
  if (!store.connected) return '车端离线，无法自动定位'
  if (!consoleStore.isKiosk && !session.iAmHolder) return '远程端需先点击右上角「现场解锁」再执行一键自动定位'
  if (relocateBlockReason.value) return relocateBlockReason.value
  if (locSummary.value.blockAutoLocalizeReason) return locSummary.value.blockAutoLocalizeReason
  return ''
})

function focusCandidate(cand: AutoLocalizeCandidate) {
  userInteracted = true
  followVehicle.value = false
  panX = cand.poseX
  panY = cand.poseY
  if (scale.value < 0.04) scale.value = 0.045
  scheduleRender(true)
}

function selectAutoCandidate(idx: number) {
  autoPreviewIndex.value = idx
  const cand = autoPreview.value?.candidates[idx]
  if (cand) focusCandidate(cand)
}

function clearAutoPreview() {
  autoPreview.value = null
  autoPreviewIndex.value = 0
  scheduleRender(true)
}

function cancelAutoPreview() {
  autoLocSeq += 1
  autoLocBusy.value = false
  clearAutoPreview()
}

function switchToManualRelocate() {
  cancelAutoPreview()
  enterRelocate()
}

async function onAutoLocalize() {
  if (autoLocBusy.value || autoLocBlockReason.value) return
  exitRelocate()
  exitRouteNav()
  const seq = ++autoLocSeq
  const startMap = store.mapName
  autoLocBusy.value = true
  try {
    const res = await runAutoLocalize('auto')
    if (canvasUnmounted || seq !== autoLocSeq || (startMap && store.mapName && store.mapName !== startMap)) return
    if (res.verification?.localizationState) {
      store.recordLocalizationState(res.verification.localizationState)
    }
    if (res.status === 'succeeded') {
      clearAutoPreview()
      ElMessage.success(res.message || '自动定位成功')
    } else if (res.status === 'needs_confirm' && res.candidates && res.candidates.length > 0 && res.sessionId) {
      autoPreview.value = {
        sessionId: res.sessionId,
        mapName: res.mapName || store.mapName,
        message: res.message || res.decisionReason || '请在地图上核对主激光轮廓后确认',
        candidates: res.candidates
      }
      autoPreviewIndex.value = 0
      focusCandidate(res.candidates[0])
      ElMessage.warning(res.verifyFailed ? res.message : '已生成主激光轮廓预览，请确认后下发')
    } else {
      clearAutoPreview()
      ElMessage.warning(res.message || '未找到匹配的主激光轮廓，请改用手动重定位')
    }
  } catch (e: any) {
    if (!canvasUnmounted && seq === autoLocSeq) ElMessage.error(localizeErrorMessage(e))
  } finally {
    if (seq === autoLocSeq) autoLocBusy.value = false
  }
}

async function onConfirmAutoLocalize() {
  const prev = autoPreview.value
  if (!prev || autoLocBusy.value || autoLocBlockReason.value) return
  const seq = ++autoLocSeq
  autoLocBusy.value = true
  try {
    const res = await confirmAutoLocalize(prev.sessionId, autoPreviewIndex.value)
    if (canvasUnmounted || seq !== autoLocSeq) return
    if (res.verification?.localizationState) {
      store.recordLocalizationState(res.verification.localizationState)
    }
    if (res.status === 'succeeded') {
      clearAutoPreview()
      ElMessage.success(res.message || '自动定位成功')
    } else {
      prev.message = res.message || '重定位后未收敛，请尝试其他候选或改用手动重定位'
      ElMessage.warning(prev.message)
    }
  } catch (e: any) {
    if (!canvasUnmounted && seq === autoLocSeq) {
      const code = e?.response?.data?.error
      if (code === 'session_expired' || code === 'map_changed' || code === 'pose_stale_rescan_required') {
        clearAutoPreview()
      }
      ElMessage.error(localizeErrorMessage(e))
    }
  } finally {
    if (seq === autoLocSeq) autoLocBusy.value = false
  }
}
const routeBlockReason = computed(() => {
  if (!props.enableRouteNav) return ''
  if (store.isManualMode) return '当前处于手动模式，请切回自动模式后再下发自由导航'
  return motionBlock('自由导航')
})
const routeStatusText = computed(() => {
  const map: Record<string, string> = {
    planning: '规划中',
    following: '行驶中',
    waiting: '等待通路',
    replanning: '重规划',
    succeed: '已到达',
    failed: '失败'
  }
  return map[store.routePlan.status] || store.routePlan.status
})

watch(relocateBlockReason, (reason) => {
  if (reason && relocateMode.value && !relocateDragging) exitRelocate()
})
watch(routeBlockReason, (reason) => {
  if (reason && routeNavMode.value && !relocateDragging) exitRouteNav()
})

// 激光分组固定配色(按组序号取色)
const LASER_COLORS = ['#f87171', '#fbbf24', '#c084fc', '#f472b6', '#22d3ee', '#38bdf8']

// 路网拓扑配色/尺寸
const PATH_STRAIGHT_COLOR = 'rgba(96,165,250,0.35)' // 直线连接
const PATH_BEZIER_COLOR = '#e879f9' // 贝塞尔曲线(醒目区分)
const PATH_NODE_COLOR = '#60a5fa' // 路径点方块
const PATH_NODE_TEXT_COLOR = '#cbd5e1' // 路径点名称
const PATH_NODE_SIZE = 6 // 方块边长(px, 固定)
const PATH_LABEL_MIN_SCALE = 0.06 // 名称显示的最小缩放(px/mm)
const CHARGE_POINT_COLOR = '#10b981' // 充电点填充色
const CHARGE_POINT_RING = '#4ade80' // 充电点描边/高亮色
const CHARGE_OVERLAP_MM = 200 // 充电点与路径点重合判定阈值(mm)

const wrap = ref<HTMLDivElement | null>(null)
const cv = ref<HTMLCanvasElement | null>(null)
let ctx: CanvasRenderingContext2D | null = null
let raf = 0
let renderTimer = 0
let ro: ResizeObserver | null = null

// 视口静态图层缓存（网格 + 缩放后的地图障碍 + 路网拓扑 + 充电点徽章），视口不变时每帧仅 1:1 blit
let staticCanvas: HTMLCanvasElement | null = null
let staticCtx: CanvasRenderingContext2D | null = null
let lastStaticKey = ''
let mapCacheRev = 0

// 激光点像素去重缓冲（2px 网格，按代次递增免清零）
let laserStampBuf = new Uint32Array(0)
let laserStampW = 0
let laserStampH = 0
let laserStampGen = 0

// clearances 凸包缓存（数组引用未变时不重复计算）
let lastClearancesSrc: Point[] | null = null
let cachedClearanceOutline: Point[] = []

// 视图状态：scale 为 px/mm；跟随模式下 pan 为相对车辆的世界偏移(mm)，自由视角下 pan 为视图中心世界坐标(mm)
// 初始分辨率约 35px/m(0.035 px/mm)，进入页面直接以车辆为中心
const INIT_SCALE = 0.035
const MIN_INITIAL_SCALE = 0.024
const MAX_INITIAL_SCALE = 0.055
const FOLLOW_STORAGE_KEY = 'forkai.canvas.followVehicle'

function loadFollowPref(): boolean {
  try {
    return typeof window !== 'undefined' && window.localStorage.getItem(FOLLOW_STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

function saveFollowPref(on: boolean) {
  try {
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(FOLLOW_STORAGE_KEY, on ? '1' : '0')
    }
  } catch {
    // 忽略浏览器存储受限异常
  }
}

const scale = ref(INIT_SCALE)
const followVehicle = ref(loadFollowPref())
let panX = 0
let panY = 0
// 用户是否已手动交互(交互后不再自动套用初始视图)
let userInteracted = false
let initialScaleApplied = false
let centeredOnLivePose = false
let topImage: HTMLImageElement | null = null
let topFailed = false

let dragging = false
let lastX = 0
let lastY = 0

// 右键菜单(到达)状态
const NODE_HIT_RADIUS = 12 // 右键命中路径点的像素半径
const ctxMenu = ref<{ visible: boolean; x: number; y: number; name: string; slot: boolean }>({
  visible: false,
  x: 0,
  y: 0,
  name: '',
  slot: false
})

// 地图离屏缓存(障碍点云预渲染到世界尺度的离屏画布，绘制时整体缩放 blit)
let mapCanvas: HTMLCanvasElement | null = null
let mapMeta: { minX: number; maxY: number; res: number; w: number; h: number } | null = null
interface Goal {
  name: string
  x: number
  y: number
}
interface ChargePoint {
  name: string
  x: number
  y: number
  yaw: number
  hasPathOverlap: boolean
}
interface PathEdge {
  a: Point
  b: Point
  bezier: boolean
  c1?: Point
  c2?: Point
}
let mapGoals: Goal[] = []
let mapChargePoints: ChargePoint[] = []
const hasChargePoints = ref(false)
const hasCraftSlots = ref(false)
let mapPathPts: Record<string, Point> = {}
let mapPathEdges: PathEdge[] = []
let mapPathNodes: Array<{
  name: string
  x: number
  y: number
  yaw: number
  slot: boolean
  craft: PointCraftInfo
}> = []

function parsePoseStr(s?: string): Point {
  if (!s) return { x: 0, y: 0 }
  const p = s.trim().split(/\s+/).map((v) => parseFloat(v))
  return { x: p[0] || 0, y: p[1] || 0 }
}

function parsePoseWithYaw(s?: string): { x: number; y: number; yaw: number } | null {
  if (!s) return null
  const p = String(s).trim().split(/\s+/).map((v) => parseFloat(v))
  if (p.length < 2 || !Number.isFinite(p[0]) || !Number.isFinite(p[1])) return null
  return { x: p[0], y: p[1], yaw: Number.isFinite(p[2]) ? p[2] : 0 }
}

function buildMapCache() {
  if (mapCanvas) {
    mapCanvas.width = 0
    mapCanvas.height = 0
  }
  mapCanvas = null
  mapMeta = null
  mapGoals = []
  mapChargePoints = []
  hasChargePoints.value = false
  hasCraftSlots.value = false
  mapPathPts = {}
  mapPathEdges = []
  mapPathNodes = []
  mapCacheRev += 1
  lastStaticKey = ''
  const data = store.map.data
  if (!data) {
    scheduleRender(true)
    return
  }

  const minP = String(data.MinPose || '0 0').trim().split(/\s+/).map((v: string) => parseFloat(v))
  const maxP = String(data.MaxPose || '0 0').trim().split(/\s+/).map((v: string) => parseFloat(v))
  const rawRes = Number(data.MapRes) || 20
  const baseRes = Math.max(1, rawRes < 1 ? rawRes * 1000 : rawRes)
  const minX = minP[0]
  const minY = minP[1]
  const maxX = maxP[0]
  const maxY = maxP[1]
  const rawW = Math.max(1, Math.ceil((maxX - minX) / baseRes))
  const rawH = Math.max(1, Math.ceil((maxY - minY) / baseRes))
  // 离屏地图单边上限 2048px（最大 16MB），避免超大 3D 地图占用上百 MB 并在软渲染下拖慢缩放
  const MAX_OFFSCREEN_SIDE = 2048
  const stride = Math.max(rawW, rawH) > MAX_OFFSCREEN_SIDE ? Math.max(rawW, rawH) / MAX_OFFSCREEN_SIDE : 1
  const res = baseRes * stride
  const w = Math.max(1, Math.ceil((maxX - minX) / res))
  const h = Math.max(1, Math.ceil((maxY - minY) / res))

  if (Array.isArray(data.ObsPoints) && w * h <= 4_500_000) {
    const off = document.createElement('canvas')
    off.width = w
    off.height = h
    const octx = off.getContext('2d')
    if (octx) {
      const img = octx.createImageData(w, h)
      const buf = img.data
      // ObsPoints 每行为 [x, y1, y2, ...]，直接写入 RGBA 像素缓冲（#9aa7b8）
      for (const row of data.ObsPoints) {
        if (!Array.isArray(row) || row.length < 2) continue
        const px = Math.round((row[0] - minX) / res)
        if (px < 0 || px >= w) continue
        for (let i = 1; i < row.length; i++) {
          const py = Math.round((maxY - row[i]) / res)
          if (py >= 0 && py < h) {
            const idx = (py * w + px) * 4
            buf[idx] = 0x9a
            buf[idx + 1] = 0xa7
            buf[idx + 2] = 0xb8
            buf[idx + 3] = 0xff
          }
        }
      }
      octx.putImageData(img, 0, 0)
      mapCanvas = off
      mapMeta = { minX, maxY, res, w, h }
    }
  }

  // 目标点与路径点图
  const objs = data.Objs || {}
  if (Array.isArray(objs.GoalWithHeading)) {
    mapGoals = objs.GoalWithHeading.map((g: any) => {
      const p = parsePoseStr(g.pose)
      return { name: g.name || '', x: p.x, y: p.y }
    })
  }
  if (Array.isArray(objs.PathPoint)) {
    // 第一趟：收集节点与取/放货工艺库位元数据
    for (const pp of objs.PathPoint) {
      if (pp && pp.name) {
        const parsed = parsePoseWithYaw(pp.pose)
        const pt = parsed ? { x: parsed.x, y: parsed.y } : parsePoseStr(pp.pose)
        const yaw = parsed ? parsed.yaw : 0
        const craft = describePointCraft(findPointProfile(store.pointProfiles, pp.name))
        mapPathPts[pp.name] = pt
        mapPathNodes.push({
          name: pp.name,
          x: pt.x,
          y: pt.y,
          yaw,
          slot: pp.LiftWarehouse === true,
          craft
        })
      }
    }
    hasCraftSlots.value = mapPathNodes.some((n) => n.craft.isSlot)
    // 第二趟：基于 connections 生成边(缺失时回退 vertex 画直线)
    for (const pp of objs.PathPoint) {
      if (!pp || !pp.name) continue
      const a = mapPathPts[pp.name]
      if (!a) continue
      if (Array.isArray(pp.connections) && pp.connections.length > 0) {
        for (const con of pp.connections) {
          if (!con || !con.name) continue
          const b = mapPathPts[con.name]
          if (!b) continue
          const type = Number(con.type) || 0
          if (type === 1) {
            const x1 = Number(con.x1) || 0
            const y1 = Number(con.y1) || 0
            const x2 = Number(con.x2) || 0
            const y2 = Number(con.y2) || 0
            if (x1 === 0 && y1 === 0 && x2 === 0 && y2 === 0) {
              mapPathEdges.push({ a, b, bezier: false })
            } else {
              mapPathEdges.push({
                a,
                b,
                bezier: true,
                c1: { x: a.x + x1, y: a.y + y1 },
                c2: { x: a.x + x2, y: a.y + y2 }
              })
            }
          } else {
            mapPathEdges.push({ a, b, bezier: false })
          }
        }
      } else if (pp.vertex) {
        const neighbors = String(pp.vertex).trim().split(/\s+/)
        for (const nb of neighbors) {
          const b = mapPathPts[nb]
          if (b) mapPathEdges.push({ a, b, bezier: false })
        }
      }
    }
  }

  // 充电点位（车端 UMCL 使用 Objs.Dock，同时兼容 Objs.dock / Objs.ChargingPoint）
  const rawCharges: any[] = []
  for (const key of ['Dock', 'dock', 'ChargingPoint'] as const) {
    if (Array.isArray(objs[key])) rawCharges.push(...objs[key])
  }
  const seenCharge = new Set<string>()
  for (const item of rawCharges) {
    if (!item || typeof item !== 'object') continue
    const parsed = parsePoseWithYaw(item.pose)
    if (!parsed) continue
    const name = String(item.name || '').trim() || '充电点'
    const dedupKey = `${name}@${Math.round(parsed.x)},${Math.round(parsed.y)}`
    if (seenCharge.has(dedupKey)) continue
    seenCharge.add(dedupKey)
    const hasPathOverlap = mapPathNodes.some(
      (n) => Math.hypot(n.x - parsed.x, n.y - parsed.y) <= CHARGE_OVERLAP_MM
    )
    mapChargePoints.push({
      name,
      x: parsed.x,
      y: parsed.y,
      yaw: parsed.yaw,
      hasPathOverlap
    })
  }
  hasChargePoints.value = mapChargePoints.length > 0

  // 地图首次就绪且用户尚未手动交互时，套用初始视图（以车辆为中心）
  if (!userInteracted) initialView()
  scheduleRender(true)
}

watch(
  () => [store.map.name, store.map.data, store.mapVersion, store.pointProfilesVersion] as const,
  ([nextName], [prevName]) => {
    if (nextName && prevName && nextName !== prevName) {
      userInteracted = false
      initialScaleApplied = false
      centeredOnLivePose = false
      cancelAutoPreview()
    }
    buildMapCache()
  },
  { deep: false }
)

function centerWorld(): Point {
  if (followVehicle.value) {
    return { x: store.pose[0] + panX, y: store.pose[1] + panY }
  }
  return { x: panX, y: panY }
}

function worldToScreen(p: Point): Point {
  const c = cv.value!
  const cw = centerWorld()
  return {
    x: c.width / 2 + (p.x - cw.x) * scale.value,
    y: c.height / 2 - (p.y - cw.y) * scale.value
  }
}

function screenToWorld(sx: number, sy: number): Point {
  const c = cv.value!
  const cw = centerWorld()
  return {
    x: cw.x + (sx - c.width / 2) / scale.value,
    y: cw.y - (sy - c.height / 2) / scale.value
  }
}

function eventToCanvas(e: MouseEvent): Point {
  const rect = cv.value!.getBoundingClientRect()
  return { x: e.clientX - rect.left, y: e.clientY - rect.top }
}

function enterRelocate() {
  if (relocateMode.value) {
    exitRelocate()
    return
  }
  if (relocateBlockReason.value) return
  cancelAutoPreview()
  exitRouteNav()
  relocateMode.value = true
}

function exitRelocate() {
  relocateMode.value = false
  if (aimKind === 'relocate') aimKind = ''
  relocateDragging = false
  relocateStartScreen = null
  relocateStartWorld = null
  relocateGhost = null
  scheduleRender(true)
}

function enterRouteNav() {
  if (routeNavMode.value) {
    exitRouteNav()
    return
  }
  if (routeBlockReason.value) return
  exitRelocate()
  routeNavMode.value = true
}

function exitRouteNav() {
  routeNavMode.value = false
  if (aimKind === 'route') aimKind = ''
  relocateDragging = false
  relocateStartScreen = null
  relocateStartWorld = null
  relocateGhost = null
  scheduleRender(true)
}

function localizeErrorMessage(e: any): string {
  const data = e?.response?.data
  const code = data?.error
  if (typeof data?.message === 'string' && data.message.trim()) return data.message.trim()
  if (typeof code === 'string' && RELOCATE_ERRORS[code]) return RELOCATE_ERRORS[code]
  return '请求失败：' + (e?.message ? e.message : e)
}

/** 航向转弧度。真车 Jarvis pose.th 为度。 */
function poseYawToRad(th: number): number {
  if (!Number.isFinite(th)) return 0
  return (th * Math.PI) / 180
}

function vehicleToScreen(lx: number, ly: number, ox: number, oy: number, th: number): Point {
  return worldToScreen({
    x: ox + lx * Math.cos(th) - ly * Math.sin(th),
    y: oy + lx * Math.sin(th) + ly * Math.cos(th)
  })
}

function pathLocal(pts: [number, number][], ox: number, oy: number, th: number): Point[] {
  return pts.map(([lx, ly]) => vehicleToScreen(lx, ly, ox, oy, th))
}

function fillStroke(pts: Point[], fill: string, stroke: string, lineWidth: number) {
  if (!ctx || pts.length < 2) return
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  ctx.lineWidth = lineWidth
  ctx.beginPath()
  pts.forEach((p, i) => (i === 0 ? ctx!.moveTo(p.x, p.y) : ctx!.lineTo(p.x, p.y)))
  ctx.closePath()
  ctx.fillStyle = fill
  ctx.fill()
  ctx.strokeStyle = stroke
  ctx.stroke()
}

function fillCircleLocal(
  lx: number,
  ly: number,
  rMm: number,
  ox: number,
  oy: number,
  th: number,
  fill: string,
  stroke: string,
  lineWidth: number
) {
  if (!ctx) return
  const c = vehicleToScreen(lx, ly, ox, oy, th)
  const r = Math.max(2, rMm * scale.value)
  ctx.beginPath()
  ctx.arc(c.x, c.y, r, 0, Math.PI * 2)
  ctx.fillStyle = fill
  ctx.fill()
  ctx.lineWidth = lineWidth
  ctx.strokeStyle = stroke
  ctx.stroke()
}

function hasLivePose(): boolean {
  return store.poseKnown
}

// 单次回中到机器人当前位置，缩放与当前跟随模式保持不变
function recenter() {
  userInteracted = true
  centeredOnLivePose = true
  if (followVehicle.value) {
    panX = 0
    panY = 0
  } else {
    panX = store.pose[0]
    panY = store.pose[1]
  }
  scheduleRender(true)
}

// 切换「视角跟随」模式：开启时立刻锁定车辆中心并持续跟随；关闭时定格在当前视图中心不跳动
function toggleFollowVehicle() {
  userInteracted = true
  centeredOnLivePose = true
  if (followVehicle.value) {
    const c = centerWorld()
    followVehicle.value = false
    panX = c.x
    panY = c.y
    saveFollowPref(false)
  } else {
    followVehicle.value = true
    panX = 0
    panY = 0
    saveFollowPref(true)
  }
  scheduleRender(true)
}

function zoom(factor: number) {
  userInteracted = true
  scale.value = Math.min(2, Math.max(0.001, scale.value * factor))
  scheduleRender(true)
}

/** 结合地图尺寸计算合适的初始缩放，确保车辆与周边点位一眼可见 */
function computeInitialScale(): { value: number; fromMap: boolean } {
  const c = cv.value
  const pad = 40
  let minX: number | null = null
  let maxX: number | null = null
  let minY: number | null = null
  let maxY: number | null = null
  if (mapMeta) {
    minX = mapMeta.minX
    maxX = mapMeta.minX + mapMeta.w * mapMeta.res
    maxY = mapMeta.maxY
    minY = mapMeta.maxY - mapMeta.h * mapMeta.res
  } else if (store.map.data) {
    const data = store.map.data
    const minP = String(data.MinPose || '0 0')
      .trim()
      .split(/\s+/)
      .map((v: string) => parseFloat(v))
    const maxP = String(data.MaxPose || '0 0')
      .trim()
      .split(/\s+/)
      .map((v: string) => parseFloat(v))
    minX = minP[0]
    minY = minP[1]
    maxX = maxP[0]
    maxY = maxP[1]
  }
  if (
    minX != null &&
    maxX != null &&
    minY != null &&
    maxY != null &&
    isFinite(minX) &&
    isFinite(maxX) &&
    isFinite(minY) &&
    isFinite(maxY) &&
    maxX > minX &&
    maxY > minY &&
    c &&
    c.width > 0 &&
    c.height > 0
  ) {
    const worldW = maxX - minX
    const worldH = maxY - minY
    const sx = (c.width - pad * 2) / worldW
    const sy = (c.height - pad * 2) / worldH
    const fitScale = Math.min(sx, sy)
    return {
      value: Math.min(MAX_INITIAL_SCALE, Math.max(MIN_INITIAL_SCALE, fitScale)),
      fromMap: true
    }
  }
  return { value: INIT_SCALE, fromMap: false }
}

// 初始视图：直接以车辆为中心，避免大地图或离群点把车挤出可视区
function initialView() {
  const nextScale = computeInitialScale()
  scale.value = nextScale.value
  initialScaleApplied = nextScale.fromMap
  if (followVehicle.value) {
    panX = 0
    panY = 0
    centeredOnLivePose = true
  } else {
    panX = store.pose[0]
    panY = store.pose[1]
    centeredOnLivePose = hasLivePose()
  }
  scheduleRender(true)
}

function onWheel(e: WheelEvent) {
  e.preventDefault()
  hideCtxMenu()
  zoom(e.deltaY < 0 ? 1.1 : 1 / 1.1)
}

function onDown(e: MouseEvent) {
  if (e.button === 2) return // 右键不触发拖动
  hideCtxMenu()
  const replayPoint = hitTestReplayPoint(e.offsetX, e.offsetY)
  if (replayPoint) {
    emit('select-replay-point', replayPoint)
    return
  }
  if ((props.enableRelocate && relocateMode.value) || (props.enableRouteNav && routeNavMode.value)) {
    if (relocateMode.value ? relocateBlockReason.value : routeBlockReason.value) return
    aimKind = routeNavMode.value ? 'route' : 'relocate'
    const screen = eventToCanvas(e)
    const world = screenToWorld(screen.x, screen.y)
    relocateDragging = true
    relocateStartScreen = screen
    relocateStartWorld = world
    relocateGhost = { x: world.x, y: world.y, th: 0, aimed: false }
    scheduleRender(true)
    return
  }
  userInteracted = true
  dragging = true
  lastX = e.clientX
  lastY = e.clientY
}

function hitTestReplayPoint(px: number, py: number): ReplayPoint | null {
  const candidates = [...props.eventPoints, ...props.trajectory]
  let best = 10
  let hit: ReplayPoint | null = null
  for (const point of candidates) {
    const s = worldToScreen(point)
    const d = Math.hypot(s.x - px, s.y - py)
    if (d <= best) {
      best = d
      hit = point
    }
  }
  return hit
}

function onMove(e: MouseEvent) {
  if (relocateDragging && relocateStartScreen && relocateStartWorld) {
    const screen = eventToCanvas(e)
    const dist = Math.hypot(screen.x - relocateStartScreen.x, screen.y - relocateStartScreen.y)
    const aimed = dist >= MIN_RELOCATE_PX
    let th = 0
    if (aimed) {
      const world = screenToWorld(screen.x, screen.y)
      const dx = world.x - relocateStartWorld.x
      const dy = world.y - relocateStartWorld.y
      th = (Math.atan2(dy, dx) * 180) / Math.PI
    }
    relocateGhost = {
      x: relocateStartWorld.x,
      y: relocateStartWorld.y,
      th,
      aimed
    }
    scheduleRender(true)
    return
  }
  if (!dragging) return
  const dx = e.clientX - lastX
  const dy = e.clientY - lastY
  if (dx === 0 && dy === 0) return
  lastX = e.clientX
  lastY = e.clientY
  if (followVehicle.value) {
    // 拖动即脱离跟随，固定到当前中心
    const c = centerWorld()
    followVehicle.value = false
    panX = c.x
    panY = c.y
    saveFollowPref(false)
  }
  panX -= dx / scale.value
  panY += dy / scale.value
  scheduleRender(true)
}

async function onUp() {
  if (relocateDragging) {
    const ghost = relocateGhost
    const world = relocateStartWorld
    const kind = aimKind
    const blocked = kind === 'route' ? routeBlockReason.value : relocateBlockReason.value
    relocateDragging = false
    relocateGhost = null
    if (blocked) {
      ElMessage.warning(blocked)
      if (kind === 'route') exitRouteNav()
      else exitRelocate()
      return
    }
    if (!ghost?.aimed || !world) {
      ElMessage.warning('朝向没有定出来')
      if (kind === 'route') exitRouteNav()
      else exitRelocate()
      return
    }
    const body = {
      target: 'pose',
      poseX: Math.round(world.x),
      poseY: Math.round(world.y),
      poseTh: Math.round(ghost.th)
    }
    try {
      if (kind === 'route') {
        await control('route_nav', body)
        ElMessage.success('已下发自由导航')
      } else {
        await control('localize', body)
        ElMessage.success('已下发重定位')
      }
    } catch (e: any) {
      ElMessage.error(localizeErrorMessage(e))
    }
    if (kind === 'route') exitRouteNav()
    else exitRelocate()
    return
  }
  dragging = false
}

// 命中检测：返回距(px,py)最近且在半径内的路径点名称，否则 null
function hitTestPathNode(px: number, py: number): { name: string; slot: boolean } | null {
  let best = Infinity
  let hit: { name: string; slot: boolean } | null = null
  for (const n of mapPathNodes) {
    const s = worldToScreen(n)
    const d = Math.hypot(s.x - px, s.y - py)
    const limit = n.craft.isSlot ? NODE_HIT_RADIUS + 4 : NODE_HIT_RADIUS
    if (d <= limit && d < best) {
      best = d
      hit = { name: n.name, slot: n.slot }
    }
  }
  return hit
}

function hideCtxMenu() {
  ctxMenu.value.visible = false
}

function onContextMenu(e: MouseEvent) {
  e.preventDefault()
  const hit = hitTestPathNode(e.offsetX, e.offsetY)
  if (hit) {
    ctxMenu.value = { visible: true, x: e.offsetX, y: e.offsetY, name: hit.name, slot: hit.slot }
  } else {
    ctxMenu.value.visible = false
  }
}

async function onAutoDrive() {
  const name = ctxMenu.value.name
  hideCtxMenu()
  if (!name) return
  if (store.isManualMode) {
    ElMessage.warning('当前处于手动模式，请切回自动模式后再下发指令')
    return
  }
  try {
    const res = await control('autodrive', { goal_name: name })
    if (res && res.succeed) ElMessage.success('已下发到达: ' + name)
    else ElMessage.error('失败：' + (res && (res.message || res.error) ? res.message || res.error : '未知错误'))
  } catch (e: any) {
    ElMessage.error(localizeErrorMessage(e))
  }
}

async function onRouteSlot() {
  const name = ctxMenu.value.name
  const blocked = routeBlockReason.value
  hideCtxMenu()
  if (!name) return
  if (blocked) {
    ElMessage.warning(blocked)
    return
  }
  try {
    const res = await control('route_nav', { target: 'slot', goal_name: name })
    if (res && res.succeed) ElMessage.success('已下发规划入库: ' + name)
    else ElMessage.error('失败：' + (res && res.error ? res.error : '未知错误'))
  } catch (e: any) {
    ElMessage.error(localizeErrorMessage(e))
  }
}

function drawGrid(target: CanvasRenderingContext2D, w: number, h: number, cw: Point, sc: number) {
  const styles = typeof document !== 'undefined' ? getComputedStyle(document.documentElement) : null
  const mapBg = styles?.getPropertyValue('--hud-map-bg').trim() || '#090e1a'
  const mapGrid = styles?.getPropertyValue('--hud-map-grid').trim() || 'rgba(56,189,248,0.08)'
  target.fillStyle = mapBg
  target.fillRect(0, 0, w, h)
  const stepMm = 1000
  const stepPx = stepMm * sc
  if (stepPx < 6) return
  target.strokeStyle = mapGrid
  target.lineWidth = 1
  const startX = w / 2 - (cw.x % stepMm) * sc
  const startY = h / 2 + (cw.y % stepMm) * sc
  // 合并所有网格线为单次 stroke，减少 100+ 次独立路径开销
  target.beginPath()
  for (let x = ((startX % stepPx) + stepPx) % stepPx; x < w; x += stepPx) {
    target.moveTo(x, 0)
    target.lineTo(x, h)
  }
  for (let y = ((startY % stepPx) + stepPx) % stepPx; y < h; y += stepPx) {
    target.moveTo(0, y)
    target.lineTo(w, y)
  }
  target.stroke()
}

function drawMap(target: CanvasRenderingContext2D, w: number, h: number, cw: Point, sc: number) {
  if (!props.showMap) return
  const baseX = w / 2 - cw.x * sc
  const baseY = h / 2 + cw.y * sc
  const toSx = (wx: number) => baseX + wx * sc
  const toSy = (wy: number) => baseY - wy * sc

  // 障碍点云(离屏整体缩放绘制，仅在静态层重建时执行一次)
  if (mapCanvas && mapMeta) {
    const tlx = toSx(mapMeta.minX)
    const tly = toSy(mapMeta.maxY)
    const dw = mapMeta.w * mapMeta.res * sc
    const dh = mapMeta.h * mapMeta.res * sc
    target.imageSmoothingEnabled = false
    target.drawImage(mapCanvas, 0, 0, mapMeta.w, mapMeta.h, tlx, tly, dw, dh)
  }

  // 路径点拓扑边(直线/贝塞尔按样式合批绘制)
  if (mapPathEdges.length > 0) {
    let hasStraight = false
    let hasBezier = false
    for (const e of mapPathEdges) {
      if (e.bezier && e.c1 && e.c2) hasBezier = true
      else hasStraight = true
    }
    if (hasStraight) {
      target.strokeStyle = PATH_STRAIGHT_COLOR
      target.lineWidth = 1
      target.beginPath()
      for (const e of mapPathEdges) {
        if (e.bezier && e.c1 && e.c2) continue
        target.moveTo(toSx(e.a.x), toSy(e.a.y))
        target.lineTo(toSx(e.b.x), toSy(e.b.y))
      }
      target.stroke()
    }
    if (hasBezier) {
      target.strokeStyle = PATH_BEZIER_COLOR
      target.lineWidth = 2
      target.beginPath()
      for (const e of mapPathEdges) {
        if (!(e.bezier && e.c1 && e.c2)) continue
        target.moveTo(toSx(e.a.x), toSy(e.a.y))
        target.bezierCurveTo(
          toSx(e.c1.x),
          toSy(e.c1.y),
          toSx(e.c2.x),
          toSy(e.c2.y),
          toSx(e.b.x),
          toSy(e.b.y)
        )
      }
      target.stroke()
    }
  }

  // 路径点节点方块 + 名称（普通路径点底层绘制，已配取/放货工艺的库位点置顶突出）
  if (mapPathNodes.length > 0) {
    const half = PATH_NODE_SIZE / 2
    for (const n of mapPathNodes) {
      if (n.craft.isSlot) continue
      const sx = toSx(n.x)
      const sy = toSy(n.y)
      target.fillStyle = n.slot ? '#fb923c' : PATH_NODE_COLOR
      target.fillRect(sx - half, sy - half, PATH_NODE_SIZE, PATH_NODE_SIZE)
    }
    if (sc >= PATH_LABEL_MIN_SCALE) {
      target.fillStyle = PATH_NODE_TEXT_COLOR
      target.font = '11px sans-serif'
      for (const n of mapPathNodes) {
        if (n.craft.isSlot) continue
        target.fillText(n.name, toSx(n.x) + 6, toSy(n.y) - 6)
      }
    }
    for (const n of mapPathNodes) {
      if (!n.craft.isSlot) continue
      const sx = toSx(n.x)
      const sy = toSy(n.y)
      const yawDeg = (poseYawToRad(n.yaw) * 180) / Math.PI
      drawCanvasSlotMarker(target, sx, sy, yawDeg, n.craft, {
        light: false,
        compact: true
      })
      drawCanvasSlotLabel(target, sx, sy, n.name, n.craft, {
        light: false,
        compact: true,
        alias: sc >= PATH_LABEL_MIN_SCALE ? n.craft.firstAlias : ''
      })
    }
  }

  // 目标点
  if (mapGoals.length > 0) {
    target.fillStyle = '#a78bfa'
    target.font = '11px sans-serif'
    for (const g of mapGoals) {
      const sx = toSx(g.x)
      const sy = toSy(g.y)
      target.beginPath()
      target.arc(sx, sy, 4, 0, Math.PI * 2)
      target.fill()
      target.fillText(g.name, sx + 6, sy - 6)
    }
  }

  // 充电点位（Dock / ChargingPoint），始终可见并错开重合路径点标签
  if (mapChargePoints.length > 0) {
    target.save()
    for (const cp of mapChargePoints) {
      const sx = toSx(cp.x)
      const sy = toSy(cp.y)
      const rad = poseYawToRad(cp.yaw)

      // 朝向指示短线
      target.strokeStyle = CHARGE_POINT_RING
      target.lineWidth = 2
      target.beginPath()
      target.moveTo(sx, sy)
      target.lineTo(sx + Math.cos(rad) * 16, sy - Math.sin(rad) * 16)
      target.stroke()

      // 外圈柔和光晕
      target.fillStyle = 'rgba(34, 197, 94, 0.24)'
      target.beginPath()
      target.arc(sx, sy, 13, 0, Math.PI * 2)
      target.fill()

      // 充电点主体徽章
      target.fillStyle = CHARGE_POINT_COLOR
      target.strokeStyle = '#dcfce7'
      target.lineWidth = 1.6
      target.beginPath()
      target.arc(sx, sy, 8, 0, Math.PI * 2)
      target.fill()
      target.stroke()

      // 白色闪电图标
      target.fillStyle = '#ffffff'
      target.beginPath()
      target.moveTo(sx + 1.0, sy - 4.8)
      target.lineTo(sx - 3.0, sy + 0.5)
      target.lineTo(sx + 0.2, sy + 0.5)
      target.lineTo(sx - 1.0, sy + 4.8)
      target.lineTo(sx + 3.0, sy - 0.5)
      target.lineTo(sx - 0.2, sy - 0.5)
      target.closePath()
      target.fill()

      // 标签胶囊（重合路径点时置于下方，避免与路径点名称重叠）
      const label = `⚡ ${cp.name}`
      target.font = '600 11px sans-serif'
      const tw = target.measureText(label).width
      const padX = 5
      const boxW = tw + padX * 2
      const boxH = 17
      const bx = sx - boxW / 2
      const by = cp.hasPathOverlap ? sy + 12 : sy - 28
      target.fillStyle = 'rgba(5, 16, 10, 0.88)'
      target.strokeStyle = 'rgba(74, 222, 128, 0.72)'
      target.lineWidth = 1
      target.beginPath()
      target.roundRect(bx, by, boxW, boxH, 4)
      target.fill()
      target.stroke()
      target.fillStyle = '#bbf7d0'
      target.fillText(label, bx + padX, by + 12)
    }
    target.restore()
  }
}

function drawStaticLayer(c: HTMLCanvasElement, cw: Point, sc: number) {
  if (!ctx || c.width <= 0 || c.height <= 0) return
  const key = `${c.width}x${c.height}|${sc.toFixed(6)}|${Math.round(cw.x)}|${Math.round(cw.y)}|${mapCacheRev}|${props.showMap ? 1 : 0}|${consoleTheme.theme}`
  if (!staticCanvas) {
    staticCanvas = document.createElement('canvas')
    staticCtx = staticCanvas.getContext('2d')
  }
  if (staticCanvas && staticCtx) {
    if (key !== lastStaticKey) {
      if (staticCanvas.width !== c.width || staticCanvas.height !== c.height) {
        staticCanvas.width = c.width
        staticCanvas.height = c.height
      }
      drawGrid(staticCtx, c.width, c.height, cw, sc)
      drawMap(staticCtx, c.width, c.height, cw, sc)
      c.dataset.viewCx = String(Math.round(cw.x))
      c.dataset.viewCy = String(Math.round(cw.y))
      lastStaticKey = key
    }
    ctx.drawImage(staticCanvas, 0, 0)
  } else {
    drawGrid(ctx, c.width, c.height, cw, sc)
    drawMap(ctx, c.width, c.height, cw, sc)
    c.dataset.viewCx = String(Math.round(cw.x))
    c.dataset.viewCy = String(Math.round(cw.y))
  }
}

function drawPath() {
  if (!ctx || store.pathPoints.length === 0) return
  ctx.strokeStyle = '#38bdf8'
  ctx.lineWidth = 2
  ctx.beginPath()
  store.pathPoints.forEach((p, i) => {
    const s = worldToScreen(p)
    if (i === 0) ctx!.moveTo(s.x, s.y)
    else ctx!.lineTo(s.x, s.y)
  })
  ctx.stroke()
}

function drawRoutePlan() {
  if (!ctx || store.routePlan.points.length < 2) return
  ctx.strokeStyle = '#f59e0b'
  ctx.lineWidth = 3
  ctx.beginPath()
  store.routePlan.points.forEach((p, i) => {
    const s = worldToScreen(p)
    if (i === 0) ctx!.moveTo(s.x, s.y)
    else ctx!.lineTo(s.x, s.y)
  })
  ctx.stroke()
}

function drawReplayOverlays() {
  if (!ctx) return
  if (props.trajectory.length > 1) {
    ctx.strokeStyle = 'rgba(34,197,94,0.8)'
    ctx.lineWidth = 2
    ctx.beginPath()
    props.trajectory.forEach((p, i) => {
      const s = worldToScreen(p)
      if (i === 0) ctx!.moveTo(s.x, s.y)
      else ctx!.lineTo(s.x, s.y)
    })
    ctx.stroke()
  }
  if (props.eventPoints.length > 0) {
    ctx.fillStyle = '#ef4444'
    ctx.strokeStyle = '#fff'
    ctx.lineWidth = 1
    for (const p of props.eventPoints) {
      const s = worldToScreen(p)
      ctx.beginPath()
      ctx.arc(s.x, s.y, 4, 0, Math.PI * 2)
      ctx.fill()
      ctx.stroke()
    }
  }
}

// 与 mapEditorSession.convexHull 同算法：去重 + monotone chain，避免乱序 clearances 画出穿车对角线
function cross(origin: Point, left: Point, right: Point) {
  return (left.x - origin.x) * (right.y - origin.y) - (left.y - origin.y) * (right.x - origin.x)
}

function clearanceOutline(points: Point[]): Point[] {
  const unique = [
    ...new Map(
      points
        .filter((p) => Number.isFinite(p.x) && Number.isFinite(p.y))
        .map((p) => [`${p.x},${p.y}`, p] as const)
    ).values()
  ].sort((a, b) => (a.x === b.x ? a.y - b.y : a.x - b.x))
  if (unique.length <= 2) return unique
  const lower: Point[] = []
  const upper: Point[] = []
  for (const point of unique) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], point) <= 0) lower.pop()
    lower.push(point)
  }
  for (let i = unique.length - 1; i >= 0; i -= 1) {
    const point = unique[i]
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], point) <= 0) upper.pop()
    upper.push(point)
  }
  lower.pop()
  upper.pop()
  return [...lower, ...upper]
}

function drawClearances() {
  if (!ctx) return
  if (lastClearancesSrc !== store.clearances) {
    lastClearancesSrc = store.clearances
    cachedClearanceOutline = clearanceOutline(store.clearances)
  }
  const outline = cachedClearanceOutline
  if (outline.length < 2) return
  ctx.strokeStyle = '#f59e0b'
  ctx.lineWidth = 2
  ctx.beginPath()
  outline.forEach((p, i) => {
    const s = worldToScreen(p)
    if (i === 0) ctx!.moveTo(s.x, s.y)
    else ctx!.lineTo(s.x, s.y)
  })
  ctx.closePath()
  ctx.stroke()
}

// 基于避障参数(已保存值)绘制配置范围框：车体边缘外扩 min 距离，一圈虚线
function robotDims() {
  const robot = store.paramsInfo.robot || {}
  const num = (key: string) => Number(robot[key]?.default)
  const width = num('size_width')
  const front = num('size_length_front')
  const rear = num('size_length_rear')
  if (width > 0 && front > 0 && rear > 0) return { width, lengthFront: front, lengthRear: rear }
  const size = store.robotSize
  return {
    width: size.width || 600,
    lengthFront: size.length_front || size.length / 2 || 400,
    lengthRear: size.length_rear || size.length / 2 || 400
  }
}

function drawAvoidBox() {
  if (!ctx || !props.showAvoidBox) return
  const av = store.paramsInfo['avoid']
  if (!av) return
  const fmin = Number(av.clearance_front_min?.default)
  const bmin = Number(av.clearance_back_min?.default)
  const smin = Number(av.clearance_side_min?.default)
  if (!isFinite(fmin) || !isFinite(bmin) || !isFinite(smin)) return

  const [x, y, yaw] = store.pose
  const th = poseYawToRad(yaw)
  const dims = robotDims()
  const front = dims.lengthFront + fmin
  const rear = dims.lengthRear + bmin
  const halfW = dims.width / 2 + smin

  const corners: Point[] = [
    { x: front, y: halfW },
    { x: front, y: -halfW },
    { x: -rear, y: -halfW },
    { x: -rear, y: halfW }
  ]
  const screenPts = corners.map((c) => {
    const wx = x + c.x * Math.cos(th) - c.y * Math.sin(th)
    const wy = y + c.x * Math.sin(th) + c.y * Math.cos(th)
    return worldToScreen({ x: wx, y: wy })
  })

  ctx.setLineDash([6, 4])
  ctx.strokeStyle = '#e5e7eb'
  ctx.lineWidth = 2
  ctx.beginPath()
  screenPts.forEach((p, i) => {
    if (i === 0) ctx!.moveTo(p.x, p.y)
    else ctx!.lineTo(p.x, p.y)
  })
  ctx.closePath()
  ctx.stroke()
  ctx.setLineDash([])
}

function drawLaser(c: HTMLCanvasElement, cw: Point, sc: number) {
  if (!ctx || store.laserGroups.length === 0) return
  const w = c.width
  const h = c.height
  if (w <= 0 || h <= 0) return
  const gw = (w + 1) >> 1
  const gh = (h + 1) >> 1
  if (gw !== laserStampW || gh !== laserStampH) {
    laserStampW = gw
    laserStampH = gh
    laserStampBuf = new Uint32Array(gw * gh)
    laserStampGen = 0
  }
  const baseX = w / 2 - cw.x * sc
  const baseY = h / 2 + cw.y * sc
  const groups = store.laserGroups
  for (let i = 0; i < groups.length; i++) {
    const coords = groups[i].coords
    if (!coords || coords.length < 2) continue
    laserStampGen += 1
    if (laserStampGen >= 0x7ffffff0) {
      laserStampBuf.fill(0)
      laserStampGen = 1
    }
    const gen = laserStampGen
    ctx.fillStyle = LASER_COLORS[i % LASER_COLORS.length]
    ctx.beginPath()
    let drew = false
    for (let j = 0; j + 1 < coords.length; j += 2) {
      const sx = baseX + coords[j] * sc
      const sy = baseY - coords[j + 1] * sc
      if (sx < -2 || sx > w + 2 || sy < -2 || sy > h + 2) continue
      const cx = sx >> 1
      const cy = sy >> 1
      if (cx >= 0 && cx < gw && cy >= 0 && cy < gh) {
        const cell = cy * gw + cx
        if (laserStampBuf[cell] === gen) continue
        laserStampBuf[cell] = gen
      }
      ctx.rect(sx - 1, sy - 1, 2, 2)
      drew = true
    }
    if (drew) ctx.fill()
  }
}

function drawTop(x: number, y: number, th: number) {
  if (!ctx || !topImage) return false
  const dims = robotDims()
  const cz = topCenterZ(dims.lengthFront)
  const left = (TOP_VIEW.zMin - cz) * 1000
  const right = (TOP_VIEW.zMax - cz) * 1000
  const top = TOP_VIEW.xMax * 1000
  const bottom = TOP_VIEW.xMin * 1000
  const origin = vehicleToScreen(left, top, x, y, th)
  const across = vehicleToScreen(right, top, x, y, th)
  const down = vehicleToScreen(left, bottom, x, y, th)
  const width = topImage.naturalWidth || topImage.width
  const height = topImage.naturalHeight || topImage.height
  ctx.save()
  ctx.setTransform(
    (across.x - origin.x) / width,
    (across.y - origin.y) / width,
    (down.x - origin.x) / height,
    (down.y - origin.y) / height,
    origin.x,
    origin.y
  )
  ctx.drawImage(topImage, 0, 0)
  ctx.restore()
  return true
}

function drawRobot() {
  const [x, y, yaw] = store.pose
  drawRobotAt(x, y, yaw)
}

function drawGhost() {
  if (!ctx || !relocateGhost) return
  const ghost = relocateGhost
  ctx.save()
  ctx.globalAlpha = 0.45
  if (ghost.aimed) {
    drawRobotAt(ghost.x, ghost.y, ghost.th)
  } else {
    const center = worldToScreen({ x: ghost.x, y: ghost.y })
    ctx.fillStyle = '#bbf7d0'
    ctx.beginPath()
    ctx.arc(center.x, center.y, Math.max(2.2, scale.value * 60), 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
}

function drawRobotAt(x: number, y: number, yaw: number) {
  if (!ctx) return
  const th = poseYawToRad(yaw)
  if (drawTop(x, y, th)) {
    const center = worldToScreen({ x, y })
    ctx.fillStyle = '#bbf7d0'
    ctx.beginPath()
    ctx.arc(center.x, center.y, Math.max(2.2, scale.value * 60), 0, Math.PI * 2)
    ctx.fill()
    return
  }
  const dims = robotDims()
  const front = dims.lengthFront
  const rear = dims.lengthRear
  const halfW = dims.width / 2
  const lw = Math.max(1.4, scale.value * 40)
  const total = front + rear

  // 实物是无驾驶舱堆高 AGV：货叉朝工作端伸出，门架在中前，设备舱/雷达在车尾。
  // pose +x = 车尾配重侧；货叉在 -x。
  const forkLen = Math.min(Math.max(total * 0.42, 800), rear + front * 0.28)
  const tipX = -rear
  const mastX = tipX + forkLen
  const tailX = front
  const tineW = Math.min(Math.max(halfW * 0.12, 40), 90)
  const tineY = halfW * 0.42
  const mastT = Math.min(140, halfW * 0.38)

  // 底盘（门架到车尾，略宽）
  const chassis: [number, number][] = [
    [mastX - 30, halfW * 0.98],
    [tailX, halfW * 0.92],
    [tailX, -halfW * 0.92],
    [mastX - 30, -halfW * 0.98]
  ]
  fillStroke(pathLocal(chassis, x, y, th), 'rgba(30,41,59,0.72)', '#4ade80', lw)

  // 设备舱（雷达/电柜，车尾）
  const stackX0 = mastX + mastT + 40
  const stack: [number, number][] = [
    [stackX0, halfW * 0.7],
    [tailX - 40, halfW * 0.62],
    [tailX - 40, -halfW * 0.62],
    [stackX0, -halfW * 0.7]
  ]
  fillStroke(pathLocal(stack, x, y, th), 'rgba(51,65,85,0.85)', '#86efac', lw)

  // 门架（立柱俯视成一条宽带）
  const mastPts: [number, number][] = [
    [mastX, halfW * 0.95],
    [mastX + mastT, halfW * 0.88],
    [mastX + mastT, -halfW * 0.88],
    [mastX, -halfW * 0.95]
  ]
  fillStroke(pathLocal(mastPts, x, y, th), 'rgba(71,85,105,0.95)', '#a3e635', lw)

  // 两根货叉，尖端朝托盘/工作端
  for (const sign of [1, -1]) {
    const cy = sign * tineY
    const forkPts: [number, number][] = [
      [mastX, cy + tineW],
      [tipX + 50, cy + tineW * 0.7],
      [tipX, cy],
      [tipX + 50, cy - tineW * 0.7],
      [mastX, cy - tineW]
    ]
    fillStroke(pathLocal(forkPts, x, y, th), 'rgba(226,232,240,0.92)', '#f8fafc', lw)
  }

  const wheelFill = 'rgba(15,23,42,0.9)'
  const wheelStroke = '#94a3b8'
  fillCircleLocal(mastX + 50, halfW * 0.78, 90, x, y, th, wheelFill, wheelStroke, lw)
  fillCircleLocal(mastX + 50, -halfW * 0.78, 90, x, y, th, wheelFill, wheelStroke, lw)
  fillCircleLocal(tailX - 120, halfW * 0.55, 70, x, y, th, wheelFill, wheelStroke, lw)
  fillCircleLocal(tailX - 120, -halfW * 0.55, 70, x, y, th, wheelFill, wheelStroke, lw)

  // 顶部激光雷达（实物图车尾两侧）
  fillCircleLocal(tailX - 90, halfW * 0.28, 55, x, y, th, 'rgba(56,189,248,0.7)', '#7dd3fc', lw)
  fillCircleLocal(tailX - 90, -halfW * 0.28, 55, x, y, th, 'rgba(56,189,248,0.7)', '#7dd3fc', lw)

  const center = worldToScreen({ x, y })
  ctx.fillStyle = '#bbf7d0'
  ctx.beginPath()
  ctx.arc(center.x, center.y, Math.max(2.2, scale.value * 60), 0, Math.PI * 2)
  ctx.fill()
}

let lastRenderAt = 0
let pendingUrgent = false
let dirtyWhileHidden = false
let lastDrawnPose: [number, number, number] = [Number.NaN, Number.NaN, Number.NaN]

function isKioskMode(): boolean {
  return typeof document !== 'undefined' && document.documentElement.dataset.hmiKiosk === '1'
}

function telemetryRenderIntervalMs(): number {
  if (isKioskMode()) {
    const moving =
      Math.hypot(store.vel[0], store.vel[1]) > 0.02 || Math.abs(store.vel[2]) > 0.02
    return moving ? 160 : 300
  }
  return 100
}

function drawAutoPreview(c: HTMLCanvasElement, cw: Point, sc: number) {
  const cand = activeCandidate.value
  if (!ctx || !cand) return
  const pts = cand.previewPoints
  if (Array.isArray(pts) && pts.length >= 2) {
    const baseX = c.width / 2 - cw.x * sc
    const baseY = c.height / 2 + cw.y * sc
    ctx.save()
    ctx.fillStyle = '#22d3ee'
    ctx.beginPath()
    for (let i = 0; i + 1 < pts.length; i += 2) {
      const sx = baseX + pts[i] * sc
      const sy = baseY - pts[i + 1] * sc
      if (sx < -4 || sx > c.width + 4 || sy < -4 || sy > c.height + 4) continue
      ctx.rect(sx - 1.5, sy - 1.5, 3, 3)
    }
    ctx.fill()
    ctx.restore()
  }

  ctx.save()
  ctx.globalAlpha = 0.65
  drawRobotAt(cand.poseX, cand.poseY, cand.poseTh)
  ctx.globalAlpha = 1
  const center = worldToScreen({ x: cand.poseX, y: cand.poseY })
  const rad = poseYawToRad(cand.poseTh)
  ctx.strokeStyle = '#22d3ee'
  ctx.lineWidth = 2.5
  ctx.beginPath()
  ctx.arc(center.x, center.y, 12, 0, Math.PI * 2)
  ctx.moveTo(center.x, center.y)
  ctx.lineTo(center.x + Math.cos(rad) * 28, center.y - Math.sin(rad) * 28)
  ctx.stroke()
  ctx.restore()
}

function drawPalletOverlay() {
  const pd = visiblePallet.value
  if (!ctx || !pd) return

  // 1. 原始单帧观测散点（青色实心圆点，直观判断相机输出抖动/离群）
  if (pd.rawSamples.length > 0) {
    ctx.save()
    ctx.fillStyle = 'rgba(56, 189, 248, 0.72)'
    ctx.strokeStyle = 'rgba(14, 165, 233, 0.95)'
    ctx.lineWidth = 1
    for (const s of pd.rawSamples) {
      const sp = worldToScreen(s)
      ctx.beginPath()
      ctx.arc(sp.x, sp.y, 3.2, 0, Math.PI * 2)
      ctx.fill()
      ctx.stroke()
    }
    ctx.restore()
  }

  // 2. 最新原始单帧栈板虚影（若尚未 KF 融合，或与融合位姿对比）
  if (pd.rawPose) {
    const rawGeo = buildPalletGeometry(pd.rawPose, pd.palletWidth, pd.palletLength, 1400)
    const corners = rawGeo.corners.map((p) => worldToScreen(p))
    const fc = worldToScreen(rawGeo.frontCenter)
    const tip = worldToScreen(rawGeo.normalTip)
    ctx.save()
    ctx.setLineDash([4, 4])
    ctx.strokeStyle = pd.pose ? 'rgba(56, 189, 248, 0.65)' : 'rgba(56, 189, 248, 0.95)'
    ctx.fillStyle = pd.pose ? 'rgba(56, 189, 248, 0.08)' : 'rgba(56, 189, 248, 0.18)'
    ctx.lineWidth = 1.5
    ctx.beginPath()
    corners.forEach((p, idx) => (idx === 0 ? ctx!.moveTo(p.x, p.y) : ctx!.lineTo(p.x, p.y)))
    ctx.closePath()
    ctx.fill()
    ctx.stroke()
    ctx.setLineDash([])
    // 最新原始帧前沿中心与法向短线
    ctx.strokeStyle = '#38bdf8'
    ctx.beginPath()
    ctx.moveTo(fc.x, fc.y)
    ctx.lineTo(tip.x, tip.y)
    ctx.stroke()
    ctx.fillStyle = '#38bdf8'
    ctx.beginPath()
    ctx.arc(fc.x, fc.y, 3.5, 0, Math.PI * 2)
    ctx.fill()
    ctx.restore()
  }

  // 3. 控制器实际跟踪的参考线（p1 -> p2）
  if (pd.refLine) {
    const p1 = worldToScreen(pd.refLine[0])
    const p2 = worldToScreen(pd.refLine[1])
    ctx.save()
    ctx.setLineDash([8, 5])
    ctx.strokeStyle = '#facc15'
    ctx.lineWidth = 2.4
    ctx.beginPath()
    ctx.moveTo(p1.x, p1.y)
    ctx.lineTo(p2.x, p2.y)
    ctx.stroke()
    ctx.setLineDash([])
    // 起止点标记
    ctx.fillStyle = '#facc15'
    ctx.beginPath()
    ctx.arc(p1.x, p1.y, 3.5, 0, Math.PI * 2)
    ctx.arc(p2.x, p2.y, 4.5, 0, Math.PI * 2)
    ctx.fill()
    ctx.restore()
  }

  // 4. 融合后的栈板本体（以前沿面中心为基准：进叉前沿高亮 + 双插孔 + 外法线箭头 + 对中延长线）
  if (pd.pose) {
    const geo = buildPalletGeometry(pd.pose, pd.palletWidth, pd.palletLength, 2600)
    const corners = geo.corners.map((p) => worldToScreen(p))
    const frontA = worldToScreen(geo.frontEdge[0])
    const frontB = worldToScreen(geo.frontEdge[1])
    const fc = worldToScreen(geo.frontCenter)
    const tip = worldToScreen(geo.normalTip)
    const axisEnd = worldToScreen(geo.axisEnd)

    ctx.save()
    // 栈板中轴延长线（方便与车体货叉中心线目视对中）
    ctx.setLineDash([5, 5])
    ctx.strokeStyle = 'rgba(251, 191, 36, 0.55)'
    ctx.lineWidth = 1.6
    ctx.beginPath()
    ctx.moveTo(fc.x, fc.y)
    ctx.lineTo(axisEnd.x, axisEnd.y)
    ctx.stroke()
    ctx.setLineDash([])

    // 栈板矩形本体（未传 pallet_length 时用虚线边区分默认 1200mm 深度）
    const isFailed = pd.stage === 'Failed'
    ctx.fillStyle = isFailed
      ? 'rgba(248, 113, 113, 0.22)'
      : pd.active
        ? 'rgba(245, 158, 11, 0.28)'
        : 'rgba(245, 158, 11, 0.18)'
    ctx.strokeStyle = isFailed ? '#f87171' : '#f59e0b'
    ctx.lineWidth = 2
    if (geo.isDefaultDepth) ctx.setLineDash([6, 4])
    ctx.beginPath()
    corners.forEach((p, idx) => (idx === 0 ? ctx!.moveTo(p.x, p.y) : ctx!.lineTo(p.x, p.y)))
    ctx.closePath()
    ctx.fill()
    ctx.stroke()
    ctx.setLineDash([])

    // 两个货叉插孔示意区
    ctx.fillStyle = 'rgba(5, 8, 6, 0.62)'
    ctx.strokeStyle = isFailed ? 'rgba(248, 113, 113, 0.7)' : 'rgba(251, 191, 36, 0.72)'
    ctx.lineWidth = 1.2
    for (const pocket of geo.pockets) {
      const sp = pocket.map((p) => worldToScreen(p))
      ctx.beginPath()
      sp.forEach((p, idx) => (idx === 0 ? ctx!.moveTo(p.x, p.y) : ctx!.lineTo(p.x, p.y)))
      ctx.closePath()
      ctx.fill()
      ctx.stroke()
    }

    // 进叉前沿面加粗高亮实线
    ctx.strokeStyle = isFailed ? '#fca5a5' : '#fde047'
    ctx.lineWidth = 3.2
    ctx.beginPath()
    ctx.moveTo(frontA.x, frontA.y)
    ctx.lineTo(frontB.x, frontB.y)
    ctx.stroke()

    // 外法线朝向箭头
    ctx.strokeStyle = '#fde047'
    ctx.fillStyle = '#fde047'
    ctx.lineWidth = 2.2
    ctx.beginPath()
    ctx.moveTo(fc.x, fc.y)
    ctx.lineTo(tip.x, tip.y)
    ctx.stroke()
    const ang = Math.atan2(tip.y - fc.y, tip.x - fc.x)
    const headLen = 9
    ctx.beginPath()
    ctx.moveTo(tip.x, tip.y)
    ctx.lineTo(tip.x - headLen * Math.cos(ang - 0.45), tip.y - headLen * Math.sin(ang - 0.45))
    ctx.lineTo(tip.x - headLen * Math.cos(ang + 0.45), tip.y - headLen * Math.sin(ang + 0.45))
    ctx.closePath()
    ctx.fill()

    // 前沿面中心基准圆点
    ctx.fillStyle = '#ffffff'
    ctx.strokeStyle = isFailed ? '#ef4444' : '#f59e0b'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.arc(fc.x, fc.y, 4.5, 0, Math.PI * 2)
    ctx.fill()
    ctx.stroke()

    // 栈板标签胶囊
    const label = geo.isDefaultDepth
      ? `栈板 ${Math.round(geo.widthMm)}×${Math.round(geo.depthMm)}*(默认)`
      : `栈板 ${Math.round(geo.widthMm)}×${Math.round(geo.depthMm)}`
    ctx.font = '600 11px sans-serif'
    const tw = ctx.measureText(label).width
    const bx = fc.x - (tw + 10) / 2
    const by = fc.y - 26
    ctx.fillStyle = 'rgba(10, 12, 8, 0.88)'
    ctx.strokeStyle = isFailed ? 'rgba(248, 113, 113, 0.8)' : 'rgba(251, 191, 36, 0.85)'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.roundRect(bx, by, tw + 10, 18, 4)
    ctx.fill()
    ctx.stroke()
    ctx.fillStyle = isFailed ? '#fecaca' : '#fef08a'
    ctx.fillText(label, bx + 5, by + 13)
    ctx.restore()
  }
}

function paintFrame() {
  const c = cv.value
  if (!ctx || !c || c.width <= 0 || c.height <= 0) return
  const cw = centerWorld()
  const sc = scale.value
  drawStaticLayer(c, cw, sc)
  drawReplayOverlays()
  drawPath()
  drawRoutePlan()
  drawClearances()
  drawAvoidBox()
  drawLaser(c, cw, sc)
  drawPalletOverlay()
  drawRobot()
  drawAutoPreview(c, cw, sc)
  drawGhost()
  lastDrawnPose = [store.pose[0], store.pose[1], store.pose[2]]
}

function flushRender(now = 0) {
  raf = 0
  pendingUrgent = false
  lastRenderAt = now || performance.now()
  paintFrame()
}

function scheduleRender(urgent = false) {
  if (typeof document !== 'undefined' && document.hidden) {
    dirtyWhileHidden = true
    return
  }
  if (urgent) pendingUrgent = true
  if (raf) return
  const minInterval = pendingUrgent ? 33 : telemetryRenderIntervalMs()
  const elapsed = lastRenderAt ? performance.now() - lastRenderAt : minInterval
  const wait = Math.max(0, minInterval - elapsed)
  if (wait <= 4) {
    if (renderTimer) {
      clearTimeout(renderTimer)
      renderTimer = 0
    }
    raf = requestAnimationFrame(flushRender)
  } else if (urgent && renderTimer) {
    clearTimeout(renderTimer)
    renderTimer = window.setTimeout(() => {
      renderTimer = 0
      if (!raf) raf = requestAnimationFrame(flushRender)
    }, wait)
  } else if (!renderTimer) {
    renderTimer = window.setTimeout(() => {
      renderTimer = 0
      if (!raf) raf = requestAnimationFrame(flushRender)
    }, wait)
  }
}

function onVisibilityChange() {
  if (!document.hidden && dirtyWhileHidden) {
    dirtyWhileHidden = false
    scheduleRender(true)
  }
}

watch(() => store.laserVersion, () => scheduleRender(false))
watch(() => consoleTheme.theme, () => scheduleRender(true))
watch(
  () => [store.pose[0], store.pose[1], store.pose[2], store.poseKnown] as const,
  ([x, y, th]) => {
    if (!userInteracted && !centeredOnLivePose && hasLivePose()) {
      centeredOnLivePose = true
      if (!followVehicle.value) {
        panX = x
        panY = y
      }
      scheduleRender(true)
      return
    }
    const sc = scale.value
    const pxMoved =
      !Number.isFinite(lastDrawnPose[0]) ||
      Math.abs(x - lastDrawnPose[0]) * sc >= 0.5 ||
      Math.abs(y - lastDrawnPose[1]) * sc >= 0.5 ||
      Math.abs(th - lastDrawnPose[2]) >= 0.25
    if (pxMoved) scheduleRender(false)
  }
)
watch(
  () => [
    store.pathPoints,
    store.routePlan,
    store.palletDetect,
    store.palletDismissedKey,
    store.clearances,
    store.paramsInfo,
    store.robotSize
  ],
  () => scheduleRender(false)
)
watch(
  () => [props.showMap, props.showAvoidBox, props.trajectory, props.eventPoints],
  () => scheduleRender(true)
)

function resize() {
  const w = wrap.value
  const c = cv.value
  if (!w || !c) return
  if (c.width !== w.clientWidth || c.height !== w.clientHeight) {
    c.width = w.clientWidth
    c.height = w.clientHeight
    lastStaticKey = ''
    if (!userInteracted && !initialScaleApplied && c.width > 0 && c.height > 0) {
      initialView()
    } else {
      scheduleRender(true)
    }
  }
}

onMounted(() => {
  store.acquireLaser()
  vehicleTopImage()
    .then((image) => {
      topImage = image
      scheduleRender(true)
    })
    .catch(() => {
      topFailed = true
    })
  ctx = cv.value!.getContext('2d')
  resize()
  ro = new ResizeObserver(resize)
  if (wrap.value) ro.observe(wrap.value)
  const c = cv.value!
  c.addEventListener('wheel', onWheel, { passive: false })
  c.addEventListener('mousedown', onDown)
  c.addEventListener('contextmenu', onContextMenu)
  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseup', onUp)
  document.addEventListener('visibilitychange', onVisibilityChange)
  buildMapCache()
  if (!userInteracted) initialView()
  scheduleRender(true)
})

onBeforeUnmount(() => {
  canvasUnmounted = true
  autoLocSeq += 1
  store.releaseLaser()
  if (raf) {
    cancelAnimationFrame(raf)
    raf = 0
  }
  if (renderTimer) {
    clearTimeout(renderTimer)
    renderTimer = 0
  }
  if (ro && wrap.value) ro.unobserve(wrap.value)
  const c = cv.value
  if (c) {
    c.removeEventListener('wheel', onWheel)
    c.removeEventListener('mousedown', onDown)
    c.removeEventListener('contextmenu', onContextMenu)
  }
  window.removeEventListener('mousemove', onMove)
  window.removeEventListener('mouseup', onUp)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  if (mapCanvas) {
    mapCanvas.width = 0
    mapCanvas.height = 0
    mapCanvas = null
  }
  if (staticCanvas) {
    staticCanvas.width = 0
    staticCanvas.height = 0
    staticCanvas = null
    staticCtx = null
  }
})
</script>

<style scoped>
.canvas-wrap {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 240px;
  background: var(--hud-map-bg, #090e1a);
  border-radius: var(--hud-radius, 8px);
  overflow: hidden;
}
.canvas-el {
  display: block;
  width: 100%;
  height: 100%;
  cursor: grab;
}
.canvas-el:active {
  cursor: grabbing;
}
.canvas-el.relocate-cursor,
.canvas-el.relocate-cursor:active {
  cursor: crosshair;
}
.canvas-top-stack {
  position: absolute;
  top: 10px;
  left: 10px;
  right: 10px;
  z-index: 5;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
  pointer-events: none;
}
.canvas-toolbar {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
  max-width: 100%;
  pointer-events: auto;
}
.canvas-legend {
  position: absolute;
  left: 10px;
  bottom: 10px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 6px 8px;
  background: rgba(11, 16, 27, 0.82);
  border: 1px solid rgba(148, 163, 184, 0.24);
  border-radius: var(--hud-radius-sm, 4px);
}
@media (max-width: 767px) {
  .canvas-wrap {
    min-height: 0;
  }
  .canvas-top-stack {
    top: 8px;
    right: 8px;
    left: 8px;
    align-items: stretch;
  }
  .canvas-toolbar {
    justify-content: flex-start;
    gap: 4px;
  }
  .canvas-toolbar :deep(.el-button + .el-button) {
    margin-left: 0;
  }
  .canvas-legend {
    display: none;
  }
}
.loc-anomaly-bar,
.auto-preview-bar {
  align-self: center;
  width: min(520px, 100%);
  padding: 8px 12px;
  background: rgba(8, 12, 10, 0.92);
  border: 1px solid rgba(251, 191, 36, 0.65);
  border-radius: 6px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
  color: #e2e8f0;
  font-size: 12px;
  pointer-events: auto;
  box-sizing: border-box;
}
.loc-anomaly-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.loc-anomaly-bar.danger {
  border-color: rgba(248, 113, 113, 0.78);
  background: rgba(28, 10, 12, 0.93);
}
.loc-anomaly-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.loc-anomaly-body strong {
  color: #fbbf24;
  font-size: 13px;
}
.loc-anomaly-bar.danger .loc-anomaly-body strong {
  color: #f87171;
}
.loc-anomaly-body small {
  color: #94a3b8;
}
.auto-preview-bar {
  border-color: rgba(34, 211, 238, 0.75);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ap-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px;
}
.ap-head strong {
  color: #22d3ee;
  font-size: 13px;
}
.ap-meta {
  font-family: var(--hud-mono);
  font-size: 11px;
  color: #cbd5e1;
}
.ap-reason {
  color: #fde68a;
  line-height: 1.4;
}
.ap-cands {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.ap-cand-btn {
  padding: 3px 9px;
  border-radius: 4px;
  border: 1px solid rgba(148, 163, 184, 0.4);
  background: rgba(15, 23, 42, 0.8);
  color: #cbd5e1;
  font-size: 11px;
  cursor: pointer;
}
.ap-cand-btn.active {
  border-color: #22d3ee;
  background: rgba(34, 211, 238, 0.18);
  color: #67e8f9;
  font-weight: 700;
}
.ap-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.legend-item {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #e8f5e1;
  font-family: Consolas, 'SFMono-Regular', monospace;
  font-size: 12px;
  line-height: 1;
}
.legend-swatch {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  display: inline-block;
}
.legend-swatch.slot-swatch {
  border-radius: 3px;
  background: #ea580c;
  box-shadow: 0 0 0 1.5px #fdba74;
}
.legend-swatch.charge-swatch {
  border-radius: 50%;
  background: #10b981;
  box-shadow: 0 0 0 1.5px #dcfce7;
}
.legend-swatch.pallet-swatch {
  background: rgba(245, 158, 11, 0.85);
  box-shadow: 0 0 0 1px #fde047;
}
.legend-swatch.pallet-raw-swatch {
  border-radius: 50%;
  background: #38bdf8;
}
.legend-swatch.pallet-ref-swatch {
  height: 3px;
  background: #facc15;
}
.pallet-diag-bar {
  align-self: center;
  width: min(560px, 100%);
  padding: 6px 10px;
  background: rgba(12, 15, 10, 0.9);
  border: 1px solid rgba(245, 158, 11, 0.6);
  border-radius: 6px;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.42);
  color: #e2e8f0;
  font-size: 11px;
  font-family: Consolas, 'SFMono-Regular', monospace;
  pointer-events: auto;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.pallet-diag-bar.active {
  border-color: rgba(74, 222, 128, 0.7);
}
.pallet-diag-bar.failed {
  border-color: rgba(248, 113, 113, 0.78);
  background: rgba(28, 10, 12, 0.92);
}
.pd-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.pd-title {
  color: #fde047;
  font-size: 12px;
}
.pallet-diag-bar.failed .pd-title {
  color: #fca5a5;
}
.pd-chip {
  padding: 1px 5px;
  border-radius: 3px;
  background: rgba(245, 158, 11, 0.16);
  border: 1px solid rgba(245, 158, 11, 0.45);
  color: #fde68a;
  font-size: 10px;
}
.pd-chip.muted {
  background: rgba(148, 163, 184, 0.14);
  border-color: rgba(148, 163, 184, 0.35);
  color: #cbd5e1;
}
.pd-chip.sync-ok {
  background: rgba(34, 197, 94, 0.16);
  border-color: rgba(74, 222, 128, 0.5);
  color: #86efac;
}
.pd-chip.sync-warn {
  background: rgba(245, 158, 11, 0.18);
  border-color: rgba(251, 191, 36, 0.55);
  color: #fde68a;
}
.pd-chip.sync-bad {
  background: rgba(239, 68, 68, 0.22);
  border-color: rgba(248, 113, 113, 0.72);
  color: #fecaca;
}
.pd-metrics {
  color: #cbd5e1;
  line-height: 1.45;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.pd-metrics strong.ok {
  color: #4ade80;
}
.pd-metrics strong.warn {
  color: #fbbf24;
}
.pd-metrics strong.bad {
  color: #f87171;
}
.ctx-menu {
  position: absolute;
  z-index: 20;
  background: var(--hud-surface-2, rgba(17, 24, 39, 0.96));
  border: 1px solid var(--hud-line-strong);
  border-radius: var(--hud-radius-sm, 6px);
  box-shadow: var(--hud-shadow, 0 8px 24px rgba(0, 0, 0, 0.32));
  padding: 4px;
  min-width: 96px;
}
.ctx-menu-item {
  padding: 6px 10px;
  color: var(--hud-text);
  font-size: 13px;
  cursor: pointer;
  border-radius: var(--hud-radius-sm, 4px);
}
.ctx-menu-item:hover {
  background: var(--hud-accent-soft);
  color: var(--hud-accent);
}
</style>
