<template>
  <canvas ref="canvas" class="nav"></canvas>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ map: Record<string, any> | null }>()
const canvas = ref<HTMLCanvasElement | null>(null)
let frame = 0
let observer: ResizeObserver | null = null

function pointsOf(map: Record<string, any>) {
  const points: Array<[number, number]> = []
  for (const row of map.ObsPoints || []) {
    if (!Array.isArray(row) || row.length < 2) continue
    const x = Number(row[0])
    for (let index = 1; index < row.length; index += 1) points.push([x, Number(row[index])])
  }
  return points
}

function draw() {
  const el = canvas.value
  const map = props.map
  if (!el || !map) return
  const ctx = el.getContext('2d')
  if (!ctx) return
  const width = el.clientWidth
  const height = el.clientHeight
  if (width < 2 || height < 2) return
  if (el.width !== width || el.height !== height) {
    el.width = width
    el.height = height
  }
  ctx.fillStyle = '#0b0f0c'
  ctx.fillRect(0, 0, width, height)
  const points = pointsOf(map)
  if (!points.length) return
  let minX = points[0][0]
  let maxX = points[0][0]
  let minY = points[0][1]
  let maxY = points[0][1]
  for (const [x, y] of points) {
    minX = Math.min(minX, x)
    maxX = Math.max(maxX, x)
    minY = Math.min(minY, y)
    maxY = Math.max(maxY, y)
  }
  const span = Math.max(maxX - minX, maxY - minY, 1)
  const scale = Math.min((width - 32) / span, (height - 32) / span)
  const cx = (minX + maxX) / 2
  const cy = (minY + maxY) / 2
  ctx.fillStyle = '#b6ff3b'
  for (const [x, y] of points) {
    const sx = width / 2 + (x - cx) * scale
    const sy = height / 2 - (y - cy) * scale
    ctx.fillRect(sx, sy, 2, 2)
  }
}

function schedule() {
  cancelAnimationFrame(frame)
  frame = requestAnimationFrame(draw)
}

watch(() => props.map, schedule)
onMounted(() => {
  schedule()
  if (canvas.value) {
    observer = new ResizeObserver(schedule)
    observer.observe(canvas.value)
  }
})
onBeforeUnmount(() => {
  cancelAnimationFrame(frame)
  observer?.disconnect()
})
</script>

<style scoped>
.nav { width: 100%; height: 100%; min-height: 420px; display: block; background: #0b0f0c; }
</style>
