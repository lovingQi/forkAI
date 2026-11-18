<template>
  <div class="panel">
    <h3>自检</h3>
    <p>core {{ check.core?.ok ? '正常' : '失败' }} · 车端 {{ check.jarvis?.ok ? '正常' : '失败' }} · {{ check.rosbridge?.detail || '' }}</p>
    <h3>车况</h3>
    <p>{{ robot.connected ? '在线' : '离线' }} · 电量 {{ robot.battery }}% · 告警 {{ robot.alarm }} · 叉高 {{ robot.forkInfo?.fork_height ?? '-' }}</p>
    <h3>建图服务</h3>
    <p>{{ mapping }}</p>
    <h3>语音模型</h3>
    <p>{{ models }}</p>
    <h3>最近记录</h3>
    <ul>
      <li v-for="entry in recent" :key="entry.id">{{ entry.cat }} {{ entry.msg }}</li>
    </ul>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { getSelfCheck, type SelfCheck } from '@/api/console'
import { getVoiceProviders } from '@/api/http'
import { mappingStatus } from '@/api/mapping'
import { useRobotStore } from '@/stores/robot'
import { useTraceStore } from '@/stores/trace'

const robot = useRobotStore()
const trace = useTraceStore()
const check = ref<Partial<SelfCheck>>({})
const mapping = ref('读取中')
const models = ref('-')
const recent = computed(() => trace.entries.filter((entry) => entry.cat === 'GUARD' || entry.cat === 'LINK').slice(-50).reverse())

onMounted(async () => {
  try {
    check.value = await getSelfCheck()
  } catch {
    check.value = {}
  }
  try {
    const status = await mappingStatus()
    mapping.value = status.activeTaskId ? `建图中 ${status.activeTaskId}` : '空闲'
  } catch {
    mapping.value = '不可用'
  }
  try {
    const providers = await getVoiceProviders()
    models.value = `识别 ${providers.asr?.selected || '-'} · 合成 ${providers.tts?.selected || '-'} · 理解 ${providers.llm?.selected || '-'}`
  } catch {
    models.value = '读取失败'
  }
})
</script>

<style scoped>
.panel { display: flex; flex-direction: column; gap: 8px; }
h3 { margin: 8px 0 0; }
p { margin: 0; }
ul { margin: 0; padding-left: 18px; max-height: 240px; overflow: auto; }
</style>
