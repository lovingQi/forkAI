<template>
  <header data-testid="hmi-status-bar" class="bar">
    <button v-if="showBack" class="back" type="button" @click="router.back()">← {{ title }}</button>
    <span v-else class="title">{{ title }}</span>
    <div class="meta">
      <span>{{ robot.name || session.vehicleId || '未连接' }}</span>
      <span>{{ robot.connected ? '车端在线' : '车端离线' }}</span>
      <span>{{ robot.alarm === 'lost' ? '定位丢失' : `定位 ${robot.score ?? '-'}` }}</span>
      <span>{{ robot.charging ? '充电' : '电量' }} {{ robot.battery ?? '-' }}%</span>
      <span>{{ holder }}</span>
      <button class="mic" type="button" @click="hmi.voiceOpen = true">麦克风</button>
      <span class="clock">{{ clock }}</span>
    </div>
  </header>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { useHmiStore } from '@/hmi/stores/hmi'

const route = useRoute()
const router = useRouter()
const robot = useRobotStore()
const session = useSessionStore()
const hmi = useHmiStore()
const now = ref(new Date())
let timer = 0

const title = computed(() => String(route.meta.title || '首页'))
const showBack = computed(() => route.name !== 'hmi-home')
const holder = computed(() => {
  if (session.iAmHolder) return '本屏控制'
  if (session.siteHolderId) return '手机控制'
  return '无人控制'
})
const clock = computed(() => {
  const d = now.value
  const days = '日一二三四五六'
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}月${d.getDate()}日周${days[d.getDay()]} ${p(d.getHours())}:${p(d.getMinutes())}`
})

onMounted(() => {
  timer = window.setInterval(() => (now.value = new Date()), 10000)
})
onBeforeUnmount(() => window.clearInterval(timer))
</script>

<style scoped>
.bar {
  min-height: 64px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 16px;
  background: var(--hmi-card);
  border-bottom: 1px solid var(--hmi-line);
}
.back, .mic, .title { font-size: 18px; background: none; border: 0; color: var(--hmi-text); }
.back, .mic { min-height: 64px; }
.meta { display: flex; gap: 14px; align-items: center; color: var(--hmi-muted); font-size: 16px; }
.clock { color: var(--hmi-text); }
</style>
