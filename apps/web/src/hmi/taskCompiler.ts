/** 把车载屏上的点位序列编译成现有任务流。 */
import type { FlowDef, FlowNode, FlowEdge } from '@/api/flows'

export interface HmiStep {
  point: string
  action: 'none' | 'get_pallet' | 'fork' | 'fork_extend'
  forkPos?: number
  forkExtendPos?: number
  dwell: number
}

export interface HmiTaskMeta {
  source: 'hmi'
  version: 1
  kind: 'custom' | 'quick'
  steps: HmiStep[]
  loops: number
  endAction: 'none' | 'charge' | 'standby'
  createdTs: number
}

const MAX_STEPS = 30
const MAX_LOOPS = 20
const MAX_NODES = 200

export function compileTask(input: {
  name: string
  steps: HmiStep[]
  loops: number
  endAction: 'none' | 'charge' | 'standby'
  standbyPoint?: string | null
  kind?: 'custom' | 'quick'
  createdTs?: number
}): { flow?: FlowDef; error?: string } {
  const steps = input.steps || []
  const loops = Math.floor(Number(input.loops) || 1)
  if (!steps.length) return { error: '请至少选择一个点位' }
  if (steps.length > MAX_STEPS) return { error: `最多 ${MAX_STEPS} 步` }
  if (loops < 1 || loops > MAX_LOOPS) return { error: `循环次数为 1–${MAX_LOOPS}` }
  if (input.endAction === 'standby' && !input.standbyPoint) return { error: '请先在设置里指定待机点' }
  for (const step of steps) {
    if (!step.point) return { error: '有步骤没有点位' }
    if (step.action === 'fork' && step.forkPos == null) return { error: '货叉升降需要目标高度' }
    if (step.action === 'fork_extend' && (step.forkExtendPos == null || Number(step.forkExtendPos) < 0)) {
      return { error: '插齿伸缩需要目标距离（非负毫米）' }
    }
  }

  const nodes: FlowNode[] = []
  const edges: FlowEdge[] = []
  for (let loop = 1; loop <= loops; loop++) {
    steps.forEach((step, index) => {
      const base = `l${loop}s${index + 1}`
      push(nodes, edges, { id: `${base}a`, type: 'auto_drive', params: { goal_name: step.point } })
      if (step.action === 'get_pallet') {
        push(nodes, edges, { id: `${base}p`, type: 'get_pallet', params: {} })
      }
      if (step.action === 'fork') {
        push(nodes, edges, { id: `${base}f`, type: 'focklift', params: { pos: step.forkPos } })
      }
      if (step.action === 'fork_extend') {
        push(nodes, edges, { id: `${base}e`, type: 'forkextend', params: { pos: step.forkExtendPos } })
      }
      if (step.dwell !== 0) {
        push(nodes, edges, { id: `${base}w`, type: 'wait', params: { time: step.dwell } })
      }
    })
  }
  if (input.endAction === 'charge') {
    push(nodes, edges, { id: 'end_c', type: 'charge', params: {} })
  }
  if (input.endAction === 'standby') {
    push(nodes, edges, { id: 'end_s', type: 'auto_drive', params: { goal_name: input.standbyPoint } })
  }
  if (nodes.length > MAX_NODES) return { error: `展开后超过 ${MAX_NODES} 个节点` }
  const meta: HmiTaskMeta = {
    source: 'hmi',
    version: 1,
    kind: input.kind || 'custom',
    steps,
    loops,
    endAction: input.endAction,
    createdTs: input.createdTs || Date.now()
  }
  return { flow: { name: input.name, nodes, edges, meta } }
}

function push(nodes: FlowNode[], edges: FlowEdge[], node: FlowNode) {
  const prev = nodes[nodes.length - 1]
  nodes.push(node)
  if (prev) edges.push({ from: prev.id, to: node.id, on: 'success' })
}
