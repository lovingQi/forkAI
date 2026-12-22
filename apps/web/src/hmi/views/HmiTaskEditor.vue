<template>
  <div class="editor">
    <section class="timeline-col">
      <div class="col-head">
        <h2>执行步骤序列</h2>
        <span class="badge hmi-num">{{ steps.length }} / 30 步</span>
      </div>

      <div class="steps-scroll">
        <article v-for="(step, index) in steps" :key="index" class="step hmi-card">
          <div class="step-head">
            <div class="step-title">
              <span class="step-num hmi-num">{{ String(index + 1).padStart(2, '0') }}</span>
              <strong>{{ step.point ? `前往 ${step.point}` : '请选择目标点位' }}</strong>
            </div>
            <div class="ops">
              <button type="button" class="hmi-btn sm" :disabled="index === 0" @click="move(index, -1)">
                <HmiIcon name="up" :size="18" />
                <span>上移</span>
              </button>
              <button type="button" class="hmi-btn sm" :disabled="index === steps.length - 1" @click="move(index, 1)">
                <HmiIcon name="down" :size="18" />
                <span>下移</span>
              </button>
              <button type="button" class="hmi-btn sm soft-danger" @click="steps.splice(index, 1)">
                <HmiIcon name="trash" :size="18" />
                <span>删除</span>
              </button>
            </div>
          </div>

          <div class="field-group">
            <span class="field-label">目标点位</span>
            <HmiPointPicker v-model="step.point" />
          </div>

          <div class="field-group">
            <span class="field-label">到点动作</span>
            <div class="seg-4">
              <button
                v-for="act in actionOptions"
                :key="act.id"
                type="button"
                class="hmi-btn seg-sm"
                :class="{ on: step.action === act.id }"
                @click="selectAction(step, act.id)"
              >
                <HmiIcon :name="act.icon" :size="18" />
                <span>{{ act.label }}</span>
              </button>
            </div>
            <div v-if="step.action === 'fork'" class="fork-row">
              <span>目标叉高（毫米）</span>
              <input v-model.number="step.forkPos" type="number" class="fork-input hmi-num" placeholder="叉高毫米" />
            </div>
            <div v-if="step.action === 'fork_extend'" class="fork-extend-box">
              <div class="fork-row">
                <span>目标伸缩距离（0–{{ extendLimits.max }} 毫米）</span>
                <input
                  v-model.number="step.forkExtendPos"
                  type="number"
                  :min="extendLimits.min"
                  :max="extendLimits.max"
                  class="fork-input hmi-num"
                  placeholder="伸缩毫米"
                />
              </div>
              <div class="fork-presets">
                <button type="button" class="hmi-btn sm" @click="step.forkExtendPos = 0">全缩 0mm</button>
                <button type="button" class="hmi-btn sm" @click="step.forkExtendPos = Math.round(extendLimits.max / 2)">
                  半伸 {{ Math.round(extendLimits.max / 2) }}mm
                </button>
                <button type="button" class="hmi-btn sm" @click="step.forkExtendPos = extendLimits.max">
                  全伸 {{ extendLimits.max }}mm
                </button>
              </div>
            </div>
          </div>

          <div class="field-group">
            <span class="field-label">到位停留</span>
            <div class="seg-5">
              <button
                v-for="dw in dwellOptions"
                :key="dw.value"
                type="button"
                class="hmi-btn seg-sm hmi-num"
                :class="{ on: step.dwell === dw.value }"
                @click="step.dwell = dw.value"
              >
                {{ dw.label }}
              </button>
            </div>
          </div>
        </article>

        <button
          type="button"
          class="add-step-btn"
          @click="steps.push({ point: '', action: 'none', forkPos: 120, forkExtendPos: 0, dwell: 0 })"
        >
          <HmiIcon name="plus" :size="24" />
          <span>加一步</span>
        </button>
      </div>
    </section>

    <aside class="prop-rail hmi-panel">
      <div class="rail-scroll">
        <div class="prop-block">
          <label class="prop-label" for="hmi-task-name">任务名称</label>
          <input
            id="hmi-task-name"
            v-model="name"
            type="text"
            maxlength="32"
            placeholder="输入 1～32 字任务名"
            class="name-input"
          />
        </div>

        <div class="prop-block">
          <span class="prop-label">循环次数</span>
          <div class="loop-stepper">
            <button type="button" class="hmi-btn step-sq" :disabled="loops <= 1" @click="loops = Math.max(1, loops - 1)">
              <HmiIcon name="minus" :size="22" />
            </button>
            <div class="loop-val hmi-num">
              <strong>{{ loops }}</strong>
              <span>次</span>
            </div>
            <button type="button" class="hmi-btn step-sq" :disabled="loops >= 20" @click="loops = Math.min(20, loops + 1)">
              <HmiIcon name="plus" :size="22" />
            </button>
          </div>
        </div>

        <div class="prop-block">
          <span class="prop-label">结束后动作</span>
          <div class="end-col">
            <button
              v-for="opt in endOptions"
              :key="opt.id"
              type="button"
              class="hmi-btn end-btn"
              :class="{ on: endAction === opt.id }"
              @click="endAction = opt.id"
            >
              <HmiIcon :name="opt.icon" :size="20" />
              <span>{{ opt.label }}</span>
            </button>
          </div>
        </div>
      </div>

      <button type="button" class="hmi-btn primary save-btn" @click="save">
        <HmiIcon name="save" :size="22" />
        <span>保存</span>
      </button>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createFlow, getFlow, updateFlow } from '@/api/flows'
import HmiPointPicker from '@/hmi/components/HmiPointPicker.vue'
import HmiIcon, { type HmiIconName } from '@/hmi/components/HmiIcon.vue'
import { compileTask, type HmiStep } from '@/hmi/taskCompiler'
import { useConsoleStore } from '@/stores/console'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'

const route = useRoute()
const router = useRouter()
const hmi = useHmiStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }
const name = ref('')
const steps = ref<HmiStep[]>([])
const loops = ref(1)
const endAction = ref<'none' | 'charge' | 'standby'>('none')
const createdTs = ref(Date.now())
const flowId = ref('')

const hasForkExtend = computed(() => {
  const info = robot.forkInfo
  if (!info || Object.keys(info).length === 0) return true
  return Object.prototype.hasOwnProperty.call(info, 'fork_cur_dis')
})

const actionOptions = computed<Array<{ id: HmiStep['action']; label: string; icon: HmiIconName }>>(() => {
  const base: Array<{ id: HmiStep['action']; label: string; icon: HmiIconName }> = [
    { id: 'none', label: '到点不动作', icon: 'stop' },
    { id: 'get_pallet', label: '取栈板', icon: 'pallet' },
    { id: 'fork', label: '货叉升降', icon: 'fork' }
  ]
  if (hasForkExtend.value) {
    base.push({ id: 'fork_extend', label: '插齿伸缩', icon: 'fork-extend' })
  }
  return base
})

const extendLimits = computed(() => {
  const base = consoleStore.status?.limits?.forkExtend
  const min = Math.max(0, base?.min ?? 0)
  const cap = base?.max ?? 640
  const maxDis = Number(robot.forkInfo?.fork_max_dis)
  const max = Number.isFinite(maxDis) && maxDis > min ? Math.min(Math.round(maxDis), cap) : cap
  const confirmThreshold =
    base?.confirmThreshold ?? consoleStore.status?.limits?.forkLift?.confirmThreshold ?? 100
  return { min, max, confirmThreshold }
})

function selectAction(step: HmiStep, id: HmiStep['action']) {
  step.action = id
  if (id === 'fork_extend' && step.forkExtendPos == null) {
    step.forkExtendPos = 0
  }
}

const dwellOptions = [
  { value: 0, label: '不停留' },
  { value: 10, label: '10 秒' },
  { value: 30, label: '30 秒' },
  { value: 60, label: '60 秒' },
  { value: -1, label: '一直等待' }
]

const endOptions: Array<{ id: 'none' | 'standby' | 'charge'; label: string; icon: HmiIconName }> = [
  { id: 'none', label: '停在原地', icon: 'stop' },
  { id: 'standby', label: '返回待机点', icon: 'standby' },
  { id: 'charge', label: '返回充电桩', icon: 'charge' }
]

function move(index: number, delta: number) {
  const next = index + delta
  if (next < 0 || next >= steps.value.length) return
  const [item] = steps.value.splice(index, 1)
  steps.value.splice(next, 0, item)
}

async function save() {
  if (!name.value.trim() || name.value.trim().length > 32) {
    ElMessage.warning('名称需要 1 到 32 个字')
    return
  }
  const limits = consoleStore.status?.limits?.forkLift
  const extLim = extendLimits.value
  for (const step of steps.value) {
    if (step.action === 'fork' && limits && step.forkPos != null) {
      step.forkPos = Math.min(limits.max, Math.max(limits.min, step.forkPos))
      const current = Number(robot.forkInfo?.fork_height ?? step.forkPos)
      if (Math.abs(step.forkPos - current) > limits.confirmThreshold) {
        try {
          await ElMessageBox.confirm(`叉高将调到 ${step.forkPos} 毫米`, '确认货叉', box)
        } catch {
          return
        }
      }
    }
    if (step.action === 'fork_extend') {
      if (!hasForkExtend.value) {
        ElMessage.warning('当前车型不支持插齿伸缩动作')
        return
      }
      const rawPos = Number(step.forkExtendPos)
      if (step.forkExtendPos == null || !Number.isFinite(rawPos)) {
        ElMessage.warning('请填写有效的插齿伸缩目标距离（毫米）')
        return
      }
      step.forkExtendPos = Math.min(extLim.max, Math.max(extLim.min, Math.round(rawPos)))
      const hasLiveCur =
        robot.forkInfo && Object.prototype.hasOwnProperty.call(robot.forkInfo, 'fork_cur_dis')
      const current = hasLiveCur ? Number(robot.forkInfo.fork_cur_dis ?? 0) : 0
      if (Math.abs(step.forkExtendPos - current) > extLim.confirmThreshold) {
        try {
          await ElMessageBox.confirm(`插齿伸缩将调到 ${step.forkExtendPos} 毫米`, '确认插齿伸缩', box)
        } catch {
          return
        }
      }
    }
  }
  const built = compileTask({
    name: name.value.trim(),
    steps: steps.value,
    loops: loops.value,
    endAction: endAction.value,
    standbyPoint: hmi.settings.standbyPoint,
    createdTs: createdTs.value
  })
  if (!built.flow) {
    ElMessage.warning(built.error || '无法保存')
    return
  }
  if (flowId.value) await updateFlow(flowId.value, built.flow)
  else await createFlow(built.flow)
  ElMessage.success('已保存')
  router.push('/hmi/tasks')
}

onMounted(async () => {
  const id = String(route.params.id || '')
  if (!id) return
  const flow = await getFlow(id)
  if (flow.meta?.source !== 'hmi' || !Array.isArray(flow.meta?.steps)) {
    ElMessage.warning('这个任务只能在后台编辑')
    router.replace('/hmi/tasks')
    return
  }
  flowId.value = id
  name.value = flow.name
  steps.value = flow.meta.steps
  loops.value = flow.meta.loops || 1
  endAction.value = flow.meta.endAction || 'none'
  createdTs.value = flow.meta.createdTs || Date.now()
})
</script>

<style scoped>
.editor {
  height: 100%;
  display: grid;
  grid-template-columns: 1fr 356px;
  gap: 18px;
  padding: 18px;
  box-sizing: border-box;
  min-height: 0;
}

.timeline-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
}

.col-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 4px;
}

.col-head h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 800;
}

.badge {
  padding: 5px 12px;
  border-radius: 999px;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 15px;
  font-weight: 700;
}

.steps-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-right: 4px;
}

.step {
  flex-shrink: 0;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.step-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--hmi-line);
}

.step-title {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.step-num {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  font-size: 17px;
  font-weight: 800;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.step-title strong {
  font-size: 20px;
  font-weight: 800;
}

.ops {
  display: flex;
  gap: 8px;
}

.sm {
  min-height: 52px;
  padding: 0 14px;
  font-size: 16px;
  border-radius: 14px;
}

.field-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.field-label {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.seg-4 {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}

.fork-extend-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.fork-presets {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.seg-5 {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
}

.seg-sm {
  min-height: 58px;
  padding: 0 10px;
  font-size: 16px;
  border-radius: 14px;
}

.fork-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border-radius: 14px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
}

.fork-input {
  width: 160px;
  min-height: 52px;
  border-radius: 12px;
  font-size: 20px;
  font-weight: 700;
  text-align: center;
}

.add-step-btn {
  flex-shrink: 0;
  min-height: 76px;
  border-radius: 20px;
  border: 2px dashed var(--hmi-accent-border);
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 20px;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  cursor: pointer;
  transition: transform 90ms ease;
}

.add-step-btn:active {
  transform: scale(0.98);
}

.prop-rail {
  padding: 18px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 16px;
  min-height: 0;
}

.rail-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.prop-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.prop-label {
  font-size: 15px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.name-input {
  min-height: 64px;
  border-radius: 16px;
  padding: 0 16px;
  font-size: 19px;
  font-weight: 600;
}

.loop-stepper {
  display: grid;
  grid-template-columns: 64px 1fr 64px;
  gap: 10px;
  align-items: center;
}

.step-sq {
  padding: 0;
}

.loop-val {
  min-height: 64px;
  border-radius: 16px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 6px;
}

.loop-val strong {
  font-size: 30px;
  font-weight: 800;
}

.loop-val span {
  font-size: 16px;
  color: var(--hmi-muted);
}

.end-col {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.end-btn {
  justify-content: flex-start;
  padding: 0 18px;
}

.save-btn {
  width: 100%;
  min-height: 68px;
  font-size: 21px;
  flex-shrink: 0;
}
</style>
