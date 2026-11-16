<template>
  <div class="page">
    <div class="templates">
      <button
        v-for="item in QUICK_TEMPLATES"
        :key="item.id"
        type="button"
        class="hmi-btn"
        :class="{ on: draft.template === item.id }"
        @click="draft.template = item.id"
      >
        {{ item.label }}
      </button>
    </div>
    <HmiPointPicker v-if="draft.template === 'goto' || draft.template === 'pallet'" v-model="draft.point" />
    <label v-if="draft.template === 'fork'">目标叉高（毫米）<input v-model.number="draft.forkPos" type="number" /></label>
    <label v-if="draft.template === 'head'">旋转角度<input v-model.number="draft.angle" type="number" /></label>
    <label>
      结束后
      <select v-model="draft.endAction">
        <option value="none">停在原地</option>
        <option value="standby">返回待机点</option>
        <option value="charge">返回充电桩</option>
      </select>
    </label>
    <button class="hmi-btn primary" type="button" @click="run">立即执行</button>
  </div>
</template>

<script setup lang="ts">
import { reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { runAdhoc } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import HmiPointPicker from '@/hmi/components/HmiPointPicker.vue'
import { QUICK_TEMPLATES, buildQuick, type QuickDraft } from '@/hmi/quickTemplates'

const router = useRouter()
const hmi = useHmiStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const draft = reactive<QuickDraft>({ template: 'goto', point: '', forkPos: 120, angle: 90, endAction: 'none' })
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }

async function run() {
  const limits = consoleStore.status?.limits?.forkLift
  if (draft.template === 'fork' && limits) {
    draft.forkPos = Math.min(limits.max, Math.max(limits.min, draft.forkPos))
    const current = Number(robot.forkInfo?.fork_height ?? draft.forkPos)
    if (Math.abs(draft.forkPos - current) > limits.confirmThreshold) {
      await ElMessageBox.confirm(`叉高将从 ${current} 调到 ${draft.forkPos} 毫米`, '确认货叉', box)
    }
  }
  const built = buildQuick(draft, hmi.settings.standbyPoint)
  if (!built.flow) {
    ElMessage.warning(built.error || '无法生成任务')
    return
  }
  await ElMessageBox.confirm('确认周围无人后执行？', '立即执行', box)
  try {
    await runAdhoc(built.flow)
    router.push('/hmi')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '下发失败')
  }
}
</script>

<style scoped>
.page { padding: 16px; display: flex; flex-direction: column; gap: 16px; overflow: auto; }
.templates { display: flex; gap: 12px; flex-wrap: wrap; }
.templates .on { background: var(--hmi-accent); color: var(--hmi-accent-text); }
label { display: flex; flex-direction: column; gap: 8px; }
input, select { min-height: 64px; font-size: 18px; border-radius: 12px; border: 1px solid var(--hmi-line); padding: 0 12px; }
</style>
