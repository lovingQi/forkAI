<template>
  <div
    data-testid="hmi-idle"
    class="idle"
    @pointerdown="onDown"
    @pointermove="onMove"
    @pointerup="onUp"
    @pointercancel="onUp"
  >
    <EyesFace :pose="pose" />
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive } from 'vue'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import EyesFace from '@/hmi/eyes/EyesFace.vue'
import { EyesEngine, type EyeMood } from '@/hmi/eyes/eyesEngine'

const emit = defineEmits<{ wake: [] }>()
const robot = useRobotStore()
const session = useSessionStore()
const engine = new EyesEngine()
const pose = reactive({ ...engine.pose })
let downAt = 0
let downX = 0
let downY = 0
let dragged = false
let moved = false

function mood(): EyeMood {
  if (session.listening) return 'listening'
  if (session.speaking) return 'speaking'
  if (!robot.connected || (robot.alarm && robot.alarm !== 'normal')) return 'sad'
  if (robot.battery < 20 && !robot.charging) return 'sleepy'
  return 'normal'
}

function onDown(ev: PointerEvent) {
  downAt = performance.now()
  downX = ev.clientX
  downY = ev.clientY
  dragged = false
  moved = false
  ;(ev.currentTarget as HTMLElement).setPointerCapture(ev.pointerId)
}

function onMove(ev: PointerEvent) {
  if (!downAt) return
  const dx = ev.clientX - downX
  const dy = ev.clientY - downY
  if (Math.hypot(dx, dy) > 10) {
    dragged = true
    moved = true
  }
  if (dragged) {
    const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect()
    engine.lookAt(((ev.clientX - rect.left) / rect.width) * 2 - 1, ((ev.clientY - rect.top) / rect.height) * 2 - 1)
  }
}

function onUp() {
  const quick = performance.now() - downAt < 250 && !moved
  downAt = 0
  engine.clearLook()
  if (quick) emit('wake')
}

let alive = true

onMounted(() => {
  engine.reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  engine.start()
  const tick = () => {
    if (!alive) return
    if (!downAt) engine.setMood(mood())
    Object.assign(pose, engine.pose)
    requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
})

onBeforeUnmount(() => {
  alive = false
  engine.stop()
})
</script>

<style scoped>
.idle {
  position: fixed;
  inset: 0;
  z-index: 45;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: var(--hmi-eye-bg, var(--hmi-canvas));
  background-image: radial-gradient(680px 380px at 50% 50%, var(--hmi-accent-soft), transparent 72%);
  touch-action: none;
}
</style>
