<template>
  <div class="quick">
    <aside class="tpl-rail hmi-panel">
      <div class="rail-head">任务模板</div>
      <div class="tpl-list">
        <button
          v-for="item in templateCards"
          :key="item.id"
          type="button"
          class="tpl-card"
          :class="{ on: draft.template === item.id }"
          @click="draft.template = item.id"
        >
          <span class="tpl-ico"><HmiIcon :name="item.icon" :size="24" /></span>
          <span class="tpl-meta">
            <span class="tpl-title">{{ item.label }}</span>
            <span class="tpl-desc" aria-hidden="true">{{ item.desc }}</span>
          </span>
        </button>
      </div>
    </aside>

    <section class="config-col">
      <div class="config-scroll">
        <div class="block hmi-panel">
          <div class="block-head">
            <HmiIcon :name="activeCard.icon" :size="22" class="head-ico" />
            <div>
              <h2>{{ paramHeading }}</h2>
              <p>{{ paramSub }}</p>
            </div>
          </div>

          <HmiPointPicker
            v-if="draft.template === 'goto' || draft.template === 'pallet'"
            v-model="draft.point"
            default-map-open
          />

          <div v-else-if="draft.template === 'fork'" class="num-panel">
            <div class="num-readout hmi-num">
              <strong>{{ draft.forkPos }}</strong>
              <span>mm</span>
            </div>
            <div class="stepper-row">
              <button type="button" class="hmi-btn step-btn" @click="stepFork(-20)">
                <HmiIcon name="minus" :size="22" />
                <span>20</span>
              </button>
              <input v-model.number="draft.forkPos" type="number" class="num-input hmi-num" />
              <button type="button" class="hmi-btn step-btn" @click="stepFork(20)">
                <HmiIcon name="plus" :size="22" />
                <span>20</span>
              </button>
            </div>
            <div class="preset-row">
              <button
                v-for="val in forkPresets"
                :key="val"
                type="button"
                class="hmi-btn preset-btn hmi-num"
                :class="{ on: draft.forkPos === val }"
                @click="draft.forkPos = val"
              >
                {{ val }} mm
              </button>
            </div>
          </div>

          <div v-else-if="draft.template === 'fork_extend'" class="num-panel">
            <div class="num-readout hmi-num">
              <strong>{{ draft.forkExtendPos }}</strong>
              <span>mm</span>
            </div>
            <div class="stepper-row">
              <button type="button" class="hmi-btn step-btn" @click="stepExtend(-50)">
                <HmiIcon name="minus" :size="22" />
                <span>50</span>
              </button>
              <input v-model.number="draft.forkExtendPos" type="number" class="num-input hmi-num" />
              <button type="button" class="hmi-btn step-btn" @click="stepExtend(50)">
                <HmiIcon name="plus" :size="22" />
                <span>50</span>
              </button>
            </div>
            <div class="preset-row">
              <button
                v-for="val in extendPresets"
                :key="val"
                type="button"
                class="hmi-btn preset-btn hmi-num"
                :class="{ on: draft.forkExtendPos === val }"
                @click="draft.forkExtendPos = val"
              >
                {{ val === 0 ? '0 mm (收回)' : `${val} mm` }}
              </button>
            </div>
          </div>

          <div v-else-if="draft.template === 'head'" class="num-panel">
            <div class="num-readout hmi-num">
              <strong>{{ draft.angle }}</strong>
              <span>°</span>
            </div>
            <div class="stepper-row">
              <button type="button" class="hmi-btn step-btn" @click="draft.angle -= 15">
                <HmiIcon name="minus" :size="22" />
                <span>15°</span>
              </button>
              <input v-model.number="draft.angle" type="number" class="num-input hmi-num" />
              <button type="button" class="hmi-btn step-btn" @click="draft.angle += 15">
                <HmiIcon name="plus" :size="22" />
                <span>15°</span>
              </button>
            </div>
            <div class="preset-row">
              <button
                v-for="deg in [-90, 90, 180, -180]"
                :key="deg"
                type="button"
                class="hmi-btn preset-btn hmi-num"
                :class="{ on: draft.angle === deg }"
                @click="draft.angle = deg"
              >
                {{ deg > 0 ? `+${deg}°` : `${deg}°` }}
              </button>
            </div>
          </div>

          <div v-else class="charge-ready">
            <span class="ready-ico"><HmiIcon name="charge" :size="36" /></span>
            <div>
              <strong>直接自主返航对接充电桩</strong>
              <p>当前电量 {{ robot.battery ?? '-' }}%，发车前请确保通道与充电桩区域无人员及障碍物。</p>
            </div>
          </div>
        </div>

        <div class="block hmi-panel">
          <div class="block-head compact">
            <h2>结束后动作</h2>
            <p>主任务完成后车辆的收尾行为</p>
          </div>
          <div class="seg-grid">
            <button
              v-for="opt in endOptions"
              :key="opt.id"
              type="button"
              class="hmi-btn seg-btn"
              :class="{ on: draft.endAction === opt.id }"
              @click="draft.endAction = opt.id"
            >
              <HmiIcon :name="opt.icon" :size="20" />
              <span>{{ opt.label }}</span>
            </button>
          </div>
        </div>
      </div>

      <footer class="launch-bar hmi-card">
        <div class="launch-summary">
          <span class="sum-label">即将执行</span>
          <strong class="sum-text">{{ summaryText }}</strong>
        </div>
        <button class="hmi-btn primary launch-btn" type="button" @click="run">
          <HmiIcon name="play" :size="22" />
          <span>立即执行</span>
        </button>
      </footer>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { consoleErrorMessage } from '@/api/console'
import { runAdhoc } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import HmiPointPicker from '@/hmi/components/HmiPointPicker.vue'
import HmiIcon, { type HmiIconName } from '@/hmi/components/HmiIcon.vue'
import { QUICK_TEMPLATES, buildQuick, type EndAction, type QuickDraft } from '@/hmi/quickTemplates'

const router = useRouter()
const hmi = useHmiStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const draft = reactive<QuickDraft>({
  template: 'goto',
  point: '',
  forkPos: 120,
  forkExtendPos: 0,
  angle: 90,
  endAction: 'none'
})
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }

const META: Record<QuickDraft['template'], { icon: HmiIconName; desc: string }> = {
  goto: { icon: 'pin', desc: '自主导航前往目标点' },
  pallet: { icon: 'pallet', desc: '到位识别并叉取栈板' },
  fork: { icon: 'fork', desc: '精准调节货叉高度' },
  fork_extend: { icon: 'fork-extend', desc: '精准调节插齿前移伸出' },
  charge: { icon: 'charge', desc: '自主返航对接充电桩' },
  head: { icon: 'rotate', desc: '按设定角度原地旋转' }
}

const hasForkExtend = computed(() => {
  const info = robot.forkInfo
  if (!info || Object.keys(info).length === 0) return true
  return Object.prototype.hasOwnProperty.call(info, 'fork_cur_dis')
})

const templateCards = computed(() =>
  QUICK_TEMPLATES.filter((t) => t.id !== 'fork_extend' || hasForkExtend.value).map((t) => ({
    ...t,
    ...META[t.id]
  }))
)
const activeCard = computed(
  () => templateCards.value.find((t) => t.id === draft.template) || templateCards.value[0]
)

const endOptions: Array<{ id: EndAction; label: string; icon: HmiIconName }> = [
  { id: 'none', label: '停在原地', icon: 'stop' },
  { id: 'standby', label: '返回待机点', icon: 'standby' },
  { id: 'charge', label: '返回充电桩', icon: 'charge' }
]

const forkLimits = computed(() => {
  const base = consoleStore.status?.limits?.forkLift || { min: 75, max: 210, confirmThreshold: 80 }
  const down = Number(robot.forkInfo?.fork_down)
  const up = Number(robot.forkInfo?.fork_up)
  if (Number.isFinite(down) && Number.isFinite(up) && up > 0 && down >= 0 && down < up) {
    return { ...base, min: Math.round(down), max: Math.round(up) }
  }
  return base
})
const forkPresets = computed(() => {
  const { min, max } = forkLimits.value
  return [min, Math.round((min + max) * 0.45), Math.round((min + max) * 0.75), max].filter(
    (v, i, arr) => arr.indexOf(v) === i
  )
})

function stepFork(delta: number) {
  const { min, max } = forkLimits.value
  draft.forkPos = Math.min(max, Math.max(min, Math.round((Number(draft.forkPos) || min) + delta)))
}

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
const extendPresets = computed(() => {
  const { min, max } = extendLimits.value
  return [min, Math.round(max * 0.35), Math.round(max * 0.7), max].filter((v, i, arr) => arr.indexOf(v) === i)
})

function stepExtend(delta: number) {
  const { min, max } = extendLimits.value
  draft.forkExtendPos = Math.min(max, Math.max(min, Math.round((Number(draft.forkExtendPos) || min) + delta)))
}

const paramHeading = computed(() => {
  if (draft.template === 'goto') return '选择目标点位'
  if (draft.template === 'pallet') return '选择取栈板点位'
  if (draft.template === 'fork') return '目标叉高（毫米）'
  if (draft.template === 'fork_extend') return '目标伸缩距离（毫米）'
  if (draft.template === 'head') return '旋转角度'
  return '自动充电确认'
})

const paramSub = computed(() => {
  if (draft.template === 'goto' || draft.template === 'pallet') {
    return draft.point ? `已选择点位：${draft.point}` : '请点击下方地图点位'
  }
  if (draft.template === 'fork') return `允许范围 ${forkLimits.value.min} – ${forkLimits.value.max} mm`
  if (draft.template === 'fork_extend') return `允许范围 ${extendLimits.value.min} – ${extendLimits.value.max} mm`
  if (draft.template === 'head') return '正数逆时针，负数顺时针'
  return '无需额外参数，可直接执行'
})

const summaryText = computed(() => {
  let main: string = activeCard.value.label
  if (draft.template === 'goto') main = draft.point ? `前往 ${draft.point}` : '前往（待选点位）'
  else if (draft.template === 'pallet') main = draft.point ? `前往 ${draft.point} 并取栈板` : '取栈板（待选点位）'
  else if (draft.template === 'fork') main = `货叉升降至 ${draft.forkPos} mm`
  else if (draft.template === 'fork_extend') main = `插齿伸缩至 ${draft.forkExtendPos} mm`
  else if (draft.template === 'head') main = `原地旋转 ${draft.angle}°`
  const tail = endOptions.find((o) => o.id === draft.endAction)?.label
  return draft.endAction === 'none' ? main : `${main} → ${tail}`
})

async function run() {
  if (robot.isManualMode) {
    ElMessage.warning('当前处于手动模式，请切回自动模式后再下发指令')
    return
  }
  const limits = forkLimits.value
  if (draft.template === 'fork') {
    const rawPos = Number(draft.forkPos)
    if (!Number.isFinite(rawPos)) {
      ElMessage.warning('请输入有效的目标叉高（毫米）')
      return
    }
    draft.forkPos = Math.min(limits.max, Math.max(limits.min, Math.round(rawPos)))
    const current = Number(robot.forkInfo?.fork_height ?? limits.min)
    if (Math.abs(draft.forkPos - current) > limits.confirmThreshold) {
      try {
        await ElMessageBox.confirm(`叉高将从 ${current} 调到 ${draft.forkPos} 毫米`, '确认货叉', box)
      } catch {
        return
      }
    }
  }
  if (draft.template === 'fork_extend') {
    if (!hasForkExtend.value) {
      ElMessage.warning('当前车型不支持插齿伸缩')
      return
    }
    const extLim = extendLimits.value
    const rawPos = Number(draft.forkExtendPos)
    if (draft.forkExtendPos == null || !Number.isFinite(rawPos)) {
      ElMessage.warning('请输入有效的伸缩目标距离（毫米）')
      return
    }
    const target = Math.min(extLim.max, Math.max(extLim.min, Math.round(rawPos)))
    draft.forkExtendPos = target
    const hasLiveCur =
      robot.forkInfo && Object.prototype.hasOwnProperty.call(robot.forkInfo, 'fork_cur_dis')
    const current = hasLiveCur ? Number(robot.forkInfo.fork_cur_dis ?? 0) : 0
    if (Math.abs(target - current) > extLim.confirmThreshold) {
      try {
        await ElMessageBox.confirm(`插齿伸缩将从 ${current} 调到 ${target} 毫米`, '确认插齿伸缩', box)
      } catch {
        return
      }
    }
  }
  const built = buildQuick(draft, hmi.settings.standbyPoint)
  if (!built.flow) {
    ElMessage.warning(built.error || '无法生成任务')
    return
  }
  try {
    await ElMessageBox.confirm('确认周围无人后执行？', '立即执行', box)
  } catch {
    return
  }
  try {
    await runAdhoc(built.flow)
    router.push('/hmi')
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}
</script>

<style scoped>
.quick {
  height: 100%;
  display: grid;
  grid-template-columns: 320px 1fr;
  gap: 18px;
  padding: 18px;
  box-sizing: border-box;
  min-height: 0;
}

.tpl-rail {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
  overflow: auto;
}

.rail-head {
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--hmi-muted);
  padding: 2px 6px;
}

.tpl-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.tpl-card {
  position: relative;
  min-height: 82px;
  padding: 14px 16px;
  border-radius: 18px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  box-shadow: var(--hmi-chamfer);
  display: flex;
  align-items: center;
  gap: 14px;
  text-align: left;
  cursor: pointer;
  transition: transform 90ms ease, border-color 140ms ease, background-color 140ms ease;
}

.tpl-card:active {
  transform: scale(0.97);
}

.tpl-ico {
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-accent);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.tpl-meta {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.tpl-title {
  font-size: 20px;
  font-weight: 800;
}

.tpl-desc {
  font-size: 14px;
  color: var(--hmi-muted);
}

.tpl-card.on {
  background: linear-gradient(135deg, #162b63 0%, #1d4ed8 60%, #2563eb 100%);
  border-color: rgba(147, 197, 253, 0.35);
  color: #ffffff;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.24),
    0 10px 24px var(--hmi-accent-glow);
}

.tpl-card.on .tpl-ico {
  background: rgba(255, 255, 255, 0.16);
  border-color: rgba(255, 255, 255, 0.28);
  color: #ffffff;
}

.tpl-card.on .tpl-desc {
  color: rgba(226, 238, 255, 0.85);
}

.config-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
}

.config-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.block {
  padding: 15px 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.block-head {
  display: flex;
  align-items: center;
  gap: 12px;
}

.block-head.compact {
  justify-content: space-between;
}

.head-ico {
  color: var(--hmi-accent);
}

.block-head h2 {
  margin: 0;
  font-size: 21px;
  font-weight: 800;
}

.block-head p {
  margin: 2px 0 0;
  font-size: 15px;
  color: var(--hmi-muted);
}

.num-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.num-readout {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 8px;
  padding: 14px;
  border-radius: 18px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
}

.num-readout strong {
  font-size: 48px;
  font-weight: 800;
  color: var(--hmi-accent);
}

.num-readout span {
  font-size: 20px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.stepper-row {
  display: grid;
  grid-template-columns: 140px 1fr 140px;
  gap: 12px;
}

.num-input {
  min-height: 64px;
  border-radius: 16px;
  font-size: 24px;
  font-weight: 700;
  text-align: center;
  padding: 0 16px;
}

.preset-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.preset-btn {
  min-height: 64px;
  font-size: 18px;
}

.charge-ready {
  padding: 24px;
  border-radius: 18px;
  background: var(--hmi-ok-soft);
  border: 1px solid transparent;
  display: flex;
  align-items: center;
  gap: 18px;
}

.ready-ico {
  width: 68px;
  height: 68px;
  border-radius: 20px;
  background: var(--hmi-surface-2);
  color: var(--hmi-ok);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.charge-ready strong {
  display: block;
  font-size: 21px;
  margin-bottom: 6px;
}

.charge-ready p {
  margin: 0;
  font-size: 16px;
  color: var(--hmi-text-2);
}

.seg-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.seg-btn {
  min-height: 64px;
}

.launch-bar {
  padding: 14px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  flex-shrink: 0;
}

.launch-summary {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.sum-label {
  font-size: 13px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.sum-text {
  font-size: 20px;
  font-weight: 800;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.launch-btn {
  min-width: 220px;
  min-height: 68px;
  font-size: 21px;
  flex-shrink: 0;
}
</style>
