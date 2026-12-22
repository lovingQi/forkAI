/** 快速下发的五个模板。前往和取栈板走点位序列，其余直接生成单节点。 */
import type { FlowDef } from '@/api/flows'
import { compileTask, type HmiTaskMeta } from './taskCompiler'

export type EndAction = 'none' | 'charge' | 'standby'

export interface QuickDraft {
  template: 'goto' | 'pallet' | 'fork' | 'fork_extend' | 'charge' | 'head'
  point: string
  forkPos: number
  forkExtendPos?: number
  angle: number
  endAction: EndAction
}

export const QUICK_TEMPLATES = [
  { id: 'goto', label: '前往点位' },
  { id: 'pallet', label: '取栈板' },
  { id: 'fork', label: '货叉升降' },
  { id: 'fork_extend', label: '插齿伸缩' },
  { id: 'charge', label: '自动充电' },
  { id: 'head', label: '原地旋转' }
] as const

export function buildQuick(draft: QuickDraft, standbyPoint?: string | null): { flow?: FlowDef; error?: string } {
  if (draft.template === 'goto' || draft.template === 'pallet') {
    if (!draft.point) return { error: '请选择点位' }
    return compileTask({
      name: draft.template === 'goto' ? `前往${draft.point}` : `取栈板${draft.point}`,
      steps: [{ point: draft.point, action: draft.template === 'pallet' ? 'get_pallet' : 'none', dwell: 0 }],
      loops: 1,
      endAction: draft.endAction,
      standbyPoint,
      kind: 'quick'
    })
  }
  const nodes: FlowDef['nodes'] = []
  if (draft.template === 'fork') nodes.push({ id: 'n1', type: 'focklift', params: { pos: draft.forkPos } })
  if (draft.template === 'fork_extend') {
    nodes.push({ id: 'n1', type: 'forkextend', params: { pos: draft.forkExtendPos ?? 0 } })
  }
  if (draft.template === 'charge') nodes.push({ id: 'n1', type: 'charge', params: {} })
  if (draft.template === 'head') nodes.push({ id: 'n1', type: 'head', params: { angle: draft.angle } })
  if (draft.endAction === 'charge' && draft.template !== 'charge') {
    nodes.push({ id: 'end_c', type: 'charge', params: {} })
  }
  if (draft.endAction === 'standby') {
    if (!standbyPoint) return { error: '请先在设置里指定待机点' }
    nodes.push({ id: 'end_s', type: 'auto_drive', params: { goal_name: standbyPoint } })
  }
  const edges = nodes.slice(1).map((node, i) => ({ from: nodes[i].id, to: node.id, on: 'success' as const }))
  const meta: HmiTaskMeta = {
    source: 'hmi',
    version: 1,
    kind: 'quick',
    steps: [],
    loops: 1,
    endAction: draft.endAction,
    createdTs: Date.now()
  }
  const name = QUICK_TEMPLATES.find((t) => t.id === draft.template)?.label || '快速任务'
  return { flow: { name, nodes, edges, meta: { ...meta, hidden: true } } }
}
