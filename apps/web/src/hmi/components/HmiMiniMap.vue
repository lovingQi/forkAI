<template>
  <div class="minimap" aria-hidden="true">
    <div class="map-head">
      <span class="map-title">
        <HmiIcon name="map" :size="15" />
        <span>{{ mapTitle }}</span>
      </span>
      <div class="legend">
        <span class="leg"><i class="dot veh"></i>本车</span>
        <span class="leg"><i class="dot sel"></i>已选</span>
        <span v-if="hasCraftSlots" class="leg" data-testid="minimap-legend-slot"><i class="dot slot"></i>库位点</span>
        <span v-if="screenChargeNodes.length" class="leg"><i class="dot chg"></i>充电点</span>
        <span class="tip">点节点可直接选中</span>
      </div>
    </div>

    <div class="viewport">
      <canvas ref="obsCanvas" class="obs-layer" :width="VW * 2" :height="VH * 2"></canvas>
      <svg class="vec-layer" :viewBox="`0 0 ${VW} ${VH}`" preserveAspectRatio="xMidYMid meet">
        <defs>
          <pattern id="mini-grid" width="32" height="32" patternUnits="userSpaceOnUse">
            <path d="M 32 0 L 0 0 0 32" fill="none" class="grid-line" stroke-width="0.7" />
          </pattern>
        </defs>
        <rect :width="VW" :height="VH" fill="url(#mini-grid)" />

        <!-- 路网拓扑连线（直线与贝塞尔曲线） -->
        <g class="edges">
          <path v-for="(d, idx) in edgePaths" :key="idx" :d="d" class="edge-line" />
        </g>

        <!-- 当前车体到已选点位的虚线引导 -->
        <line
          v-if="vehPos && selectedPos"
          :x1="vehPos.x"
          :y1="vehPos.y"
          :x2="selectedPos.x"
          :y2="selectedPos.y"
          class="aim-line"
        />

        <!-- 实时车体位置与朝向 -->
        <g v-if="vehPos" :transform="`translate(${vehPos.x.toFixed(1)}, ${vehPos.y.toFixed(1)})`" class="veh-group">
          <circle r="15" class="veh-halo" />
          <g :transform="`rotate(${(-vehYaw).toFixed(1)})`">
            <polygon points="11,0 -7,-6.5 -4,0 -7,6.5" class="veh-arrow" />
          </g>
        </g>

        <!-- 可点击地图点位节点（已配取/放货工艺的库位点采用地面库位框 + 托盘图标 + 工艺标签突出） -->
        <g
          v-for="node in screenNodes"
          :key="node.name"
          :transform="`translate(${node.x.toFixed(1)}, ${node.y.toFixed(1)})`"
          class="pt-node"
          :class="{ on: node.name === selected, slot: node.craft.isSlot }"
          :data-slot="node.craft.isSlot ? node.craft.kind : undefined"
          @click="emit('select', node.name)"
        >
          <circle r="24" fill="transparent" />
          <template v-if="node.craft.isSlot">
            <rect
              v-if="node.name === selected"
              x="-14.5"
              y="-14.5"
              width="29"
              height="29"
              rx="6.5"
              class="slot-sel-ring"
            />
            <!-- 地面库位框与四角地标线 -->
            <rect x="-11" y="-11" width="22" height="22" rx="4" class="slot-bay-bg" />
            <path
              d="M -11 -6 V -11 H -6 M 6 -11 H 11 V -6 M 11 6 V 11 H 6 M -6 11 H -11 V 6"
              fill="none"
              class="slot-bay-corners"
            />
            <!-- 中心橙色托盘货箱徽章 -->
            <rect x="-7.5" y="-7.5" width="15" height="15" rx="3.5" class="slot-badge" />
            <rect x="-4" y="-4.4" width="8" height="4.4" rx="0.9" class="slot-glyph" />
            <rect x="-0.75" y="-4.4" width="1.5" height="1.8" class="slot-glyph-notch" />
            <rect x="-4.7" y="0.9" width="9.4" height="1.4" class="slot-glyph" />
            <rect x="-4.3" y="2.3" width="1.7" height="1.8" class="slot-glyph" />
            <rect x="-0.85" y="2.3" width="1.7" height="1.8" class="slot-glyph" />
            <rect x="2.6" y="2.3" width="1.7" height="1.8" class="slot-glyph" />
            <!-- 双段库位胶囊标签：[取/放] + 点位名 -->
            <g transform="translate(0, -18)">
              <rect :x="-node.labelW / 2" y="-12" :width="node.labelW" height="20" rx="6" class="slot-tag-bg" />
              <rect
                :x="-node.labelW / 2 + 3"
                y="-9.5"
                :width="node.chipW"
                height="15"
                rx="3.5"
                class="slot-chip-bg"
                :style="{ fill: node.name === selected ? '#78350f' : node.chipColor }"
              />
              <text :x="-node.labelW / 2 + 3 + node.chipW / 2" y="1.5" class="slot-chip-txt">{{ node.craft.shortTag }}</text>
              <text :x="-node.labelW / 2 + 3 + node.chipW + 5" y="2" class="slot-tag-txt">{{ node.name }}</text>
            </g>
          </template>
          <template v-else>
            <circle v-if="node.name === selected" r="14" class="node-halo" />
            <circle :r="node.name === selected ? 7.5 : 5.8" class="node-dot" />
            <g transform="translate(0, -16)">
              <rect :x="-node.labelW / 2" y="-12" :width="node.labelW" height="20" rx="6" class="node-tag-bg" />
              <text y="2" class="node-tag-txt">{{ node.name }}</text>
            </g>
          </template>
        </g>

        <!-- 充电点位标识（Dock / ChargingPoint，不遮挡底层路径点点击） -->
        <g
          v-for="cp in screenChargeNodes"
          :key="cp.key"
          :transform="`translate(${cp.x.toFixed(1)}, ${cp.y.toFixed(1)})`"
          class="charge-node"
        >
          <circle :r="cp.overlap ? 12.5 : 11" class="charge-halo" />
          <circle v-if="!cp.overlap" r="7.5" class="charge-dot" />
          <path
            v-if="!cp.overlap"
            d="M 1.0 -4.8 L -2.8 0.5 L 0.2 0.5 L -1.0 4.8 L 2.8 -0.5 L -0.2 -0.5 Z"
            class="charge-bolt"
          />
          <g :transform="cp.overlap ? 'translate(0, 21)' : 'translate(0, -16)'">
            <rect :x="-cp.labelW / 2" y="-10" :width="cp.labelW" height="19" rx="6" class="charge-tag-bg" />
            <text y="3" class="charge-tag-txt">⚡ {{ cp.name }}</text>
          </g>
        </g>
      </svg>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRobotStore } from '@/stores/robot'
import { useHmiStore } from '@/hmi/stores/hmi'
import { formatMapLabelPreserve2dExt } from '@/utils/telemetry'
import { describePointCraft, findPointProfile, getSlotPalette, type PointCraftInfo } from '@/utils/pointCraft'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const props = defineProps<{ selected: string }>()
const emit = defineEmits<{ select: [string] }>()

const robot = useRobotStore()
const hmi = useHmiStore()
const obsCanvas = ref<HTMLCanvasElement | null>(null)
const mapTitle = computed(() => formatMapLabelPreserve2dExt(robot.mapName) || '仓库点位缩略图')

const VW = 640
const VH = 172

interface WorldPt {
  x: number
  y: number
}

interface RawNode {
  name: string
  x: number
  y: number
}

function parsePose(s?: string): WorldPt {
  if (!s) return { x: 0, y: 0 }
  const parts = String(s).trim().split(/\s+/).map(Number)
  return { x: Number.isFinite(parts[0]) ? parts[0] : 0, y: Number.isFinite(parts[1]) ? parts[1] : 0 }
}

const rawNodes = computed<RawNode[]>(() => {
  const list = robot.map?.data?.Objs?.PathPoint
  if (!Array.isArray(list)) return []
  const seen = new Set<string>()
  const out: RawNode[] = []
  for (const pp of list) {
    const name = String(pp?.name || '')
    if (!name || seen.has(name)) continue
    seen.add(name)
    const pt = parsePose(pp.pose)
    out.push({ name, x: pt.x, y: pt.y })
  }
  return out
})

const rawChargeNodes = computed<Array<RawNode & { key: string; overlap: boolean }>>(() => {
  const objs = robot.map?.data?.Objs
  if (!objs || typeof objs !== 'object') return []
  const rawList: any[] = []
  for (const grp of ['Dock', 'dock', 'ChargingPoint'] as const) {
    if (Array.isArray(objs[grp])) rawList.push(...objs[grp])
  }
  const seen = new Set<string>()
  const out: Array<RawNode & { key: string; overlap: boolean }> = []
  for (const item of rawList) {
    if (!item || typeof item !== 'object' || !item.pose) continue
    const parts = String(item.pose).trim().split(/\s+/).map(Number)
    if (parts.length < 2 || !Number.isFinite(parts[0]) || !Number.isFinite(parts[1])) continue
    const x = parts[0]
    const y = parts[1]
    const name = String(item.name || '').trim() || '充电点'
    const key = `${name}@${Math.round(x)},${Math.round(y)}`
    if (seen.has(key)) continue
    seen.add(key)
    const overlap = rawNodes.value.some((n) => Math.hypot(n.x - x, n.y - y) <= 200)
    out.push({ key, name, x, y, overlap })
  }
  return out
})

const nodeMap = computed(() => {
  const map: Record<string, WorldPt> = {}
  for (const n of rawNodes.value) map[n.name] = { x: n.x, y: n.y }
  return map
})

const rawEdges = computed(() => {
  const list = robot.map?.data?.Objs?.PathPoint
  if (!Array.isArray(list)) return []
  const pts = nodeMap.value
  const edges: Array<{ a: WorldPt; b: WorldPt; c1?: WorldPt; c2?: WorldPt }> = []
  const seen = new Set<string>()
  for (const pp of list) {
    const from = String(pp?.name || '')
    const a = pts[from]
    if (!a) continue
    if (Array.isArray(pp.connections) && pp.connections.length) {
      for (const con of pp.connections) {
        const to = String(con?.name || '')
        const b = pts[to]
        if (!b) continue
        const type = Number(con.type) || 0
        const key = type === 1 ? `${from}->${to}:1` : [from, to].sort().join('--')
        if (seen.has(key)) continue
        seen.add(key)
        if (type === 1) {
          const x1 = Number(con.x1) || 0
          const y1 = Number(con.y1) || 0
          const x2 = Number(con.x2) || 0
          const y2 = Number(con.y2) || 0
          if (x1 || y1 || x2 || y2) {
            edges.push({ a, b, c1: { x: a.x + x1, y: a.y + y1 }, c2: { x: a.x + x2, y: a.y + y2 } })
            continue
          }
        }
        edges.push({ a, b })
      }
    } else if (pp.vertex) {
      for (const nb of String(pp.vertex).trim().split(/\s+/)) {
        const b = pts[nb]
        if (!b) continue
        const key = [from, nb].sort().join('--')
        if (seen.has(key)) continue
        seen.add(key)
        edges.push({ a, b })
      }
    }
  }
  return edges
})

const viewport = computed(() => {
  const nodes = rawNodes.value
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  const include = (x: number, y: number) => {
    if (x < minX) minX = x
    if (x > maxX) maxX = x
    if (y < minY) minY = y
    if (y > maxY) maxY = y
  }
  for (const n of nodes) include(n.x, n.y)
  for (const c of rawChargeNodes.value) include(c.x, c.y)

  const [rx, ry] = robot.pose
  const hasPose = robot.connected && Number.isFinite(rx) && Number.isFinite(ry)
  if (hasPose && nodes.length) {
    const cx = (minX + maxX) / 2
    const cy = (minY + maxY) / 2
    const diag = Math.max(4000, Math.hypot(maxX - minX, maxY - minY))
    if (Math.hypot(rx - cx, ry - cy) < diag * 2.2) include(rx, ry)
  } else if (hasPose) {
    include(rx, ry)
  }

  if (!Number.isFinite(minX)) {
    return { cx: 0, cy: 0, scale: 0.04 }
  }
  const spanX = Math.max(2400, maxX - minX)
  const spanY = Math.max(1200, maxY - minY)
  const padW = VW - 96
  const padH = VH - 72
  const scale = Math.min(padW / spanX, padH / spanY)
  return {
    cx: (minX + maxX) / 2,
    cy: (minY + maxY) / 2,
    scale
  }
})

function toScreen(pt: WorldPt): WorldPt {
  const { cx, cy, scale } = viewport.value
  return {
    x: VW / 2 + (pt.x - cx) * scale,
    y: VH / 2 - (pt.y - cy) * scale + 2
  }
}

const screenNodes = computed(() => {
  void robot.pointProfilesVersion
  const light = hmi.settings.theme === 'light'
  const items = rawNodes.value.map((n) => {
    const p = toScreen(n)
    const craft: PointCraftInfo = describePointCraft(findPointProfile(robot.pointProfiles, n.name))
    const chipW = craft.isSlot ? (craft.kind === 'both' ? 30 : 18) : 0
    const nameW = Math.max(18, n.name.length * 8.5 + 8)
    const labelW = craft.isSlot ? Math.max(46, 3 + chipW + 5 + nameW + 6) : Math.max(30, n.name.length * 10 + 16)
    const chipColor = craft.isSlot ? getSlotPalette(craft.kind, light).chipBg : ''
    return { name: n.name, x: p.x, y: p.y, labelW, chipW, chipColor, craft }
  })
  // 普通点底层、库位点中层、已选点置顶，避免库位点被普通路径点遮挡
  return items.sort((a, b) => {
    const rank = (item: (typeof items)[number]) =>
      item.name === props.selected ? 2 : item.craft.isSlot ? 1 : 0
    return rank(a) - rank(b)
  })
})

const hasCraftSlots = computed(() => screenNodes.value.some((n) => n.craft.isSlot))

const screenChargeNodes = computed(() =>
  rawChargeNodes.value.map((c) => {
    const p = toScreen(c)
    const labelW = Math.max(48, (c.name.length + 2) * 9 + 16)
    return { key: c.key, name: c.name, x: p.x, y: p.y, overlap: c.overlap, labelW }
  })
)

const edgePaths = computed(() =>
  rawEdges.value.map((e) => {
    const a = toScreen(e.a)
    const b = toScreen(e.b)
    if (e.c1 && e.c2) {
      const c1 = toScreen(e.c1)
      const c2 = toScreen(e.c2)
      return `M ${a.x.toFixed(1)} ${a.y.toFixed(1)} C ${c1.x.toFixed(1)} ${c1.y.toFixed(1)}, ${c2.x.toFixed(1)} ${c2.y.toFixed(1)}, ${b.x.toFixed(1)} ${b.y.toFixed(1)}`
    }
    return `M ${a.x.toFixed(1)} ${a.y.toFixed(1)} L ${b.x.toFixed(1)} ${b.y.toFixed(1)}`
  })
)

const vehYaw = computed(() => (Number.isFinite(robot.pose[2]) ? robot.pose[2] : 0))
const vehPos = computed(() => {
  if (!robot.connected) return null
  const [x, y] = robot.pose
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null
  const p = toScreen({ x, y })
  if (p.x < -20 || p.x > VW + 20 || p.y < -20 || p.y > VH + 20) return null
  return p
})

const selectedPos = computed(() => {
  if (!props.selected) return null
  const hit = screenNodes.value.find((n) => n.name === props.selected)
  return hit ? { x: hit.x, y: hit.y } : null
})

function drawObstacles() {
  const cv = obsCanvas.value
  if (!cv) return
  const ctx = cv.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, cv.width, cv.height)
  const obs = robot.map?.data?.ObsPoints
  if (!Array.isArray(obs) || !obs.length) return

  const dark = hmi.settings.theme === 'dark'
  ctx.fillStyle = dark ? 'rgba(148, 163, 184, 0.36)' : 'rgba(71, 85, 105, 0.30)'
  const { cx, cy, scale } = viewport.value
  const sx = cv.width / VW
  const sy = cv.height / VH

  // 降采样上限防止超大地图绘制耗时
  const stride = obs.length > 2400 ? Math.ceil(obs.length / 2400) : 1
  for (let r = 0; r < obs.length; r += stride) {
    const row = obs[r]
    if (!Array.isArray(row) || row.length < 2) continue
    const wx = row[0]
    const px = (VW / 2 + (wx - cx) * scale) * sx
    if (px < -4 || px > cv.width + 4) continue
    for (let i = 1; i < row.length; i++) {
      const py = (VH / 2 - (row[i] - cy) * scale + 6) * sy
      if (py >= -4 && py <= cv.height + 4) {
        ctx.fillRect(px, py, 2.2, 2.2)
      }
    }
  }
}

onMounted(drawObstacles)
watch([() => robot.map?.data, () => robot.mapVersion, viewport, () => hmi.settings.theme], drawObstacles)
</script>

<style scoped>
.minimap {
  border-radius: 16px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-inset);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.map-head {
  padding: 8px 14px;
  background: var(--hmi-surface-2);
  border-bottom: 1px solid var(--hmi-line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 13px;
}

.map-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 700;
  color: var(--hmi-text-2);
}

.legend {
  display: flex;
  align-items: center;
  gap: 12px;
  color: var(--hmi-muted);
}

.leg {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-weight: 600;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}

.dot.veh { background: var(--hmi-ok); }
.dot.sel { background: var(--hmi-accent); }
.dot.slot {
  border-radius: 2.5px;
  background: #ea580c;
  box-shadow: 0 0 0 1.2px #fb923c;
}
.dot.chg { background: #10b981; }

.tip {
  opacity: 0.85;
}

.viewport {
  position: relative;
  width: 100%;
  aspect-ratio: 640 / 172;
  max-height: 162px;
}

.obs-layer,
.vec-layer {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  display: block;
}

.grid-line {
  stroke: var(--hmi-line);
}

.edge-line {
  fill: none;
  stroke: var(--hmi-accent);
  stroke-width: 2.4;
  stroke-linecap: round;
  opacity: 0.42;
}

.aim-line {
  stroke: var(--hmi-accent-2, var(--hmi-accent));
  stroke-width: 2;
  stroke-dasharray: 5 5;
  opacity: 0.82;
}

.veh-halo {
  fill: var(--hmi-ok);
  opacity: 0.22;
}

.veh-arrow {
  fill: var(--hmi-ok);
  stroke: var(--hmi-surface-2);
  stroke-width: 1.4;
}

.pt-node {
  cursor: pointer;
}

.node-halo {
  fill: var(--hmi-accent);
  opacity: 0.24;
}

.node-dot {
  fill: var(--hmi-surface-2);
  stroke: var(--hmi-accent);
  stroke-width: 2.6;
  transition: r 120ms ease;
}

.pt-node.on .node-dot {
  fill: var(--hmi-accent);
  stroke: #ffffff;
  stroke-width: 2.2;
}

.node-tag-bg {
  fill: var(--hmi-surface-2);
  stroke: var(--hmi-line-strong);
  stroke-width: 1;
}

.node-tag-txt {
  font-size: 12px;
  font-weight: 800;
  text-anchor: middle;
  fill: var(--hmi-text);
  font-family: 'JetBrains Mono', Consolas, monospace;
}

.pt-node.on .node-tag-bg {
  fill: var(--hmi-accent);
  stroke: transparent;
}

.pt-node.on .node-tag-txt {
  fill: var(--hmi-accent-text);
}

.slot-sel-ring {
  fill: rgba(250, 204, 21, 0.26);
  stroke: #facc15;
  stroke-width: 2;
}

.slot-bay-bg {
  fill: rgba(249, 115, 22, 0.2);
}

.slot-bay-corners {
  stroke: #fb923c;
  stroke-width: 1.8;
  stroke-linecap: round;
}

.slot-badge {
  fill: #ea580c;
  stroke: #ffedd5;
  stroke-width: 1.3;
}

.slot-glyph {
  fill: #ffffff;
}

.slot-glyph-notch {
  fill: #ea580c;
}

.slot-tag-bg {
  fill: rgba(34, 17, 6, 0.92);
  stroke: #fb923c;
  stroke-width: 1.15;
}

.slot-chip-txt {
  font-size: 10px;
  font-weight: 800;
  text-anchor: middle;
  fill: #ffffff;
  font-family: sans-serif;
}

.slot-tag-txt {
  font-size: 11.5px;
  font-weight: 800;
  text-anchor: start;
  fill: #fff7ed;
  font-family: 'JetBrains Mono', Consolas, monospace;
}

.pt-node.slot.on .slot-tag-bg {
  fill: #f59e0b;
  stroke: #fef08a;
}

.pt-node.slot.on .slot-tag-txt {
  fill: #0f172a;
}

.charge-node {
  pointer-events: none;
}

.charge-halo {
  fill: rgba(16, 185, 129, 0.22);
  stroke: #10b981;
  stroke-width: 1.8;
  stroke-dasharray: 3 2;
}

.charge-dot {
  fill: #10b981;
  stroke: #dcfce7;
  stroke-width: 1.6;
}

.charge-bolt {
  fill: #ffffff;
}

.charge-tag-bg {
  fill: rgba(6, 78, 59, 0.92);
  stroke: #34d399;
  stroke-width: 1;
}

.charge-tag-txt {
  font-size: 11px;
  font-weight: 800;
  text-anchor: middle;
  fill: #ecfdf5;
  font-family: 'JetBrains Mono', Consolas, monospace;
}
</style>
