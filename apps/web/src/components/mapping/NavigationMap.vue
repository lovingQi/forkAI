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
  const rawSpan = Math.max(maxX - minX, maxY - minY, 1)
  const fitMinX = minX >= 0 && minX <= rawSpan * 0.25 ? 0 : minX
  const fitMinY = minY >= 0 && minY <= rawSpan * 0.25 ? 0 : minY
  const spanX = Math.max(maxX - fitMinX, 1)
  const spanY = Math.max(maxY - fitMinY, 1)
  const scale = Math.min((width - 48) / spanX, (height - 48) / spanY)
  const cx = (fitMinX + maxX) / 2
  const cy = (fitMinY + maxY) / 2

  const ox = width / 2 + (0 - cx) * scale
  const oy = height / 2 - (0 - cy) * scale

  // 淡色标出非第一象限区域，并绘制 X=0 / Y=0 坐标轴
  ctx.save()
  ctx.fillStyle = 'rgba(239, 68, 68, 0.08)'
  if (ox > 0) ctx.fillRect(0, 0, Math.min(ox, width), height)
  if (oy < height) {
    const sx0 = Math.max(0, ox)
    if (sx0 < width) ctx.fillRect(sx0, Math.max(0, oy), width - sx0, height - Math.max(0, oy))
  }
  ctx.lineWidth = 1.5
  if (oy >= -2 && oy <= height + 2) {
    ctx.strokeStyle = 'rgba(239, 68, 68, 0.75)'
    ctx.beginPath()
    ctx.moveTo(Math.max(0, ox), oy)
    ctx.lineTo(width, oy)
    ctx.stroke()
  }
  if (ox >= -2 && ox <= width + 2) {
    ctx.strokeStyle = 'rgba(34, 197, 94, 0.75)'
    ctx.beginPath()
    ctx.moveTo(ox, Math.min(oy, height))
    ctx.lineTo(ox, 0)
    ctx.stroke()
  }
  if (ox >= -20 && ox <= width + 20 && oy >= -20 && oy <= height + 20) {
    ctx.fillStyle = '#e8f5e1'
    ctx.beginPath()
    ctx.arc(ox, oy, 3, 0, Math.PI * 2)
    ctx.fill()
    ctx.font = '600 11px sans-serif'
    ctx.fillText('(0,0)', ox + 6, oy + 13)
  }
  ctx.restore()

  ctx.fillStyle = '#b6ff3b'
  for (const [x, y] of points) {
    const sx = width / 2 + (x - cx) * scale
    const sy = height / 2 - (y - cy) * scale
    ctx.fillRect(sx, sy, 2, 2)
  }

  // 左上角坐标范围提示
  const inQ1 = minX >= 0 && minY >= 0
  const hud = `${inQ1 ? '第一象限 · ' : ''}X ${(minX / 1000).toFixed(1)}~${(maxX / 1000).toFixed(1)}m · Y ${(minY / 1000).toFixed(1)}~${(maxY / 1000).toFixed(1)}m`
  ctx.save()
  ctx.font = '600 12px sans-serif'
  const tw = ctx.measureText(hud).width
  ctx.fillStyle = 'rgba(11, 15, 12, 0.82)'
  ctx.fillRect(10, 10, tw + 16, 24)
  ctx.fillStyle = inQ1 ? '#86efac' : '#fca5a5'
  ctx.fillText(hud, 18, 26)
  ctx.restore()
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
