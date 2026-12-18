<template>
  <section class="fork forkai-fork-panel">
    <h3>货叉</h3>
    <div class="axis">
      <div class="lift-top">
        <div class="lift-meta">
          <header>
            <span>升降</span>
            <strong class="val">{{ height }} mm</strong>
          </header>
          <span class="hmi-range-note">行程 {{ liftMin }} – {{ liftMax }} mm</span>
        </div>
        <HmiForkGauge
          class="hmi-only-gauge"
          :height="height"
          :min="liftMin"
          :max="liftMax"
          :target="liftTarget"
          mode="detail"
        />
      </div>
      <div class="ops">
        <el-button :disabled="disabled" @click="step('lift', liftStep)">升 {{ liftStep }}</el-button>
        <el-button :disabled="disabled" @click="step('lift', -liftStep)">降 {{ liftStep }}</el-button>
        <el-input-number v-model="liftTarget" :disabled="disabled" :min="liftMin" :max="liftMax" />
        <el-button :disabled="disabled" @click="go('lift', liftTarget)">到此高度</el-button>
      </div>
    </div>
    <div v-if="extendShown" class="axis">
      <header>
        <span>伸缩</span>
        <strong class="val">{{ reach }} mm</strong>
      </header>
      <div class="ops">
        <el-button :disabled="disabled" @click="step('extend', extStep)">伸 {{ extStep }}</el-button>
        <el-button :disabled="disabled" @click="step('extend', -extStep)">缩 {{ extStep }}</el-button>
        <el-input-number v-model="extTarget" :disabled="disabled" :min="0" :max="extMax" />
        <el-button :disabled="disabled" @click="go('extend', extTarget)">到此位置</el-button>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { consoleErrorMessage, consoleFork } from '@/api/console'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import HmiForkGauge from '@/hmi/components/HmiForkGauge.vue'

const props = defineProps<{ disabled?: boolean }>()
const robot = useRobotStore()
const consoleStore = useConsoleStore()
const height = computed(() => Number(robot.forkInfo?.fork_height ?? 0))
const reach = computed(() => Number(robot.forkInfo?.fork_cur_dis ?? 0))
const extendShown = computed(() => robot.forkInfo && Object.prototype.hasOwnProperty.call(robot.forkInfo, 'fork_cur_dis'))
const liftMin = computed(() => {
  const down = Number(robot.forkInfo?.fork_down)
  const up = Number(robot.forkInfo?.fork_up)
  if (Number.isFinite(down) && Number.isFinite(up) && up > 0 && down >= 0 && down < up) return Math.round(down)
  return consoleStore.status?.limits.forkLift.min ?? 75
})
const liftMax = computed(() => {
  const down = Number(robot.forkInfo?.fork_down)
  const up = Number(robot.forkInfo?.fork_up)
  if (Number.isFinite(down) && Number.isFinite(up) && up > 0 && down >= 0 && down < up) return Math.round(up)
  return consoleStore.status?.limits.forkLift.max ?? 210
})
const liftStep = computed(() => consoleStore.status?.limits.forkLift.step ?? 50)
const extMax = computed(() => {
  const reported = Number(robot.forkInfo?.fork_max_dis ?? consoleStore.status?.limits.forkExtend.max ?? 640)
  const cap = consoleStore.status?.limits.forkExtend.max ?? 640
  return Math.min(reported, cap)
})
const extStep = computed(() => consoleStore.status?.limits.forkExtend.step ?? 50)
const liftTarget = ref(0)
const extTarget = ref(0)
watch(height, (v) => (liftTarget.value = v), { immediate: true })
watch(reach, (v) => (extTarget.value = v), { immediate: true })

async function send(body: { axis: 'lift' | 'extend'; mode: 'step' | 'target'; delta?: number; pos?: number }, confirm = false) {
  if (props.disabled) return
  try {
    await consoleFork({ ...body, confirm })
  } catch (e: any) {
    if (e?.response?.data?.error === 'confirm_required') {
      const current = e.response.data.current
      const target = e.response.data.target
      try {
        await ElMessageBox.confirm(`目标 ${target} mm，当前 ${current} mm，确认执行？`, '货叉确认', {
          type: 'warning',
          confirmButtonText: '确定',
          cancelButtonText: '取消'
        })
      } catch {
        return
      }
      try {
        await consoleFork({ ...body, confirm: true })
      } catch (err: any) {
        ElMessage.error(consoleErrorMessage(err))
      }
      return
    }
    ElMessage.error(consoleErrorMessage(e))
  }
}
function step(axis: 'lift' | 'extend', delta: number) {
  return send({ axis, mode: 'step', delta })
}
function go(axis: 'lift' | 'extend', pos: number) {
  return send({ axis, mode: 'target', pos })
}
</script>

<style scoped>
.fork h3 {
  margin: 0 0 8px;
  font-size: 14px;
  color: var(--hud-accent, #b6ff3b);
}
.axis {
  margin-bottom: 12px;
}
.axis header {
  display: flex;
  justify-content: space-between;
  margin-bottom: 6px;
}
.val {
  font-variant-numeric: tabular-nums;
}
.ops {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
@media (max-width: 767px) {
  .ops {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .ops :deep(.el-button) {
    margin-left: 0;
  }
  .ops :deep(.el-input-number) {
    width: 100%;
  }
}
.hmi-only-gauge,
.hmi-range-note {
  display: none;
}
</style>

<style>
html[data-hmi-theme] .forkai-fork-panel {
  padding: 14px 16px;
  border-radius: 18px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
}
html[data-hmi-theme] .forkai-fork-panel .lift-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
html[data-hmi-theme] .forkai-fork-panel .lift-meta {
  flex: 1;
  min-width: 0;
}
html[data-hmi-theme] .forkai-fork-panel .hmi-only-gauge {
  display: inline-flex;
}
html[data-hmi-theme] .forkai-fork-panel .hmi-range-note {
  display: block;
  font-size: 13px;
  color: var(--hmi-muted);
  font-variant-numeric: tabular-nums;
}
html[data-hmi-theme] .forkai-fork-panel h3 {
  margin: 0 0 10px;
  font-size: 15px;
  font-weight: 700;
  color: var(--hmi-muted);
}
html[data-hmi-theme] .forkai-fork-panel .axis:last-child {
  margin-bottom: 0;
}
html[data-hmi-theme] .forkai-fork-panel .axis header {
  font-size: 16px;
  font-weight: 700;
  color: var(--hmi-text);
  margin-bottom: 10px;
}
html[data-hmi-theme] .forkai-fork-panel .axis header .val {
  color: var(--hmi-accent);
  font-size: 18px;
}
html[data-hmi-theme] .forkai-fork-panel .ops {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
html[data-hmi-theme] .forkai-fork-panel .ops .el-button {
  margin: 0;
  min-height: 48px;
  border-radius: 12px;
  font-size: 16px;
  font-weight: 700;
  background: var(--hmi-surface-1);
  border-color: var(--hmi-line-strong);
  color: var(--hmi-text);
}
html[data-hmi-theme] .forkai-fork-panel .ops .el-input-number {
  width: 100%;
  height: 48px;
}
html[data-hmi-theme] .forkai-fork-panel .ops .el-input-number .el-input__wrapper {
  border-radius: 12px;
  background: var(--hmi-surface-inset);
}
</style>
