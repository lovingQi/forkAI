<template>
  <BaseEdge :id="id" :path="edgePath" :style="edgeStyle" :marker-end="markerEnd" />
  <EdgeLabelRenderer>
    <div
      class="flow-edge-label nodrag nopan"
      :class="{
        'is-fail': isFail,
        'is-loop': isLoopBack,
        'is-drop': isDropTarget,
        'is-selected': selected
      }"
      :style="{
        transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`
      }"
    >
      <template v-if="isDropTarget">
        <span class="drop-pill">松手插入此处</span>
      </template>
      <template v-else>
        <button
          type="button"
          class="branch-btn"
          :disabled="disabled"
          :title="isLoopBack ? '循环回边（点击切换成功/失败条件）' : '点击切换 成功 / 失败 分支'"
          @click.stop="onToggle"
        >
          <span v-if="isLoopBack" class="loop-glyph">↻</span>
          <span>{{ branchText }}</span>
        </button>
        <button
          v-if="!disabled"
          type="button"
          class="del-btn"
          title="删除连线"
          aria-label="删除连线"
          @click.stop="onDelete"
        >
          ×
        </button>
      </template>
    </div>
  </EdgeLabelRenderer>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { BaseEdge, EdgeLabelRenderer, getBezierPath, type EdgeProps } from '@vue-flow/core'

const props = defineProps<
  EdgeProps & {
    isLoopBack?: boolean
    dropTarget?: boolean
    disabled?: boolean
    maxIterations?: number
  }
>()
const emit = defineEmits<{
  (e: 'toggle', edgeId: string): void
  (e: 'delete', edgeId: string): void
}>()

const isFail = computed(() => props.data?.on === 'fail')
const isLoopBack = computed(() => !!props.isLoopBack)
const isDropTarget = computed(() => !!props.dropTarget)
const disabled = computed(() => !!props.disabled)

const branchText = computed(() => {
  if (isLoopBack.value) {
    const maxIter = Number(props.maxIterations || 0)
    const suffix = maxIter > 0 ? `${maxIter}次` : '∞'
    return isFail.value ? `失败循环 ${suffix}` : `循环 ${suffix}`
  }
  return isFail.value ? '失败' : '成功'
})

/** 计算路径：循环回边绕节点下方大弧返回，避免压住主干连线。 */
const pathInfo = computed(() => {
  if (isLoopBack.value) {
    const sx = props.sourceX
    const sy = props.sourceY
    const tx = props.targetX
    const ty = props.targetY
    const loopY = Math.max(sy, ty) + Math.max(105, Math.min(200, Math.abs(sx - tx) * 0.18 + 90))
    const padX = 52
    const path = `M ${sx} ${sy} C ${sx + padX} ${sy}, ${sx + padX} ${loopY}, ${(sx + tx) / 2} ${loopY} S ${tx - padX} ${ty}, ${tx} ${ty}`
    return {
      path,
      labelX: (sx + tx) / 2,
      labelY: loopY - 2
    }
  }
  const [path, lx, ly] = getBezierPath({
    sourceX: props.sourceX,
    sourceY: props.sourceY,
    sourcePosition: props.sourcePosition,
    targetX: props.targetX,
    targetY: props.targetY,
    targetPosition: props.targetPosition
  })
  return { path, labelX: lx, labelY: ly }
})

const edgePath = computed(() => pathInfo.value.path)
const labelX = computed(() => pathInfo.value.labelX)
const labelY = computed(() => pathInfo.value.labelY)

const edgeStyle = computed(() => {
  if (isDropTarget.value) {
    return {
      stroke: '#38f8ff',
      strokeWidth: 4,
      filter: 'drop-shadow(0 0 6px rgba(56, 248, 255, 0.85))'
    }
  }
  if (isLoopBack.value) {
    return {
      stroke: isFail.value ? '#ff7a45' : '#38bdf8',
      strokeWidth: props.selected ? 3 : 2.2,
      strokeDasharray: '7 4'
    }
  }
  if (isFail.value) {
    return {
      stroke: '#ff4d4f',
      strokeWidth: props.selected ? 3 : 2,
      strokeDasharray: '6 3'
    }
  }
  return {
    stroke: props.selected ? '#b6ff3b' : '#7ee787',
    strokeWidth: props.selected ? 3 : 2
  }
})

function onToggle() {
  if (disabled.value) return
  emit('toggle', props.id)
}

function onDelete() {
  if (disabled.value) return
  emit('delete', props.id)
}
</script>

<style scoped>
.flow-edge-label {
  position: absolute;
  pointer-events: all;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  background: rgba(8, 13, 10, 0.94);
  border: 1px solid rgba(126, 231, 135, 0.48);
  border-radius: 999px;
  padding: 2px 5px;
  font-size: 11px;
  line-height: 1;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.55);
  z-index: 10;
}
.flow-edge-label.is-fail {
  border-color: rgba(255, 77, 79, 0.6);
}
.flow-edge-label.is-loop {
  border-color: rgba(56, 189, 248, 0.75);
  background: rgba(8, 18, 26, 0.96);
}
.flow-edge-label.is-selected {
  box-shadow: 0 0 0 2px rgba(182, 255, 59, 0.35);
}
.flow-edge-label.is-drop {
  border-color: #38f8ff;
  background: rgba(8, 28, 34, 0.98);
  padding: 4px 10px;
}
.drop-pill {
  color: #38f8ff;
  font-weight: 700;
  white-space: nowrap;
}
.branch-btn {
  border: none;
  background: transparent;
  color: #7ee787;
  font-size: 11px;
  font-weight: 600;
  padding: 2px 4px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
}
.flow-edge-label.is-fail .branch-btn {
  color: #ff6b6d;
}
.flow-edge-label.is-loop .branch-btn {
  color: #38bdf8;
}
.branch-btn:disabled {
  cursor: default;
  opacity: 0.75;
}
.loop-glyph {
  font-size: 13px;
  font-weight: 700;
}
.del-btn {
  border: none;
  background: rgba(255, 77, 79, 0.14);
  color: #ff7875;
  width: 17px;
  height: 17px;
  border-radius: 50%;
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  transition: background 120ms ease, color 120ms ease;
}
.del-btn:hover {
  background: #ff4d4f;
  color: #fff;
}
</style>
