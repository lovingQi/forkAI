<template>
  <div class="flow-editor" :class="{ 'is-hmi': isHmi }" data-testid="flow-workspace">
    <div class="topbar">
      <el-button v-if="showBackBtn" :size="ctrlSize" @click="goBack">返回</el-button>
      <el-input
        v-model="flowName"
        placeholder="流程名（支持中文）"
        :size="ctrlSize"
        class="name-field"
        :disabled="engineBusy"
      />
      <el-tag v-if="isDirty" type="warning" size="small" effect="plain">未保存</el-tag>
      <el-button :size="ctrlSize" @click="onNew" :disabled="engineBusy">新建</el-button>
      <el-select
        v-model="selectedFlowId"
        placeholder="加载已有流程"
        :size="ctrlSize"
        class="load-select"
        :disabled="engineBusy"
        @change="onLoad"
      >
        <el-option v-for="f in flowList" :key="f.id" :label="`${f.name}（${f.nodes}节点）`" :value="f.id" />
      </el-select>

      <el-dropdown trigger="click" :disabled="engineBusy" @command="onApplyTemplate">
        <el-button :size="ctrlSize" :disabled="engineBusy">模板</el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item v-for="tpl in FLOW_TEMPLATES" :key="tpl.id" :command="tpl.id">
              <div class="tpl-opt">
                <strong>{{ tpl.label }}</strong>
                <span>{{ tpl.desc }}</span>
              </div>
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>

      <el-dropdown trigger="click" :disabled="engineBusy || !flowList.length" @command="onAppendFlow">
        <el-button :size="ctrlSize" :disabled="engineBusy || !flowList.length" data-testid="flow-append-btn">
          载入组合
        </el-button>
        <template #dropdown>
          <el-dropdown-menu data-testid="flow-append-menu">
            <el-dropdown-item
              v-for="f in flowList"
              :key="`append-${f.id}`"
              :command="f.id"
              :data-testid="`flow-append-item-${f.id}`"
            >
              <div class="tpl-opt">
                <strong>{{ f.name }}</strong>
                <span>{{ f.nodes }} 节点 · 载入并追加到当前画布</span>
              </div>
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>

      <el-button :size="ctrlSize" type="primary" @click="onSave" :disabled="engineBusy">保存</el-button>
      <el-button :size="ctrlSize" @click="onSaveAs" :disabled="engineBusy || !nodes.length">另存为</el-button>
      <el-button :size="ctrlSize" type="danger" plain @click="onDelete" :disabled="engineBusy || !flowId">删除</el-button>

      <el-divider direction="vertical" />

      <el-button :size="ctrlSize" @click="undo" :disabled="engineBusy || !canUndo" title="撤销 (Ctrl+Z)">撤销</el-button>
      <el-button :size="ctrlSize" @click="redo" :disabled="engineBusy || !canRedo" title="重做 (Ctrl+Y)">重做</el-button>
      <el-button :size="ctrlSize" @click="onAutoLayout" :disabled="engineBusy || !nodes.length" title="一键水平对齐排版">
        自动排版
      </el-button>
      <el-checkbox v-model="autoChain" :size="ctrlSize" :disabled="engineBusy" class="inline-chk">
        自动串联
      </el-checkbox>

      <!-- 循环配置：首尾相接形成环后自动显示 -->
      <div v-if="hasLoop" class="loop-cfg">
        <span class="loop-badge">↻ 循环</span>
        <el-radio-group v-model="loopMode" :size="ctrlSize" :disabled="engineBusy">
          <el-radio-button value="infinite">无限</el-radio-button>
          <el-radio-button value="count">限次</el-radio-button>
        </el-radio-group>
        <el-input-number
          v-if="loopMode === 'count'"
          v-model="loopCount"
          :min="1"
          :max="999"
          :controls="false"
          :size="ctrlSize"
          style="width: 64px"
          :disabled="engineBusy"
        />
        <span v-if="loopMode === 'count'" class="loop-unit">轮</span>
      </div>

      <el-button
        v-if="totalWarnings > 0"
        :size="ctrlSize"
        type="warning"
        plain
        @click="jumpToNextWarning"
      >
        告警 {{ totalWarnings }}
      </el-button>

      <el-divider direction="vertical" />

      <el-button :size="ctrlSize" type="success" @click="onStart" :disabled="engineBusy || !nodes.length">执行</el-button>
      <el-button :size="ctrlSize" type="warning" @click="onPause" :disabled="session.flowStatus !== 'running'">暂停</el-button>
      <el-button :size="ctrlSize" type="warning" plain @click="onResume" :disabled="session.flowStatus !== 'paused'">继续</el-button>
      <el-button
        v-if="engineBusy && session.flowIsLoop"
        :size="ctrlSize"
        :type="session.flowStopAfterRound ? 'warning' : 'info'"
        :plain="!session.flowStopAfterRound"
        @click="onToggleStopAfterRound"
      >
        {{ session.flowStopAfterRound ? '已设本轮后停' : '本轮后停' }}
      </el-button>
      <el-button :size="ctrlSize" type="danger" @click="onCancel" :disabled="!engineBusy">取消</el-button>
      <el-tag :type="statusTagType" size="small" effect="dark">{{ statusDisplayText }}</el-tag>

      <div v-if="runMetaText" class="run-meta">
        <span>{{ runMetaText }}</span>
        <el-checkbox v-model="followActive" size="small" class="inline-chk">跟随</el-checkbox>
      </div>
    </div>

    <div class="body">
      <div class="palette">
        <div class="palette-title">节点（点选 / 拖入）</div>
        <el-button
          v-for="t in NODE_TYPE_LIST"
          :key="t.type"
          :size="ctrlSize"
          class="palette-btn"
          :disabled="engineBusy"
          :draggable="!engineBusy"
          @dragstart="onPaletteDragStart($event, t.type)"
          @dragend="onPaletteDragEnd"
          @click="addNode(t.type)"
        >
          {{ t.label }}
        </el-button>
        <div class="palette-tip">
          拖到连线上可自动插入两节点之间；尾节点连回起点可组成循环任务
        </div>
      </div>

      <div
        class="canvas"
        data-no-drag-scroll
        @dragover.prevent="onCanvasDragOver"
        @dragleave="onCanvasDragLeave"
        @drop.prevent="onCanvasDrop"
      >
        <VueFlow
          :id="flowCanvasId"
          v-model:nodes="nodes"
          v-model:edges="edges"
          class="vue-flow"
          :min-zoom="0.25"
          :max-zoom="1.6"
          :default-viewport="{ x: 0, y: 0, zoom: 1 }"
          :nodes-draggable="!engineBusy"
          :nodes-connectable="!engineBusy"
          :edges-updatable="false"
          :delete-key-code="null"
          @connect="onConnect"
          @node-click="onNodeClick"
          @node-drag-start="onNodeDragStart"
          @node-drag="onNodeDrag"
          @node-drag-stop="onNodeDragStop"
          @pane-click="selectedId = ''"
        >
          <Background :pattern-color="bgPatternColor" :gap="16" />
          <Controls />
          <template #node-task="nodeProps">
            <TaskNode
              v-bind="nodeProps"
              :theme-variant="variant"
              :is-entry="nodeProps.id === effectiveEntryId"
              :warnings="nodeWarningsMap[nodeProps.id] || []"
              :live-status="isActiveFlow ? session.flowNodeStates[nodeProps.id] || 'pending' : 'pending'"
              :failure="isActiveFlow ? session.flowNodeFailures[nodeProps.id] || null : null"
            />
          </template>
          <template #edge-flow="edgeProps">
            <FlowEdge
              v-bind="edgeProps"
              :theme-variant="variant"
              :is-loop-back="loopBackEdgeIds.has(edgeProps.id)"
              :drop-target="edgeProps.id === hoveredEdgeId"
              :disabled="engineBusy"
              :max-iterations="loopMode === 'count' ? loopCount : 0"
              @toggle="handleToggleEdge"
              @delete="handleDeleteEdge"
            />
          </template>
        </VueFlow>
      </div>

      <div class="side">
        <NodePanel
          :theme-variant="variant"
          :node="selectedNode"
          :schemas="schemas"
          :disabled="engineBusy"
          :is-entry="!!selectedNode && selectedNode.id === effectiveEntryId"
          :map-points="mapPoints"
          :lift-limits="liftLimits"
          :extend-limits="extendLimits"
          :warnings="selectedNode ? nodeWarningsMap[selectedNode.id] || [] : []"
          :failure="selectedNode && isActiveFlow ? session.flowNodeFailures[selectedNode.id] || null : null"
          @update-params="onUpdateParams"
          @set-entry="onSetEntry"
          @duplicate-node="onDuplicateNode"
          @delete-node-stitch="onDeleteNodeStitch"
        />
      </div>
    </div>

    <HmiPasswordModal
      v-if="isHmi"
      :open="pwdModalOpen"
      @unlocked="onPwdResolved(true)"
      @cancel="onPwdResolved(false)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { VueFlow, useVueFlow } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'
import TaskNode from '@/components/flow/TaskNode.vue'
import FlowEdge from '@/components/flow/FlowEdge.vue'
import NodePanel from '@/components/flow/NodePanel.vue'
import HmiPasswordModal from '@/hmi/components/HmiPasswordModal.vue'
import {
  FLOW_TEMPLATES,
  NODE_TYPE_LABELS,
  NODE_TYPE_LIST,
  validateNodeParams
} from '@/components/flow/flowParamMeta'
import { consoleErrorMessage } from '@/api/console'
import {
  cancelFlow,
  createFlow,
  deleteFlow,
  getEngineStatus,
  getFlow,
  getTaskSchemas,
  listFlows,
  pauseFlow,
  resumeFlow,
  startFlow,
  stopFlowAfterRound,
  updateFlow,
  type FlowDef,
  type FlowSummary,
  type NodeSchema
} from '@/api/flows'
import { useSessionStore } from '@/stores/session'
import { useRobotStore } from '@/stores/robot'
import { useConsoleStore } from '@/stores/console'
import { useHmiStore } from '@/hmi/stores/hmi'

const props = withDefaults(
  defineProps<{
    variant?: 'web' | 'hmi'
    initialFlowId?: string
    showBack?: boolean
    confirmBeforeStart?: boolean
  }>(),
  {
    variant: 'web',
    initialFlowId: '',
    showBack: undefined,
    confirmBeforeStart: undefined
  }
)

const isHmi = computed(() => props.variant === 'hmi')
const showBackBtn = computed(() => (props.showBack !== undefined ? props.showBack : !isHmi.value))
const needStartConfirm = computed(() =>
  props.confirmBeforeStart !== undefined ? props.confirmBeforeStart : isHmi.value
)
const ctrlSize = computed<'small' | 'default'>(() => (isHmi.value ? 'default' : 'small'))
const flowCanvasId = props.variant === 'hmi' ? 'forkai-flow-hmi' : 'forkai-flow'

const session = useSessionStore()
const robot = useRobotStore()
const consoleStore = useConsoleStore()
const hmi = useHmiStore()
const { screenToFlowCoordinate, fitView, setCenter, findNode } = useVueFlow(flowCanvasId)

const bgPatternColor = computed(() => {
  if (!isHmi.value) return 'rgba(182,255,59,0.15)'
  return hmi.settings.theme === 'dark' ? 'rgba(148,163,184,0.2)' : 'rgba(15,29,54,0.14)'
})

const flowId = ref('')
const flowName = ref('')
const flowList = ref<FlowSummary[]>([])
const selectedFlowId = ref('')
const nodes = ref<any[]>([])
const edges = ref<any[]>([])
const selectedId = ref('')
const entryNodeId = ref('')
const loopMode = ref<'infinite' | 'count'>('infinite')
const loopCount = ref(3)
const autoChain = ref(true)
const followActive = ref(true)
const schemas = ref<Record<string, NodeSchema>>({})
const hoveredEdgeId = ref('')
const draggingPaletteType = ref('')
let nodeSeq = 1
let draggingMoved = false
let dragStartSnap: Snapshot | null = null
let lastParamPushTs = 0
let lastParamNodeId = ''
const preservedFlowExtras = ref<{
  meta?: Record<string, any>
  parallel_groups?: string[][]
  options?: Record<string, any>
}>({})

// ---- 撤销 / 重做 ----
interface Snapshot {
  entryNodeId: string
  loopMode: 'infinite' | 'count'
  loopCount: number
  nodes: { id: string; taskType: string; params: Record<string, any>; position: { x: number; y: number } }[]
  edges: { from: string; to: string; on: 'success' | 'fail' }[]
}
const undoStack = ref<Snapshot[]>([])
const redoStack = ref<Snapshot[]>([])
const savedFingerprint = ref('')
const canUndo = computed(() => undoStack.value.length > 0)
const canRedo = computed(() => redoStack.value.length > 0)

function captureSnapshot(): Snapshot {
  return {
    entryNodeId: entryNodeId.value,
    loopMode: loopMode.value,
    loopCount: loopCount.value,
    nodes: nodes.value.map((n) => ({
      id: n.id,
      taskType: n.data.taskType,
      params: JSON.parse(JSON.stringify(n.data.params || {})),
      position: { x: Math.round(n.position.x), y: Math.round(n.position.y) }
    })),
    edges: edges.value.map((e) => ({
      from: e.source,
      to: e.target,
      on: (e.data?.on || 'success') as 'success' | 'fail'
    }))
  }
}

function fingerprint(): string {
  return JSON.stringify({ flowName: flowName.value, ...captureSnapshot() })
}

const isDirty = computed(() => {
  if (!nodes.value.length && !flowName.value.trim() && !flowId.value) return false
  return fingerprint() !== savedFingerprint.value
})

function pushHistory(snap?: Snapshot) {
  undoStack.value.push(snap || captureSnapshot())
  if (undoStack.value.length > 50) undoStack.value.shift()
  redoStack.value = []
}

function restoreSnapshot(snap: Snapshot) {
  entryNodeId.value = snap.entryNodeId
  loopMode.value = snap.loopMode
  loopCount.value = snap.loopCount
  nodes.value = snap.nodes.map((n) => ({
    id: n.id,
    type: 'task',
    position: { ...n.position },
    data: {
      taskType: n.taskType,
      label: NODE_TYPE_LABELS[n.taskType] || n.taskType,
      params: JSON.parse(JSON.stringify(n.params || {})),
      status: session.flowNodeStates[n.id] || 'pending',
      isEntry: false,
      warnings: [],
      failure: session.flowNodeFailures[n.id] || null
    }
  }))
  edges.value = snap.edges.map((e) => makeEdge(e.from, e.to, e.on))
  syncSeqFromNodes()
  if (selectedId.value && !nodes.value.some((n) => n.id === selectedId.value)) {
    selectedId.value = ''
  }
}

function undo() {
  if (!undoStack.value.length || engineBusy.value) return
  redoStack.value.push(captureSnapshot())
  const snap = undoStack.value.pop()!
  restoreSnapshot(snap)
}

function redo() {
  if (!redoStack.value.length || engineBusy.value) return
  undoStack.value.push(captureSnapshot())
  const snap = redoStack.value.pop()!
  restoreSnapshot(snap)
}

function syncSeqFromNodes() {
  let maxN = nodes.value.length
  for (const n of nodes.value) {
    const m = /^n(\d+)$/.exec(String(n.id))
    if (m) maxN = Math.max(maxN, Number(m[1]))
  }
  nodeSeq = maxN + 1
}

// ---- 车端地图点位与货叉量程 ----
const mapPoints = computed<string[]>(() => {
  const list = robot.map?.data?.Objs?.PathPoint
  const found = Array.isArray(list) ? list.map((p: any) => String(p?.name || '')).filter(Boolean) : []
  return [...new Set(found)].sort((a, b) => a.localeCompare(b, 'zh', { numeric: true }))
})

const liftLimits = computed(() => {
  const down = Number(robot.forkInfo?.fork_down)
  const up = Number(robot.forkInfo?.fork_up)
  if (Number.isFinite(down) && Number.isFinite(up) && up > 0 && down >= 0 && down < up) {
    return { min: Math.round(down), max: Math.round(up) }
  }
  return {
    min: consoleStore.status?.limits?.forkLift?.min ?? 75,
    max: consoleStore.status?.limits?.forkLift?.max ?? 210
  }
})

const extendLimits = computed(() => {
  const cap = consoleStore.status?.limits?.forkExtend?.max ?? 640
  const reported = Number(robot.forkInfo?.fork_max_dis)
  const max = Number.isFinite(reported) && reported > 0 ? Math.min(Math.round(reported), cap) : cap
  return { min: consoleStore.status?.limits?.forkExtend?.min ?? 0, max }
})

// ---- 引擎态 & 计时器 (B9) ----
const engineBusy = computed(() => ['running', 'paused'].includes(session.flowStatus))
const isActiveFlow = computed(() => !!flowId.value && session.flowId === flowId.value)
const selectedNode = computed(() => nodes.value.find((n) => n.id === selectedId.value) || null)

const statusTagType = computed(() => {
  switch (session.flowStatus) {
    case 'running':
      return 'primary'
    case 'paused':
      return 'warning'
    case 'succeeded':
      return 'success'
    case 'failed':
      return 'danger'
    default:
      return 'info'
  }
})

const statusDisplayText = computed(() => {
  if (!isHmi.value) return session.flowStatus
  const map: Record<string, string> = {
    idle: '空闲',
    running: '运行中',
    paused: '已暂停',
    succeeded: '已完成',
    failed: '失败',
    cancelled: '已取消'
  }
  return map[session.flowStatus] || session.flowStatus
})

const nowTick = ref(Date.now())
let tickTimer: number | null = null

const runMetaText = computed(() => {
  if (!isActiveFlow.value) return ''
  if (!engineBusy.value && !['succeeded', 'failed'].includes(session.flowStatus)) return ''
  if (!nodes.value.length) return ''
  const parts: string[] = []
  if (session.flowIsLoop && session.flowIteration > 0) {
    parts.push(
      session.flowMaxIterations > 0
        ? `第 ${session.flowIteration}/${session.flowMaxIterations} 轮`
        : `第 ${session.flowIteration} 轮 · ∞`
    )
  }
  const total = nodes.value.length
  const doneCount = nodes.value.filter((n) => session.flowNodeStates[n.id] === 'succeeded').length
  const activeIdx = nodes.value.findIndex((n) => n.id === session.currentNodeId)
  if (activeIdx >= 0) {
    parts.push(`步骤 ${activeIdx + 1}/${total}`)
  } else if (doneCount > 0) {
    parts.push(`完成 ${doneCount}/${total}`)
  }
  if (engineBusy.value && session.flowStartedTs > 0) {
    const sec = Math.max(0, Math.floor((nowTick.value - session.flowStartedTs) / 1000))
    const mm = String(Math.floor(sec / 60)).padStart(2, '0')
    const ss = String(sec % 60).padStart(2, '0')
    parts.push(`${mm}:${ss}`)
  }
  return parts.join(' · ')
})

// ---- 入口节点 & 循环回边检测 ----
const effectiveEntryId = computed(() => {
  if (!nodes.value.length) return ''
  const idSet = new Set(nodes.value.map((n) => n.id))
  if (entryNodeId.value && idSet.has(entryNodeId.value)) return entryNodeId.value
  const indeg: Record<string, number> = {}
  for (const e of edges.value) {
    indeg[e.target] = (indeg[e.target] || 0) + 1
  }
  const zeroIn = nodes.value.filter((n) => !indeg[n.id])
  if (zeroIn.length === 1) return zeroIn[0].id
  return nodes.value[0].id
})

const loopBackEdgeIds = computed<Set<string>>(() => {
  const result = new Set<string>()
  const start = effectiveEntryId.value
  if (!start || !nodes.value.length) return result

  const outMap = new Map<string, any[]>()
  for (const e of edges.value) {
    if (!outMap.has(e.source)) outMap.set(e.source, [])
    outMap.get(e.source)!.push(e)
  }

  const color = new Map<string, number>() // 0=white, 1=gray, 2=black
  const dfs = (u: string) => {
    color.set(u, 1)
    for (const e of outMap.get(u) || []) {
      const c = color.get(e.target) || 0
      if (c === 1) {
        result.add(e.id)
      } else if (c === 0) {
        dfs(e.target)
      }
    }
    color.set(u, 2)
  }
  dfs(start)
  for (const n of nodes.value) {
    if (!color.get(n.id)) dfs(n.id)
  }
  return result
})

const hasLoop = computed(() => loopBackEdgeIds.value.size > 0)

// ---- 节点实时参数校验 (A6) ----
const nodeWarningsMap = computed<Record<string, string[]>>(() => {
  const out: Record<string, string[]> = {}
  for (const n of nodes.value) {
    out[n.id] = validateNodeParams(
      n.data.taskType,
      n.data.params || {},
      schemas.value,
      mapPoints.value,
      liftLimits.value,
      extendLimits.value
    )
  }
  return out
})

const totalWarnings = computed(() =>
  Object.values(nodeWarningsMap.value).reduce((sum, list) => sum + list.length, 0)
)

/** 安全/硬性阻断错误（不含离线/模拟地图点位名称提示）：缺失必填项、超机械行程、wait 越界。 */
const blockingSafetyWarnings = computed(() => {
  const out: string[] = []
  for (const n of nodes.value) {
    for (const w of nodeWarningsMap.value[n.id] || []) {
      if (!w.includes('不在当前地图中')) {
        out.push(`${n.id}(${n.data?.label || n.data?.taskType}): ${w}`)
      }
    }
  }
  return out
})

let warnCursor = 0
function jumpToNextWarning() {
  const badIds = nodes.value.filter((n) => (nodeWarningsMap.value[n.id] || []).length > 0).map((n) => n.id)
  if (!badIds.length) return
  const targetId = badIds[warnCursor % badIds.length]
  warnCursor += 1
  selectedId.value = targetId
  centerOnNode(targetId)
}

function centerOnNode(nid: string) {
  const n = nodes.value.find((item) => item.id === nid)
  if (!n) return
  void setCenter(n.position.x + 95, n.position.y + 30, { duration: 300 })
}

// ---- 边构造 ----
function makeEdge(source: string, target: string, on: 'success' | 'fail') {
  return {
    id: `e-${source}-${target}-${on}`,
    type: 'flow',
    source,
    target,
    animated: on === 'fail',
    data: { on }
  }
}

// ---- 节点与连线基础操作 ----
function defaultParams(type: string) {
  const out: Record<string, any> = {}
  const ps = schemas.value[type]?.params || {}
  for (const [k, spec] of Object.entries(ps)) {
    if (spec.default !== undefined) out[k] = spec.default
  }
  return out
}

function outEdgeCount(sourceId: string, on: string, excludeEdgeId?: string) {
  return edges.value.filter(
    (e) => e.id !== excludeEdgeId && e.source === sourceId && e.data?.on === on
  ).length
}

function createNodeObject(type: string, position: { x: number; y: number }, params?: Record<string, any>) {
  const id = `n${nodeSeq++}`
  return {
    id,
    type: 'task',
    position,
    data: {
      taskType: type,
      label: NODE_TYPE_LABELS[type] || type,
      params: params ? JSON.parse(JSON.stringify(params)) : defaultParams(type),
      status: 'pending',
      isEntry: false,
      warnings: [],
      failure: null
    }
  }
}

function addNode(type: string) {
  if (engineBusy.value) return
  pushHistory()
  const curSel = selectedNode.value
  const canChain =
    autoChain.value && curSel && outEdgeCount(curSel.id, 'success') === 0
  let pos: { x: number; y: number }
  if (canChain) {
    pos = { x: Math.round(curSel.position.x + 290), y: Math.round(curSel.position.y) }
  } else if (nodes.value.length === 0) {
    pos = { x: 60, y: 140 }
  } else {
    const avgX = Math.round(
      nodes.value.reduce((sum, n) => sum + n.position.x, 0) / nodes.value.length
    )
    const maxY = nodes.value.reduce((acc, n) => Math.max(acc, n.position.y), 140)
    pos = { x: avgX, y: Math.round(maxY + 130) }
  }
  const newNode = createNodeObject(type, pos)
  nodes.value = [...nodes.value, newNode]
  if (!entryNodeId.value) entryNodeId.value = newNode.id
  if (canChain && curSel) {
    edges.value = [...edges.value, makeEdge(curSel.id, newNode.id, 'success')]
  }
  selectedId.value = newNode.id
  void nextTick(() => fitView({ padding: 0.22, maxZoom: 1.0, duration: 180 }))
}

function onConnect(conn: any) {
  if (engineBusy.value || !conn?.source || !conn?.target) return
  if (conn.source === conn.target) {
    ElMessage.warning('节点不能连接到自身')
    return
  }
  if (edges.value.some((e) => e.source === conn.source && e.target === conn.target)) {
    return
  }
  if (outEdgeCount(conn.source, 'success') >= 1) {
    if (outEdgeCount(conn.source, 'fail') === 0) {
      pushHistory()
      edges.value = [...edges.value, makeEdge(conn.source, conn.target, 'fail')]
      ElMessage.info('该节点已有“成功”出边，已自动连为“失败”分支')
      return
    }
    ElMessage.warning('该节点已有"成功"与"失败"出边，每类出边限一条')
    return
  }
  if (!entryNodeId.value && effectiveEntryId.value) {
    entryNodeId.value = effectiveEntryId.value
  }
  pushHistory()
  edges.value = [...edges.value, makeEdge(conn.source, conn.target, 'success')]
}

function handleToggleEdge(edgeId: string) {
  if (engineBusy.value) return
  const edge = edges.value.find((e) => e.id === edgeId)
  if (!edge) return
  const next: 'success' | 'fail' = edge.data?.on === 'success' ? 'fail' : 'success'
  if (outEdgeCount(edge.source, next, edge.id) >= 1) {
    ElMessage.warning(`该节点已有"${next === 'fail' ? '失败' : '成功'}"出边，每类限一条`)
    return
  }
  pushHistory()
  edges.value = edges.value.map((e) => (e.id === edge.id ? makeEdge(e.source, e.target, next) : e))
}

function handleDeleteEdge(edgeId: string) {
  if (engineBusy.value) return
  if (!edges.value.some((e) => e.id === edgeId)) return
  pushHistory()
  edges.value = edges.value.filter((e) => e.id !== edgeId)
}

function onNodeClick(ev: any) {
  selectedId.value = ev?.node?.id || ''
}

function onUpdateParams(nodeId: string, params: Record<string, any>) {
  const now = Date.now()
  if (nodeId !== lastParamNodeId || now - lastParamPushTs > 600) {
    pushHistory()
    lastParamNodeId = nodeId
  }
  lastParamPushTs = now
  nodes.value = nodes.value.map((n) =>
    n.id === nodeId ? { ...n, data: { ...n.data, params } } : n
  )
}

function onSetEntry(nodeId: string) {
  if (engineBusy.value) return
  pushHistory()
  entryNodeId.value = nodeId
  ElMessage.success(`已将 ${nodeId} 设为流程起点`)
}

function onDuplicateNode(nodeId: string) {
  if (engineBusy.value) return
  const orig = nodes.value.find((n) => n.id === nodeId)
  if (!orig) return
  pushHistory()
  const copy = createNodeObject(
    orig.data.taskType,
    { x: Math.round(orig.position.x + 40), y: Math.round(orig.position.y + 80) },
    orig.data.params
  )
  nodes.value = [...nodes.value, copy]
  selectedId.value = copy.id
}

function onDeleteNodeStitch(nodeId: string) {
  if (engineBusy.value) return
  const targetNode = nodes.value.find((n) => n.id === nodeId)
  if (!targetNode) return
  pushHistory()

  const inEdges = edges.value.filter((e) => e.target === nodeId)
  const outSuccess = edges.value.find((e) => e.source === nodeId && e.data?.on === 'success')

  let nextEdges = edges.value.filter((e) => e.source !== nodeId && e.target !== nodeId)
  if (inEdges.length === 1 && outSuccess) {
    const pred = inEdges[0]
    const succId = outSuccess.target
    if (
      pred.source !== succId &&
      !nextEdges.some((e) => e.source === pred.source && e.target === succId) &&
      !nextEdges.some((e) => e.source === pred.source && e.data?.on === pred.data?.on)
    ) {
      nextEdges = [...nextEdges, makeEdge(pred.source, succId, pred.data?.on || 'success')]
    }
  }

  nodes.value = nodes.value.filter((n) => n.id !== nodeId)
  edges.value = nextEdges
  if (entryNodeId.value === nodeId) {
    entryNodeId.value = outSuccess && nodes.value.some((n) => n.id === outSuccess.target)
      ? outSuccess.target
      : nodes.value[0]?.id || ''
  }
  if (selectedId.value === nodeId) selectedId.value = ''
}

// ---- 连线几何命中检测：拖任务到连线上自动插入 ----
function nodeBox(nid: string) {
  const gn = findNode(nid)
  const n = nodes.value.find((item) => item.id === nid)
  const x = gn?.position?.x ?? n?.position?.x ?? 0
  const y = gn?.position?.y ?? n?.position?.y ?? 0
  const w = gn?.dimensions?.width || 186
  const h = gn?.dimensions?.height || 58
  return { x, y, w, h }
}

function distPointToSegment(px: number, py: number, ax: number, ay: number, bx: number, by: number) {
  const dx = bx - ax
  const dy = by - ay
  const lenSq = dx * dx + dy * dy
  if (lenSq < 1e-6) return Math.hypot(px - ax, py - ay)
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq))
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy))
}

function sampleCubic(
  p0x: number,
  p0y: number,
  c1x: number,
  c1y: number,
  c2x: number,
  c2y: number,
  p3x: number,
  p3y: number,
  steps = 14
) {
  const pts: { x: number; y: number }[] = []
  for (let i = 0; i <= steps; i++) {
    const t = i / steps
    const mt = 1 - t
    const x =
      mt * mt * mt * p0x +
      3 * mt * mt * t * c1x +
      3 * mt * t * t * c2x +
      t * t * t * p3x
    const y =
      mt * mt * mt * p0y +
      3 * mt * mt * t * c1y +
      3 * mt * t * t * c2y +
      t * t * t * p3y
    pts.push({ x, y })
  }
  return pts
}

function findClosestEdge(px: number, py: number, excludeNodeId?: string, threshold = 48): string {
  let bestId = ''
  let bestDist = threshold
  for (const e of edges.value) {
    if (excludeNodeId && (e.source === excludeNodeId || e.target === excludeNodeId)) continue
    const sb = nodeBox(e.source)
    const tb = nodeBox(e.target)
    const sx = sb.x + sb.w
    const sy = sb.y + sb.h / 2
    const tx = tb.x
    const ty = tb.y + tb.h / 2

    let pts: { x: number; y: number }[]
    if (loopBackEdgeIds.value.has(e.id)) {
      const loopY = Math.max(sy, ty) + Math.max(105, Math.min(200, Math.abs(sx - tx) * 0.18 + 90))
      const padX = 52
      const midX = (sx + tx) / 2
      pts = [
        ...sampleCubic(sx, sy, sx + padX, sy, sx + padX, loopY, midX, loopY, 10),
        ...sampleCubic(midX, loopY, tx - padX, loopY, tx - padX, ty, tx, ty, 10)
      ]
    } else {
      const dx = Math.max(40, Math.abs(tx - sx) * 0.45)
      pts = sampleCubic(sx, sy, sx + dx, sy, tx - dx, ty, tx, ty, 14)
    }

    for (let i = 0; i < pts.length - 1; i++) {
      const d = distPointToSegment(px, py, pts[i].x, pts[i].y, pts[i + 1].x, pts[i + 1].y)
      if (d < bestDist) {
        bestDist = d
        bestId = e.id
      }
    }
  }
  return bestId
}

function insertNodeIntoEdge(nodeId: string, edgeId: string) {
  const edge = edges.value.find((e) => e.id === edgeId)
  if (!edge) return false
  if (edge.source === nodeId || edge.target === nodeId) return false
  const wasLoopBack = loopBackEdgeIds.value.has(edge.id)

  const existingIn = edges.value.filter((e) => e.target === nodeId)
  const existingOutSuccess = edges.value.find((e) => e.source === nodeId && e.data?.on === 'success')

  let nextEdges = edges.value.filter((e) => e.id !== edge.id)

  if (existingIn.length > 0 || existingOutSuccess) {
    nextEdges = nextEdges.filter(
      (e) => e.target !== nodeId && !(e.source === nodeId && e.data?.on === 'success')
    )
    if (existingIn.length === 1 && existingOutSuccess) {
      const pred = existingIn[0]
      const succId = existingOutSuccess.target
      if (
        pred.source !== succId &&
        !nextEdges.some((e) => e.source === pred.source && e.target === succId) &&
        !nextEdges.some((e) => e.source === pred.source && e.data?.on === pred.data?.on)
      ) {
        nextEdges.push(makeEdge(pred.source, succId, pred.data?.on || 'success'))
      }
    }
    if (entryNodeId.value === nodeId && existingOutSuccess) {
      entryNodeId.value = existingOutSuccess.target
    }
  }

  const origOn: 'success' | 'fail' = edge.data?.on || 'success'
  nextEdges.push(makeEdge(edge.source, nodeId, origOn))
  nextEdges.push(makeEdge(nodeId, edge.target, 'success'))
  edges.value = nextEdges

  const sb = nodeBox(edge.source)
  const tb = nodeBox(edge.target)
  const inserted = nodes.value.find((n) => n.id === nodeId)
  if (inserted && !wasLoopBack) {
    const midX = Math.round((sb.x + tb.x) / 2)
    const midY = Math.round((sb.y + tb.y) / 2)
    const needShift = tb.x - sb.x < 520
    const shiftX = needShift ? 290 : 0
    nodes.value = nodes.value.map((n) => {
      if (n.id === nodeId) {
        return { ...n, position: { x: needShift ? sb.x + 290 : midX, y: midY } }
      }
      if (needShift && n.position.x >= tb.x - 10) {
        return { ...n, position: { x: n.position.x + shiftX, y: n.position.y } }
      }
      return n
    })
  }
  return true
}

// 左侧节点拖入画布 / 连线
function onPaletteDragStart(ev: DragEvent, type: string) {
  if (engineBusy.value) return
  draggingPaletteType.value = type
  ev.dataTransfer?.setData('application/forkai-node', type)
  if (ev.dataTransfer) ev.dataTransfer.effectAllowed = 'copy'
}

function onPaletteDragEnd() {
  draggingPaletteType.value = ''
  hoveredEdgeId.value = ''
}

function onCanvasDragOver(ev: DragEvent) {
  if (engineBusy.value || !draggingPaletteType.value) return
  const pt = screenToFlowCoordinate({ x: ev.clientX, y: ev.clientY })
  hoveredEdgeId.value = findClosestEdge(pt.x, pt.y)
}

function onCanvasDragLeave(ev: DragEvent) {
  const cur = ev.currentTarget as HTMLElement | null
  if (cur && ev.relatedTarget && cur.contains(ev.relatedTarget as Node)) return
  hoveredEdgeId.value = ''
}

function onCanvasDrop(ev: DragEvent) {
  if (engineBusy.value) return
  const type = draggingPaletteType.value || ev.dataTransfer?.getData('application/forkai-node')
  draggingPaletteType.value = ''
  const targetEdge = hoveredEdgeId.value
  hoveredEdgeId.value = ''
  if (!type) return

  const pt = screenToFlowCoordinate({ x: ev.clientX, y: ev.clientY })
  pushHistory()
  const newNode = createNodeObject(type, { x: Math.round(pt.x - 90), y: Math.round(pt.y - 28) })
  nodes.value = [...nodes.value, newNode]
  if (!entryNodeId.value) entryNodeId.value = newNode.id
  if (targetEdge) {
    insertNodeIntoEdge(newNode.id, targetEdge)
    ElMessage.success(`已将「${NODE_TYPE_LABELS[type] || type}」插入连线中间`)
  }
  selectedId.value = newNode.id
}

// 画布已有节点拖动到连线上插入
function onNodeDragStart() {
  if (engineBusy.value) return
  draggingMoved = false
  dragStartSnap = captureSnapshot()
}

function onNodeDrag(ev: any) {
  if (engineBusy.value) return
  draggingMoved = true
  const n = ev?.node
  if (!n) return
  const w = n.dimensions?.width || 186
  const h = n.dimensions?.height || 58
  hoveredEdgeId.value = findClosestEdge(n.position.x + w / 2, n.position.y + h / 2, n.id)
}

function onNodeDragStop(ev: any) {
  const targetEdge = hoveredEdgeId.value
  hoveredEdgeId.value = ''
  const preDrag = dragStartSnap
  dragStartSnap = null
  const n = ev?.node
  if (!draggingMoved || !n) return
  draggingMoved = false
  if (engineBusy.value) return
  if (preDrag) pushHistory(preDrag)
  if (targetEdge) {
    if (insertNodeIntoEdge(n.id, targetEdge)) {
      ElMessage.success(`已将「${n.data?.label || n.id}」插入连线中间`)
    }
  }
}

// ---- 自动排版 (A4) ----
function onAutoLayout() {
  if (engineBusy.value || !nodes.value.length) return
  pushHistory()
  const start = effectiveEntryId.value
  const outSuccess = new Map<string, string>()
  const outFail = new Map<string, string>()
  for (const e of edges.value) {
    if (loopBackEdgeIds.value.has(e.id)) continue
    if (e.data?.on === 'success') outSuccess.set(e.source, e.target)
    else if (e.data?.on === 'fail') outFail.set(e.source, e.target)
  }

  const posMap = new Map<string, { x: number; y: number }>()
  const visited = new Set<string>()
  const colUsed = new Map<number, number>()

  const place = (id: string, col: number, row: number) => {
    if (visited.has(id)) return
    visited.add(id)
    const r = Math.max(row, colUsed.get(col) ?? 0)
    colUsed.set(col, r + 1)
    posMap.set(id, { x: 60 + col * 290, y: 120 + r * 145 })
    const s = outSuccess.get(id)
    if (s) place(s, col + 1, r)
    const f = outFail.get(id)
    if (f) place(f, col + 1, r + 1)
  }

  if (start) place(start, 0, 0)
  let extraCol = 0
  for (const n of nodes.value) {
    if (!visited.has(n.id)) {
      place(n.id, extraCol++, 2)
    }
  }

  nodes.value = nodes.value.map((n) => ({
    ...n,
    position: posMap.get(n.id) || n.position
  }))
  void nextTick(() => fitView({ padding: 0.22, maxZoom: 1.0, duration: 240 }))
}

// ---- 模板加载 (B7) ----
async function onApplyTemplate(tplId: string) {
  const tpl = FLOW_TEMPLATES.find((t) => t.id === tplId)
  if (!tpl) return
  if (isDirty.value) {
    try {
      await ElMessageBox.confirm('当前流程有未保存改动，应用模板将覆盖画布，是否继续？', '提示', {
        type: 'warning',
        confirmButtonText: '确定',
        cancelButtonText: '取消'
      })
    } catch {
      return
    }
  }
  const built = tpl.build(mapPoints.value)
  applyFlow(built, false)
  onAutoLayout()
  ElMessage.success(`已套用模板「${tpl.label}」，请检查点位参数后保存`)
}

// ---- 载入组合：将已有任务流的节点与连线合并追加到当前画布 ----
function findMainSuccessTailId(): string {
  if (selectedId.value && outEdgeCount(selectedId.value, 'success') === 0) {
    return selectedId.value
  }
  const start = effectiveEntryId.value
  if (!start) return ''
  let cur = start
  const seen = new Set<string>([cur])
  while (true) {
    const nxt = edges.value.find(
      (e) => e.source === cur && e.data?.on === 'success' && !loopBackEdgeIds.value.has(e.id)
    )
    if (!nxt || seen.has(nxt.target)) break
    seen.add(nxt.target)
    cur = nxt.target
  }
  return outEdgeCount(cur, 'success') === 0 ? cur : ''
}

function flowDefHasCycle(src: FlowDef): boolean {
  const adj = new Map<string, string[]>()
  for (const n of src.nodes || []) adj.set(n.id, [])
  for (const e of src.edges || []) {
    if (adj.has(e.from) && adj.has(e.to)) adj.get(e.from)!.push(e.to)
  }
  const state = new Map<string, number>() // 0=unvisited, 1=visiting, 2=done
  const dfs = (u: string): boolean => {
    state.set(u, 1)
    for (const v of adj.get(u) || []) {
      const st = state.get(v) || 0
      if (st === 1) return true
      if (st === 0 && dfs(v)) return true
    }
    state.set(u, 2)
    return false
  }
  for (const n of src.nodes || []) {
    if ((state.get(n.id) || 0) === 0 && dfs(n.id)) return true
  }
  return false
}

async function onAppendFlow(id: string) {
  if (engineBusy.value || !id) return
  let src: FlowDef
  try {
    src = await getFlow(id)
  } catch (e: any) {
    ElMessage.error(e?.message || '读取待载入任务流失败')
    return
  }
  const srcNodes = src.nodes || []
  const srcEdges = src.edges || []
  if (!srcNodes.length) {
    ElMessage.warning('该任务流为空，无可载入节点')
    return
  }

  // 解析源流程起点
  const srcIdSet = new Set(srcNodes.map((n) => n.id))
  const indeg = new Map<string, number>()
  for (const n of srcNodes) indeg.set(n.id, 0)
  for (const e of srcEdges) {
    if (srcIdSet.has(e.from) && srcIdSet.has(e.to)) {
      indeg.set(e.to, (indeg.get(e.to) || 0) + 1)
    }
  }
  let srcEntryId = src.entry && srcIdSet.has(src.entry) ? src.entry : ''
  if (!srcEntryId) {
    const zeroIn = srcNodes.find((n) => (indeg.get(n.id) || 0) === 0)
    srcEntryId = zeroIn ? zeroIn.id : srcNodes[0].id
  }

  // 找源流程沿 success 边的尾节点（用于载入后自动选中，便于连续载入第 2/3 个子流）
  let srcTailId = srcEntryId
  const seenSrc = new Set<string>([srcTailId])
  while (true) {
    const out = srcEdges.find((e) => e.from === srcTailId && e.on === 'success')
    if (!out || !srcIdSet.has(out.to) || seenSrc.has(out.to)) break
    seenSrc.add(out.to)
    srcTailId = out.to
  }

  const srcPositions = src.ui?.positions || {}
  const rawPos = new Map<string, { x: number; y: number }>()
  let minX = Infinity
  let minY = Infinity
  srcNodes.forEach((n, idx) => {
    const p = srcPositions[n.id] || { x: 60 + idx * 290, y: 120 }
    rawPos.set(n.id, p)
    if (p.x < minX) minX = p.x
    if (p.y < minY) minY = p.y
  })
  if (!Number.isFinite(minX)) minX = 60
  if (!Number.isFinite(minY)) minY = 120

  const tailId = autoChain.value && nodes.value.length > 0 ? findMainSuccessTailId() : ''
  const tailNode = tailId ? nodes.value.find((n) => n.id === tailId) : undefined
  let baseX = 60
  let baseY = 120
  if (nodes.value.length > 0) {
    const maxCurX = nodes.value.reduce((acc, n) => Math.max(acc, n.position.x), 60)
    baseX = Math.round(maxCurX + 290)
    baseY = tailNode ? Math.round(tailNode.position.y) : 120
  }

  pushHistory()
  syncSeqFromNodes()
  const idMap = new Map<string, string>()
  const addedNodes = srcNodes.map((n) => {
    const p = rawPos.get(n.id) || { x: minX, y: minY }
    const created = createNodeObject(
      n.type,
      { x: Math.round(baseX + (p.x - minX)), y: Math.round(baseY + (p.y - minY)) },
      n.params || {}
    )
    idMap.set(n.id, created.id)
    return created
  })
  const addedEdges = srcEdges
    .filter((e) => idMap.has(e.from) && idMap.has(e.to))
    .map((e) => makeEdge(idMap.get(e.from)!, idMap.get(e.to)!, e.on))

  const newEntryId = idMap.get(srcEntryId)!
  const newTailId = idMap.get(srcTailId) || addedNodes[addedNodes.length - 1].id
  let chained = false
  if (tailId && outEdgeCount(tailId, 'success') === 0) {
    addedEdges.unshift(makeEdge(tailId, newEntryId, 'success'))
    chained = true
  }

  nodes.value = [...nodes.value, ...addedNodes]
  edges.value = [...edges.value, ...addedEdges]
  if (!entryNodeId.value) entryNodeId.value = newEntryId
  selectedId.value = newTailId
  void nextTick(() => fitView({ padding: 0.22, maxZoom: 1.0, duration: 220 }))

  if (flowDefHasCycle(src)) {
    ElMessage.warning(
      `已载入「${src.name}」（${addedNodes.length} 节点），该流程含循环边，如需继续串联请检查或断开回环`
    )
  } else if (chained) {
    ElMessage.success(`已载入并串联「${src.name}」（${addedNodes.length} 节点）`)
  } else {
    ElMessage.success(`已载入「${src.name}」（${addedNodes.length} 节点）`)
  }
}

// ---- 新建 / 加载 / 保存 / 另存为 / 删除 ----
async function confirmDiscardIfDirty(): Promise<boolean> {
  if (!isDirty.value) return true
  try {
    await ElMessageBox.confirm('当前流程有未保存的改动，确定放弃并继续？', '未保存提醒', {
      type: 'warning',
      confirmButtonText: '放弃改动',
      cancelButtonText: '留在当前',
      closeOnHashChange: false
    })
    return true
  } catch {
    return false
  }
}

async function onNew() {
  if (!(await confirmDiscardIfDirty())) return
  flowId.value = ''
  flowName.value = ''
  selectedFlowId.value = ''
  entryNodeId.value = ''
  loopMode.value = 'infinite'
  loopCount.value = 3
  nodes.value = []
  edges.value = []
  selectedId.value = ''
  undoStack.value = []
  redoStack.value = []
  preservedFlowExtras.value = {}
  nodeSeq = 1
  savedFingerprint.value = fingerprint()
}

async function refreshList() {
  try {
    flowList.value = await listFlows()
  } catch (e: any) {
    ElMessage.error(e?.message || '获取流程列表失败')
  }
}

async function onLoad(id: string) {
  if (!id) return
  if (!(await confirmDiscardIfDirty())) {
    selectedFlowId.value = flowId.value
    return
  }
  await loadFlowById(id)
}

async function loadFlowById(id: string) {
  if (!id) return
  try {
    const flow = await getFlow(id)
    applyFlow(flow, true)
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败')
  }
}

function applyFlow(flow: FlowDef, markSaved = true) {
  flowId.value = flow.id || ''
  flowName.value = flow.name || ''
  selectedFlowId.value = flow.id || ''
  entryNodeId.value = flow.entry || ''
  preservedFlowExtras.value = {
    meta: flow.meta ? JSON.parse(JSON.stringify(flow.meta)) : undefined,
    parallel_groups: flow.parallel_groups ? JSON.parse(JSON.stringify(flow.parallel_groups)) : undefined,
    options: flow.options ? JSON.parse(JSON.stringify(flow.options)) : undefined
  }
  const maxIter = Number(flow.loop?.max_iterations || 0)
  if (maxIter > 0) {
    loopMode.value = 'count'
    loopCount.value = maxIter
  } else {
    loopMode.value = 'infinite'
    loopCount.value = 3
  }
  const positions = flow.ui?.positions || {}
  nodes.value = (flow.nodes || []).map((n, i) => ({
    id: n.id,
    type: 'task',
    position: positions[n.id] || { x: 60 + i * 290, y: 120 },
    data: {
      taskType: n.type,
      label: NODE_TYPE_LABELS[n.type] || n.type,
      params: n.params || {},
      status: 'pending',
      isEntry: false,
      warnings: [],
      failure: null
    }
  }))
  edges.value = (flow.edges || []).map((e) => makeEdge(e.from, e.to, e.on))
  syncSeqFromNodes()
  selectedId.value = ''
  undoStack.value = []
  redoStack.value = []
  if (markSaved) {
    savedFingerprint.value = fingerprint()
  } else {
    savedFingerprint.value = ''
  }
  void nextTick(() => fitView({ padding: 0.22, maxZoom: 1.0, duration: 220 }))
}

function buildFlowPayload(nameOverride?: string): FlowDef {
  const positions: Record<string, { x: number; y: number }> = {}
  for (const n of nodes.value) {
    positions[n.id] = { x: Math.round(n.position.x), y: Math.round(n.position.y) }
  }
  const maxIter = hasLoop.value
    ? loopMode.value === 'count'
      ? Math.max(1, Math.round(loopCount.value || 1))
      : 0
    : undefined
  const flow: FlowDef = {
    name: (nameOverride ?? flowName.value).trim(),
    entry: effectiveEntryId.value || undefined,
    nodes: nodes.value.map((n) => ({
      id: n.id,
      type: n.data.taskType,
      params: n.data.params || {}
    })),
    edges: edges.value.map((e) => ({
      from: e.source,
      to: e.target,
      on: (e.data?.on || 'success') as 'success' | 'fail'
    })),
    ui: { positions }
  }
  if (hasLoop.value) {
    flow.loop = { max_iterations: maxIter }
  }
  // 统一清理旧版车载屏步进任务的 meta.steps，并记录循环摘要供列表页展示
  const baseMeta: Record<string, any> =
    preservedFlowExtras.value.meta && !nameOverride
      ? { ...preservedFlowExtras.value.meta }
      : isHmi.value
        ? { source: 'hmi', createdTs: Date.now() }
        : {}
  delete baseMeta.steps
  delete baseMeta.loops
  delete baseMeta.endAction
  if (isHmi.value && !baseMeta.source) {
    baseMeta.source = 'hmi'
  }
  if (hasLoop.value) {
    baseMeta.isLoop = true
    baseMeta.maxIterations = maxIter
  } else {
    delete baseMeta.isLoop
    delete baseMeta.maxIterations
  }
  if (baseMeta.source === 'hmi') {
    baseMeta.version = 2
    baseMeta.kind = 'flow'
  }
  if (Object.keys(baseMeta).length > 0) {
    flow.meta = baseMeta
  }
  if (preservedFlowExtras.value.parallel_groups) flow.parallel_groups = preservedFlowExtras.value.parallel_groups
  if (preservedFlowExtras.value.options) flow.options = preservedFlowExtras.value.options
  return flow
}

const pwdModalOpen = ref(false)
let pwdResolver: ((ok: boolean) => void) | null = null

function onPwdResolved(ok: boolean) {
  pwdModalOpen.value = false
  const resolve = pwdResolver
  pwdResolver = null
  resolve?.(ok)
}

async function ensureHmiUnlock(): Promise<boolean> {
  if (!isHmi.value || hmi.canEdit) return true
  return await new Promise<boolean>((resolve) => {
    pwdResolver = resolve
    pwdModalOpen.value = true
  })
}

async function persistFlow(silent = false): Promise<boolean> {
  if (!flowName.value.trim()) {
    ElMessage.warning('请填写流程名')
    return false
  }
  if (!nodes.value.length) {
    ElMessage.warning('至少需要一个节点')
    return false
  }
  const flow = buildFlowPayload()
  try {
    if (flowId.value) {
      await updateFlow(flowId.value, flow)
    } else {
      const res = await createFlow(flow)
      flowId.value = res.id
      selectedFlowId.value = res.id
    }
    preservedFlowExtras.value.meta = flow.meta ? JSON.parse(JSON.stringify(flow.meta)) : undefined
    savedFingerprint.value = fingerprint()
    if (!silent) ElMessage.success('已保存')
    void refreshList()
    return true
  } catch (e: any) {
    const errs = e?.response?.data?.errors
    if (Array.isArray(errs) && errs.length) {
      errs.forEach((er: string) => ElMessage.error(er))
    } else {
      ElMessage.error(e?.response?.data?.error || e?.message || '保存失败')
    }
    return false
  }
}

async function onSave() {
  await persistFlow(false)
}

async function onSaveAs() {
  if (!nodes.value.length) return
  try {
    const { value } = await ElMessageBox.prompt('请输入新流程名称', '另存为', {
      inputValue: flowName.value.trim() ? `${flowName.value.trim()}-副本` : '新流程',
      confirmButtonText: '保存',
      cancelButtonText: '取消'
    })
    const newName = (value || '').trim()
    if (!newName) return
    const payload = buildFlowPayload(newName)
    const res = await createFlow(payload)
    flowId.value = res.id
    flowName.value = newName
    selectedFlowId.value = res.id
    preservedFlowExtras.value.meta = payload.meta ? JSON.parse(JSON.stringify(payload.meta)) : undefined
    savedFingerprint.value = fingerprint()
    ElMessage.success(`已另存为「${newName}」`)
    void refreshList()
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    const errs = e?.response?.data?.errors
    if (Array.isArray(errs) && errs.length) errs.forEach((er: string) => ElMessage.error(er))
    else if (e?.message) ElMessage.error(e.message)
  }
}

async function onDelete() {
  if (!flowId.value) return
  if (!(await ensureHmiUnlock())) return
  try {
    await ElMessageBox.confirm(`删除流程「${flowName.value}」？`, '确认', {
      type: 'warning',
      confirmButtonText: '确定',
      cancelButtonText: '取消'
    })
    await deleteFlow(flowId.value)
    ElMessage.success('已删除')
    savedFingerprint.value = ''
    flowId.value = ''
    flowName.value = ''
    selectedFlowId.value = ''
    entryNodeId.value = ''
    nodes.value = []
    edges.value = []
    selectedId.value = ''
    preservedFlowExtras.value = {}
    savedFingerprint.value = fingerprint()
    void refreshList()
  } catch {
    /* 取消 */
  }
}

// ---- 执行控制 ----
async function onStart() {
  if (robot.isManualMode) {
    ElMessage.warning('当前处于手动模式，请切回自动模式后再下发指令')
    return
  }
  if (blockingSafetyWarnings.value.length > 0) {
    ElMessage.error(`存在安全或必填参数问题，无法执行：${blockingSafetyWarnings.value[0]}`)
    jumpToNextWarning()
    return
  }
  if (!flowId.value || isDirty.value) {
    if (!flowName.value.trim()) {
      ElMessage.warning('请先填写流程名再执行')
      return
    }
    const ok = await persistFlow(true)
    if (!ok) return
    ElMessage.info('已自动保存最新流程并准备执行')
  }
  if (needStartConfirm.value) {
    try {
      await ElMessageBox.confirm(`执行「${flowName.value.trim()}」？确认周围无人。`, '执行任务流', {
        confirmButtonText: '确定',
        cancelButtonText: '取消'
      })
    } catch {
      return
    }
  }
  try {
    await startFlow(flowId.value)
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function onPause() {
  try {
    await pauseFlow()
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function onResume() {
  if (robot.isManualMode) {
    ElMessage.warning('当前处于手动模式，请切回自动模式后再继续执行')
    return
  }
  try {
    await resumeFlow()
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function onToggleStopAfterRound() {
  try {
    const next = !session.flowStopAfterRound
    const res = await stopFlowAfterRound(next)
    session.flowStopAfterRound = res.stopAfterRound
    ElMessage.info(res.stopAfterRound ? '已设置：本轮循环结束后安全停止' : '已取消：本轮结束后停止')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '设置失败')
  }
}

async function onCancel() {
  try {
    await cancelFlow()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '取消失败')
  }
}

async function goBack() {
  if (!(await confirmDiscardIfDirty())) return
  window.location.hash = ''
}

// ---- 键盘快捷键 (A4 撤销重做 + B7 复制 + 统一可撤销删除) ----
function onKeydown(ev: KeyboardEvent) {
  if (engineBusy.value) return
  const tag = (ev.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA') return
  if (ev.key === 'Delete' || ev.key === 'Backspace') {
    const selEdges = edges.value.filter((e) => e.selected)
    const selNodes = nodes.value.filter((n) => n.selected)
    if (selEdges.length || selNodes.length || selectedId.value) {
      ev.preventDefault()
      pushHistory()
      const delNodeIds = new Set(selNodes.map((n) => n.id))
      if (!delNodeIds.size && !selEdges.length && selectedId.value) {
        delNodeIds.add(selectedId.value)
      }
      const delEdgeIds = new Set(selEdges.map((e) => e.id))
      edges.value = edges.value.filter(
        (e) => !delEdgeIds.has(e.id) && !delNodeIds.has(e.source) && !delNodeIds.has(e.target)
      )
      nodes.value = nodes.value.filter((n) => !delNodeIds.has(n.id))
      if (delNodeIds.has(entryNodeId.value)) {
        entryNodeId.value = nodes.value[0]?.id || ''
      }
      if (delNodeIds.has(selectedId.value)) selectedId.value = ''
    }
    return
  }
  const mod = ev.ctrlKey || ev.metaKey
  if (!mod) return
  const k = ev.key.toLowerCase()
  if (k === 'z' && !ev.shiftKey) {
    ev.preventDefault()
    undo()
  } else if (k === 'y' || (k === 'z' && ev.shiftKey)) {
    ev.preventDefault()
    redo()
  } else if (k === 'd' && selectedId.value) {
    ev.preventDefault()
    onDuplicateNode(selectedId.value)
  } else if (k === 's') {
    ev.preventDefault()
    void onSave()
  }
}

// ---- 引擎状态 → 自动跟随 + 终态 toast ----
watch(
  () => session.currentNodeId,
  (nid) => {
    if (nid && followActive.value && engineBusy.value && isActiveFlow.value) {
      centerOnNode(nid)
    }
  }
)

let lastFlowStatus = 'idle'
watch(
  () => session.flowStatus,
  (st) => {
    if (['succeeded', 'failed', 'cancelled'].includes(st) && st !== lastFlowStatus) {
      const map: Record<string, string> = {
        succeeded: '任务流执行完成',
        failed: '任务流失败',
        cancelled: '任务流已取消'
      }
      ElMessage({
        type: st === 'succeeded' ? 'success' : st === 'failed' ? 'error' : 'info',
        message: map[st] || st
      })
    }
    lastFlowStatus = st
  }
)

watch(
  () => props.initialFlowId,
  (nextId) => {
    if (nextId && nextId !== flowId.value) {
      void loadFlowById(nextId)
    }
  }
)

onMounted(async () => {
  window.addEventListener('keydown', onKeydown)
  tickTimer = window.setInterval(() => {
    if (engineBusy.value) nowTick.value = Date.now()
  }, 1000)

  session.connectEvents()
  void refreshList()
  if (!robot.map?.data) {
    void robot.refreshMap()
  }
  try {
    schemas.value = await getTaskSchemas()
  } catch {
    ElMessage.warning('节点参数 schema 获取失败')
  }
  try {
    const st = await getEngineStatus()
    session.syncEngineStatus(st)
  } catch {
    /* 忽略 */
  }
  if (props.initialFlowId) {
    await loadFlowById(props.initialFlowId)
  } else {
    savedFingerprint.value = fingerprint()
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  if (tickTimer !== null) clearInterval(tickTimer)
})

defineExpose({
  confirmDiscardIfDirty,
  isDirty
})
</script>

<style scoped>
.flow-editor {
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
  box-sizing: border-box;
}
.topbar {
  display: flex;
  align-items: center;
  gap: 6px;
  background: var(--hud-panel);
  border: 1px solid var(--hud-line);
  padding: 8px 12px;
  border-radius: var(--hud-radius, 6px);
  flex-wrap: wrap;
}
.name-field {
  width: 200px;
}
.load-select {
  width: 170px;
}
.inline-chk {
  margin-right: 0;
  color: var(--hud-text-2);
}
.loop-cfg {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: var(--hud-radius-sm, 4px);
  background: var(--hud-accent-soft);
  border: 1px solid var(--hud-line-strong);
}
.loop-badge {
  color: var(--hud-info);
  font-size: 12px;
  font-weight: 700;
}
.loop-unit {
  color: var(--hud-text-2);
  font-size: 12px;
}
.run-meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  padding: 2px 8px;
  border-radius: var(--hud-radius-sm, 4px);
  font-size: 12px;
  font-family: var(--hud-mono);
  color: var(--hud-accent);
  background: var(--hud-accent-soft);
  border: 1px solid var(--hud-line-strong);
}
.tpl-opt {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.3;
}
.tpl-opt span {
  font-size: 11px;
  color: var(--hud-muted);
}
.body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 8px;
}
.palette {
  width: 132px;
  background: var(--hud-panel);
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius, 6px);
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow-y: auto;
  flex-shrink: 0;
}
.palette-title {
  font-family: var(--hud-mono);
  font-size: 11px;
  color: var(--hud-accent);
  letter-spacing: 0.06em;
  margin-bottom: 2px;
}
.palette-btn {
  margin-left: 0 !important;
  cursor: grab;
}
.palette-btn:active {
  cursor: grabbing;
}
.palette-tip {
  margin-top: auto;
  padding-top: 8px;
  border-top: 1px solid var(--hud-line);
  font-size: 11px;
  line-height: 1.45;
  color: var(--hud-muted);
}
.canvas {
  flex: 1;
  min-width: 0;
  background: var(--hud-map-bg, #090e1a);
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius, 6px);
  overflow: hidden;
}
.vue-flow {
  height: 100%;
  background: var(--hud-map-bg, #090e1a);
}
.vue-flow :deep(.vue-flow__pane) {
  background: var(--hud-map-bg, #090e1a);
}
.vue-flow :deep(.vue-flow__controls) {
  border: 1px solid var(--hud-line-strong);
  box-shadow: none;
}
.vue-flow :deep(.vue-flow__controls-button) {
  background: var(--hud-surface-2);
  border-bottom: 1px solid var(--hud-line);
  fill: var(--hud-text);
}
.side {
  width: 280px;
  background: var(--hud-panel);
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius, 6px);
  overflow-y: auto;
  flex-shrink: 0;
}
@media (max-width: 900px) {
  .flow-editor:not(.is-hmi) {
    overflow-y: auto;
    height: 100%;
  }
  .flow-editor:not(.is-hmi) .topbar {
    padding: 8px;
    gap: 6px;
  }
  .flow-editor:not(.is-hmi) .name-field,
  .flow-editor:not(.is-hmi) .load-select {
    flex: 1 1 136px;
    width: auto;
    min-width: 120px;
  }
  .flow-editor:not(.is-hmi) .body {
    flex-direction: column;
    flex: none;
    overflow: visible;
  }
  .flow-editor:not(.is-hmi) .palette {
    width: auto;
    flex-direction: row;
    align-items: center;
    overflow-x: auto;
    overflow-y: hidden;
    -webkit-overflow-scrolling: touch;
    padding: 6px 8px;
  }
  .flow-editor:not(.is-hmi) .palette-title,
  .flow-editor:not(.is-hmi) .palette-tip {
    display: none;
  }
  .flow-editor:not(.is-hmi) .palette-btn {
    flex: none;
  }
  .flow-editor:not(.is-hmi) .canvas {
    flex: none;
    height: 320px;
    min-height: 280px;
  }
  .flow-editor:not(.is-hmi) .side {
    width: auto;
    min-height: 200px;
    overflow-y: visible;
  }
}

/* ======== 车载屏 HMI 主题与触控适配 ======== */
.flow-editor.is-hmi {
  padding: 12px 14px;
  gap: 10px;
  font-size: 14px;
}
.flow-editor.is-hmi .topbar {
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  border-radius: 16px;
  padding: 10px 12px;
  gap: 8px;
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
}
.flow-editor.is-hmi .name-field {
  width: 196px;
}
.flow-editor.is-hmi .load-select {
  width: 178px;
}
.flow-editor.is-hmi .inline-chk {
  color: var(--hmi-text-2);
}
.flow-editor.is-hmi .loop-cfg {
  border-radius: 10px;
  padding: 3px 10px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
}
.flow-editor.is-hmi .loop-badge,
.flow-editor.is-hmi .loop-unit {
  color: var(--hmi-accent);
  font-size: 13px;
}
.flow-editor.is-hmi .run-meta {
  border-radius: 10px;
  padding: 4px 10px;
  color: var(--hmi-accent);
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
}
.flow-editor.is-hmi .body {
  gap: 10px;
}
.flow-editor.is-hmi .palette {
  width: 152px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  border-radius: 16px;
  padding: 10px;
  gap: 7px;
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
}
.flow-editor.is-hmi .palette-title {
  font-family: inherit;
  font-size: 13px;
  font-weight: 800;
  color: var(--hmi-accent);
  letter-spacing: 0.02em;
}
.flow-editor.is-hmi .palette-btn {
  min-height: 38px;
  font-size: 14px;
  font-weight: 600;
  border-radius: 10px;
}
.flow-editor.is-hmi .palette-tip {
  border-top: 1px solid var(--hmi-line);
  color: var(--hmi-muted);
  font-size: 12px;
}
.flow-editor.is-hmi .canvas {
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  border-radius: 16px;
  box-shadow: var(--hmi-shadow);
}
.flow-editor.is-hmi .vue-flow,
.flow-editor.is-hmi .vue-flow :deep(.vue-flow__pane) {
  background: var(--hmi-surface-inset);
}
.flow-editor.is-hmi .vue-flow :deep(.vue-flow__controls) {
  border: 1px solid var(--hmi-line-strong);
  border-radius: 10px;
  overflow: hidden;
  box-shadow: var(--hmi-shadow);
}
.flow-editor.is-hmi .vue-flow :deep(.vue-flow__controls-button) {
  width: 34px;
  height: 34px;
  background: var(--hmi-surface-2);
  border-bottom: 1px solid var(--hmi-line);
  fill: var(--hmi-text);
}
.flow-editor.is-hmi .vue-flow :deep(.vue-flow__handle) {
  width: 14px;
  height: 14px;
  border: 2px solid var(--hmi-surface-2);
  background: var(--hmi-accent);
}
.flow-editor.is-hmi .side {
  width: 306px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  border-radius: 16px;
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
}
</style>
