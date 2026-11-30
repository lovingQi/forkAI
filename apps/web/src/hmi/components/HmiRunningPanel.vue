<template>
  <section data-testid="hmi-running" class="run" :class="{ isPaused: paused }">
    <div class="edge-band top" aria-hidden="true"></div>

    <div class="content">
      <p class="name">
        <span class="live-dot" aria-hidden="true"></span>
        <span>{{ trace.mission?.title || '任务执行中' }}</span>
      </p>
      <h1>{{ current }}</h1>
      <p v-if="paused" class="paused">已暂停</p>
    </div>

    <div class="edge-band bottom" aria-hidden="true"></div>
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
  position: fixed;
  inset: 0;
  z-index: 55;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 56px 64px;
  background-color: var(--hmi-canvas);
  background-image: radial-gradient(760px 440px at 50% 50%, var(--hmi-accent-soft), transparent 74%);
  color: var(--hmi-text);
  text-align: center;
  overflow: hidden;
}

.run.isPaused {
  background-image: radial-gradient(760px 440px at 50% 50%, var(--hmi-warn-soft), transparent 74%);
}

.edge-band {
  position: absolute;
  left: 0;
  right: 0;
  height: 6px;
  background: linear-gradient(
    90deg,
    transparent 0%,
    var(--hmi-accent) 30%,
    var(--hmi-accent-2) 50%,
    var(--hmi-accent) 70%,
    transparent 100%
  );
  background-size: 200% 100%;
  animation: run-sweep 2.8s linear infinite;
}

.edge-band.top {
  top: 0;
  box-shadow: 0 2px 18px var(--hmi-accent-glow);
}
.edge-band.bottom {
  bottom: 0;
  animation-direction: reverse;
  box-shadow: 0 -2px 18px var(--hmi-accent-glow);
}

.run.isPaused .edge-band {
  background: linear-gradient(90deg, transparent 0%, var(--hmi-warn) 50%, transparent 100%);
  animation: pause-breathe 2.2s ease-in-out infinite;
}

@keyframes run-sweep {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

@keyframes pause-breathe {
  0%, 100% { opacity: 0.4; }
  50% { opacity: 1; }
}

.content {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 32px;
  max-width: 1120px;
}

.name {
  margin: 0;
  padding: 12px 28px;
  border-radius: 999px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line-strong);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  font-size: 26px;
  font-weight: 700;
  color: var(--hmi-text-2);
  display: inline-flex;
  align-items: center;
  gap: 12px;
}

.live-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--hmi-accent);
  box-shadow: 0 0 12px var(--hmi-accent-glow);
  animation: dot-glow 1.8s ease-in-out infinite;
}

.run.isPaused .live-dot {
  background: var(--hmi-warn);
  box-shadow: none;
  animation: none;
}

@keyframes dot-glow {
  0%, 100% { transform: scale(0.9); opacity: 0.7; }
  50% { transform: scale(1.15); opacity: 1; }
}

h1 {
  margin: 0;
  font-size: clamp(68px, 7.6vw, 108px);
  font-weight: 800;
  line-height: 1.14;
  letter-spacing: -0.02em;
  text-wrap: balance;
}

.paused {
  margin: 0;
  padding: 10px 30px;
  border-radius: 999px;
  background: var(--hmi-warn-soft);
  border: 1px solid var(--hmi-warn);
  font-size: 26px;
  font-weight: 800;
  color: var(--hmi-warn);
  letter-spacing: 0.08em;
}
</style>
