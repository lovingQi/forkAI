<template>
  <section data-testid="hmi-running" class="run">
    <p class="name">{{ trace.mission?.title || '任务执行中' }}</p>
    <h1>{{ current }}</h1>
    <p v-if="paused" class="paused">已暂停</p>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'

const session = useSessionStore()
const trace = useTraceStore()
const paused = computed(() => session.flowStatus === 'paused')
const current = computed(() => {
  const steps = trace.mission?.steps || []
  const hit = steps.find((s) => s.status === 'running' || s.status === 'paused')
  return hit?.label || trace.caption?.msg || '正在执行'
})
</script>

<style scoped>
.run {
  position: absolute;
  inset: 0;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 24px;
  padding: 48px;
  background: var(--hmi-bg);
  color: var(--hmi-text);
  text-align: center;
}
.name { margin: 0; font-size: 28px; color: var(--hmi-muted); }
h1 { margin: 0; font-size: clamp(64px, 7vw, 96px); font-weight: 800; line-height: 1.15; }
.paused { margin: 0; font-size: 28px; color: var(--hmi-warn); }
</style>
