<template>
  <div class="live">
    <canvas ref="canvas" class="map"></canvas>
    <div v-if="touchUi" class="zoom">
      <button type="button" @click="zoom(1.1)">放大</button>
      <button type="button" @click="zoom(0.9)">缩小</button>
      <button type="button" @click="fit">适配</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{
  png: ImageBitmap | null
  meta: { resolution: number; originX: number; originY: number; width: number; height: number } | null
  trajectory: number[][]
  pose: { x: number; y: number; yaw: number } | null
  scan: number[][]
  touchUi?: boolean
}>()
const canvas = ref<HTMLCanvasElement | null>(null)
const view = { cx: 0, cy: 0, scale: 40 }
let dragging = false
let lastX = 0
let lastY = 0
const pointers = new Map<number, { x: number; y: number }>()
let pinch: { dist: number; mx: number; my: number } | null = null

function zoom(factor: number) {
  view.scale = Math.max(2, Math.min(400, view.scale * factor))
  draw()
}

function draw() {
  const el = canvas.value
  if (!el) return
  const ctx = el.getContext('2d')
  if (!ctx) return
  const width = el.clientWidth
  const height = el.clientHeight
  if (el.width !== width || el.height !== height) {
    el.width = width
    el.height = height
  }
  ctx.clearRect(0, 0, width, height)
  ctx.fillStyle = getComputedStyle(el).getPropertyValue('--hud-bg') || '#0b0f0c'
  ctx.fillRect(0, 0, width, height)
  const toScreen = (x: number, y: number) => [width / 2 + (x - view.cx) * view.scale, height / 2 - (y - view.cy) * view.scale]
  if (props.png && props.meta) {
    const { originX, originY, resolution, width: cols, height: rows } = props.meta
    const [sx, sy] = toScreen(originX, originY + rows * resolution)
    ctx.imageSmoothingEnabled = false
    ctx.drawImage(props.png, sx, sy, cols * resolution * view.scale, rows * resolution * view.scale)
  }
  ctx.strokeStyle = '#b6ff3b'
  ctx.beginPath()
  props.trajectory.forEach((point, index) => {
    const [sx, sy] = toScreen(point[0], point[1])
    if (index === 0) ctx.moveTo(sx, sy)
    else ctx.lineTo(sx, sy)
  })
  ctx.stroke()
  ctx.fillStyle = '#7fd1ff'
  for (const point of props.scan) {
    const [sx, sy] = toScreen(point[0], point[1])
    ctx.fillRect(sx, sy, 2, 2)
  }
  if (props.pose) {
    const [sx, sy] = toScreen(props.pose.x, props.pose.y)
    ctx.save()
    ctx.translate(sx, sy)
    ctx.rotate(-props.pose.yaw)
    ctx.fillStyle = '#b6ff3b'
    ctx.beginPath()
    ctx.moveTo(12, 0)
    ctx.lineTo(-8, 6)
    ctx.lineTo(-8, -6)
    ctx.closePath()
    ctx.fill()
    ctx.restore()
  }
}
function fit() {
  if (!props.meta) return
  const el = canvas.value
  if (!el) return
  const worldW = props.meta.width * props.meta.resolution
  const worldH = props.meta.height * props.meta.resolution
  view.cx = props.meta.originX + worldW / 2
  view.cy = props.meta.originY + worldH / 2
  view.scale = Math.max(4, Math.min(el.clientWidth / worldW, el.clientHeight / worldH) * 0.9)
  draw()
}
watch(() => [props.png, props.trajectory, props.pose, props.scan], draw)
onMounted(() => {
  const el = canvas.value!
  const observer = new ResizeObserver(() => {
    const before = { ...view }
    draw()
    view.cx = before.cx
    view.cy = before.cy
    view.scale = before.scale
    draw()
  })
  observer.observe(el)
  el.addEventListener('pointerdown', (ev) => {
    pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY })
    if (pointers.size >= 2) {
      dragging = false
      const pts = [...pointers.values()]
      pinch = { dist: Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) || 1, mx: (pts[0].x + pts[1].x) / 2, my: (pts[0].y + pts[1].y) / 2 }
      return
    }
    dragging = true
    lastX = ev.clientX
    lastY = ev.clientY
  })
  window.addEventListener('pointerup', (ev) => {
    pointers.delete(ev.pointerId)
    if (pointers.size < 2) pinch = null
    dragging = pointers.size === 1
  })
  el.addEventListener('pointermove', (ev) => {
    if (pointers.has(ev.pointerId)) pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY })
    if (pointers.size >= 2 && pinch) {
      const pts = [...pointers.values()]
      const next = { dist: Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) || 1, mx: (pts[0].x + pts[1].x) / 2, my: (pts[0].y + pts[1].y) / 2 }
      view.scale = Math.max(2, Math.min(400, view.scale * (next.dist / pinch.dist)))
      view.cx -= (next.mx - pinch.mx) / view.scale
      view.cy += (next.my - pinch.my) / view.scale
      pinch = next
      draw()
      return
    }
    if (!dragging) return
    view.cx -= (ev.clientX - lastX) / view.scale
    view.cy += (ev.clientY - lastY) / view.scale
    lastX = ev.clientX
    lastY = ev.clientY
    draw()
  })
  el.addEventListener('wheel', (ev) => {
    ev.preventDefault()
    view.scale = Math.max(2, Math.min(400, view.scale * (ev.deltaY > 0 ? 0.9 : 1.1)))
    draw()
  }, { passive: false })
  ;(el as any)._fit = fit
  ;(el as any)._observer = observer
})
onBeforeUnmount(() => canvas.value && (canvas.value as any)._observer?.disconnect())
defineExpose({ fit })
</script>

<style scoped>
.live { position: relative; width: 100%; height: 100%; }
.map { width: 100%; height: 100%; display: block; background: var(--hud-bg, #0b0f0c); touch-action: none; }
.zoom { position: absolute; right: 12px; bottom: 12px; display: flex; gap: 8px; }
.zoom button { min-height: 56px; min-width: 56px; }
</style>
