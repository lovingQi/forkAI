<template>
  <div ref="hostEl" class="vehicle-view" data-testid="vehicle-param-view" :data-draft="drafting ? '1' : '0'">
    <div class="hud-top">
      <div class="hud-row">
        <div class="legend">
          <span class="chip outer">
            <i class="dot" />
            外圈 &gt; {{ avoidSpeedText.fast }} mm/s
          </span>
          <span class="chip inner">
            <i class="dot" />
            内圈 &lt; {{ avoidSpeedText.slow }} mm/s
          </span>
          <span class="chip body">
            <i class="dot" />
            车体包络
          </span>
          <span v-if="drafting" class="chip draft">虚线：待保存草稿</span>
        </div>
        <div class="tools">
          <el-button size="small" :type="showLasers ? 'primary' : 'default'" plain @click="toggleLasers">
            {{ showLasers ? '激光:开' : '激光:关' }}
          </el-button>
          <el-button size="small" @click="showTop()">俯视</el-button>
          <el-button size="small" @click="showPerspective()">三维</el-button>
        </div>
      </div>

      <div v-if="showLasers && activeLaserBadges.length" class="laser-bar">
        <span
          v-for="item in activeLaserBadges"
          :key="item.name"
          class="laser-chip"
          :style="{ borderColor: item.hex, color: item.hex }"
        >
          <i class="dot" :style="{ background: item.hex }" />
          {{ item.label }}
        </span>
      </div>

      <p v-if="note" class="note">{{ note }}</p>
    </div>

    <div class="hints">
      <p>按已保存参数示意（虚线为未保存草稿），实际保护范围以车端为准</p>
      <p v-if="mismatch">参数车体 {{ mismatch.param }} mm，模型 {{ mismatch.model }} mm，避障框按参数绘制</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import type { ParamSection, RosLaserPreview } from '@/api/console'
import { disposeVehicle, loadVehicleModel, robotCenterZ, type VehicleModel } from '@/vehicle/model'
import {
  buildAvoidBoxes,
  buildLaserFan,
  laserScale,
  type AvoidInput,
  type LaserInput
} from '@/vehicle/overlays'

const LASERS = [
  'laser',
  'laser_back',
  'laser1',
  'laser2',
  'midback_left',
  'midback_right',
  'laser_left',
  'laser_right',
  'laser_top'
] as const

const LASER_META: Record<string, { color: number; hex: string; label: string }> = {
  laser: { color: 0x38bdf8, hex: '#38bdf8', label: '主激光' },
  laser_back: { color: 0xf472b6, hex: '#f472b6', label: '后激光' },
  laser1: { color: 0xc084fc, hex: '#c084fc', label: '左激光' },
  laser2: { color: 0xa3e635, hex: '#a3e635', label: '右激光' },
  midback_left: { color: 0x2dd4bf, hex: '#2dd4bf', label: '后左激光' },
  midback_right: { color: 0xfb923c, hex: '#fb923c', label: '后右激光' },
  laser_left: { color: 0xc084fc, hex: '#c084fc', label: '左激光' },
  laser_right: { color: 0xa3e635, hex: '#a3e635', label: '右激光' },
  laser_top: { color: 0xfbbf24, hex: '#fbbf24', label: '顶激光' },
  'ros:front': { color: 0x38bdf8, hex: '#38bdf8', label: 'ROS前激光' },
  'ros:back': { color: 0xf472b6, hex: '#f472b6', label: 'ROS后激光' },
  'ros:left': { color: 0xc084fc, hex: '#c084fc', label: 'ROS左激光' },
  'ros:right': { color: 0xa3e635, hex: '#a3e635', label: 'ROS右激光' },
  'ros:back_left': { color: 0x2dd4bf, hex: '#2dd4bf', label: 'ROS后左' },
  'ros:back_right': { color: 0xfb923c, hex: '#fb923c', label: 'ROS后右' }
}

const props = defineProps<{
  sections: Record<string, ParamSection>
  drafts?: Record<string, Record<string, unknown>>
  fileDrafts?: Record<string, Record<string, unknown>>
  rosLasers?: Record<string, RosLaserPreview>
  focus?: { section: string; key: string } | null
}>()

const hostEl = ref<HTMLElement | null>(null)
const note = ref('')
const mismatch = ref<{ param: string; model: string } | null>(null)
const showLasers = ref(true)

const drafting = computed(() => {
  const rt = Object.values(props.drafts || {}).some((section) => Object.keys(section).length > 0)
  const ft = Object.values(props.fileDrafts || {}).some((file) => Object.keys(file).length > 0)
  return rt || ft
})

const avoidSpeedText = computed(() => {
  const src = sectionDirty('avoid') ? 'draft' : 'saved'
  const slow = read('avoid', 'clearance_slow_vel', src)
  const fast = read('avoid', 'clearance_fast_vel', src)
  return {
    slow: Number.isFinite(slow) ? String(slow) : '-',
    fast: Number.isFinite(fast) ? String(fast) : '-'
  }
})

let renderer: THREE.WebGLRenderer | null = null
let scene: THREE.Scene | null = null
let camera: THREE.PerspectiveCamera | null = null
let controls: OrbitControls | null = null
let observer: ResizeObserver | null = null
let vehicle: VehicleModel | null = null
let content: THREE.Group | null = null
let stopped = false
let frame = 0
let viewMode: 'top' | 'perspective' = 'top'
let userMovedCamera = false
let framedWithData = false
let lastLaserFocus = false

function read(section: string, key: string, source: 'saved' | 'draft'): number {
  const saved = Number(props.sections[section]?.items[key]?.default)
  if (source === 'saved') return saved
  const draft = props.drafts?.[section]
  if (draft && draft[key] !== undefined && draft[key] !== '') return Number(draft[key])
  return saved
}

function flag(section: string, key: string, source: 'saved' | 'draft'): boolean {
  const saved = !!props.sections[section]?.items[key]?.default
  if (source === 'saved') return saved
  const draft = props.drafts?.[section]
  if (draft && draft[key] !== undefined) return !!draft[key]
  return saved
}

function avoidInput(source: 'saved' | 'draft'): AvoidInput {
  return {
    widthMm: read('robot', 'size_width', source),
    lengthFrontMm: read('robot', 'size_length_front', source),
    lengthRearMm: read('robot', 'size_length_rear', source),
    frontMin: read('avoid', 'clearance_front_min', source),
    frontMax: read('avoid', 'clearance_front_max', source),
    backMin: read('avoid', 'clearance_back_min', source),
    backMax: read('avoid', 'clearance_back_max', source),
    sideMin: read('avoid', 'clearance_side_min', source),
    sideMax: read('avoid', 'clearance_side_max', source),
    slow: read('avoid', 'clearance_slow_vel', source),
    fast: read('avoid', 'clearance_fast_vel', source)
  }
}

function hasRosLaserPreview(): boolean {
  return Object.values(props.rosLasers || {}).some((item) => item && item.enable)
}

function laserEnabled(name: string, source: 'saved' | 'draft'): boolean {
  if (!props.sections[name]) return false
  if (!props.sections.robot) return true
  if (name === 'laser') return true
  if (name === 'laser_back') return flag('robot', 'has_backLaser', source) || !!props.sections.laser_back
  if (name === 'laser1' || name === 'laser2' || name === 'midback_left' || name === 'midback_right') return true
  if (name === 'laser_left' || name === 'laser_right') return flag('robot', 'has_sideLaser', source)
  if (name === 'laser_top') return flag('robot', 'has_topLaser', source)
  return false
}

function laserInput(name: string, source: 'saved' | 'draft'): LaserInput {
  return {
    posX: read(name, 'pos_x', source),
    posY: read(name, 'pos_y', source),
    posTh: read(name, 'pos_th', source),
    angleMin: read(name, 'angle_min', source),
    angleMax: read(name, 'angle_max', source),
    ignore: String(
      source === 'draft' && props.drafts?.[name]?.angle_ignore !== undefined
        ? props.drafts[name].angle_ignore
        : props.sections[name]?.items.angle_ignore?.default || ''
    ),
    rangeMin: read(name, 'range_min', source),
    rangeMax: read(name, 'range_max', source),
    flipped: flag(name, 'flipped', source)
  }
}

function rosLaserInput(name: string, item: RosLaserPreview): LaserInput {
  const fDraft = props.fileDrafts?.['jarvis/sensors/lasers.json'] || {}
  const angleMin = fDraft[`${name}.scan_start_angle`] !== undefined ? Number(fDraft[`${name}.scan_start_angle`]) : item.angle_min
  const angleMax = fDraft[`${name}.scan_end_angle`] !== undefined ? Number(fDraft[`${name}.scan_end_angle`]) : item.angle_max
  const deltaYaw = fDraft[`${name}.delta_yaw_deg`] !== undefined ? Number(fDraft[`${name}.delta_yaw_deg`]) : 0
  return {
    posX: item.x_m * 1000,
    posY: item.y_m * 1000,
    posTh: item.yaw_deg + (Number.isFinite(deltaYaw) ? deltaYaw : 0),
    angleMin,
    angleMax,
    ignore: '',
    rangeMin: item.range_min,
    rangeMax: item.range_max,
    flipped: item.flipped
  }
}

const activeLaserBadges = computed(() => {
  const list: { name: string; label: string; hex: string }[] = []
  if (hasRosLaserPreview()) {
    for (const [k, v] of Object.entries(props.rosLasers || {})) {
      if (!v?.enable) continue
      const meta = LASER_META[`ros:${k}`] || { label: k, hex: '#38bdf8' }
      list.push({ name: `ros:${k}`, label: meta.label, hex: meta.hex })
    }
    return list
  }
  for (const name of LASERS) {
    if (!laserEnabled(name, 'saved')) continue
    const meta = LASER_META[name] || { label: name, hex: '#38bdf8' }
    list.push({ name, label: meta.label, hex: meta.hex })
  }
  return list
})

function sectionDirty(name: string): boolean {
  return Object.keys(props.drafts?.[name] || {}).length > 0
}

function toggleLasers() {
  showLasers.value = !showLasers.value
  drawOverlays()
  if (!userMovedCamera && isLaserFocus()) {
    frameView(false)
  } else {
    render()
  }
}

function disposeObject(object: THREE.Object3D) {
  object.traverse((child) => {
    const mesh = child as THREE.Mesh
    const texture = child.userData.labelTexture as THREE.Texture | undefined
    texture?.dispose()
    if (!mesh.geometry && !(child as THREE.Sprite).material) return
    mesh.geometry?.dispose()
    const material = (child as THREE.Mesh | THREE.Sprite | THREE.Line).material
    const materials = Array.isArray(material) ? material : material ? [material] : []
    materials.forEach((item) => item.dispose())
  })
}

function dimFor(section: string, role: string): number {
  const focus = props.focus
  if (!focus || !focus.section) return 1
  if (focus.section === 'laser' && (section.startsWith('laser') || section.startsWith('midback_') || section.startsWith('ros:'))) {
    return 1
  }
  if (focus.section !== section) return 0.25
  if (!focus.key) return 1
  if (section === 'avoid') {
    if (focus.key.endsWith('_min')) return role === 'inner' ? 1 : 0.25
    if (focus.key.endsWith('_max')) return role === 'outer' ? 1 : 0.25
    if (focus.key === 'clearance_fast_vel' || focus.key === 'clearance_slow_vel') return role === 'inner' || role === 'outer' ? 1 : 0.25
    return 1
  }
  if (section === 'robot') return focus.key.startsWith('size_') ? (role === 'body' ? 1 : 0.25) : 1
  return 1
}

function applyFocus(root: THREE.Object3D) {
  root.traverse((child) => {
    let section = ''
    let role = ''
    let cursor: THREE.Object3D | null = child
    while (cursor) {
      if (!section && cursor.userData.section) section = String(cursor.userData.section)
      if (!role && cursor.userData.role) role = String(cursor.userData.role)
      cursor = cursor.parent
    }
    if (!section) return
    const opacity = dimFor(section, role || 'all')
    const material = (child as THREE.Mesh).material
    const materials = Array.isArray(material) ? material : material ? [material] : []
    materials.forEach((item) => {
      item.transparent = true
      item.opacity = opacity * (item.userData.baseOpacity ?? (item.opacity || 1))
    })
  })
}

function rememberOpacity(root: THREE.Object3D) {
  root.traverse((child) => {
    const material = (child as THREE.Mesh).material
    const materials = Array.isArray(material) ? material : material ? [material] : []
    materials.forEach((item) => {
      if (item.userData.baseOpacity === undefined) item.userData.baseOpacity = item.opacity
    })
  })
}

function lengthFrontMm(): number {
  const draft = sectionDirty('robot') ? read('robot', 'size_length_front', 'draft') : NaN
  if (Number.isFinite(draft) && draft > 0) return draft
  const saved = read('robot', 'size_length_front', 'saved')
  return Number.isFinite(saved) && saved > 0 ? saved : NaN
}

function placeVehicle() {
  if (!vehicle) return false
  const front = lengthFrontMm()
  if (!Number.isFinite(front)) return false
  vehicle.root.position.set(0, -vehicle.bounds.min.y, -robotCenterZ(vehicle, front))
  updateMismatch()
  return true
}

function drawOverlays() {
  if (!content) return
  const previous = content.getObjectByName('overlays')
  if (previous) {
    content.remove(previous)
    disposeObject(previous)
  }
  const overlays = new THREE.Group()
  overlays.name = 'overlays'

  overlays.add(buildAvoidBoxes(avoidInput('saved'), false, false))
  if (sectionDirty('avoid') || sectionDirty('robot')) {
    overlays.add(buildAvoidBoxes(avoidInput('draft'), true, false))
  }

  if (showLasers.value) {
    const useRos = hasRosLaserPreview()
    const ranges: number[] = []
    if (useRos) {
      for (const item of Object.values(props.rosLasers || {})) {
        if (item?.enable) ranges.push(item.range_max)
      }
      const scale = laserScale(ranges)
      for (const [k, item] of Object.entries(props.rosLasers || {})) {
        if (!item?.enable) continue
        const color = LASER_META[`ros:${k}`]?.color ?? 0x38bdf8
        const fan = buildLaserFan(rosLaserInput(k, item), scale, false, color, false)
        fan.userData.section = `ros:${k}`
        fan.userData.role = 'laser'
        overlays.add(fan)
      }
    } else {
      for (const name of LASERS) {
        for (const source of ['saved', 'draft'] as const) {
          if (!laserEnabled(name, source)) continue
          ranges.push(laserInput(name, source).rangeMax)
        }
      }
      const scale = laserScale(ranges)
      for (const name of LASERS) {
        const color = LASER_META[name]?.color ?? 0x38bdf8
        if (laserEnabled(name, 'saved')) {
          const fan = buildLaserFan(laserInput(name, 'saved'), scale, false, color, false)
          fan.userData.section = name
          fan.userData.role = 'laser'
          overlays.add(fan)
        }
        if (sectionDirty(name) && laserEnabled(name, 'draft')) {
          const fan = buildLaserFan(laserInput(name, 'draft'), scale, true, color, false)
          fan.userData.section = name
          fan.userData.role = 'laser'
          overlays.add(fan)
        }
      }
    }
  }

  rememberOpacity(overlays)
  applyFocus(overlays)
  content.add(overlays)
  updateMismatch()
}

function updateMismatch() {
  if (!vehicle) {
    mismatch.value = null
    return
  }
  const width = read('robot', 'size_width', 'saved')
  const front = read('robot', 'size_length_front', 'saved')
  const rear = read('robot', 'size_length_rear', 'saved')
  const modelW = Math.round((vehicle.bounds.max.x - vehicle.bounds.min.x) * 1000)
  const modelL = Math.round((vehicle.bounds.max.z - vehicle.bounds.min.z) * 1000)
  if (![width, front, rear].every(Number.isFinite) || (Math.abs(modelW - width) <= 100 && Math.abs(modelL - (front + rear)) <= 100)) {
    mismatch.value = null
    return
  }
  mismatch.value = { param: `${Math.round(width)}×${Math.round(front + rear)}`, model: `${modelW}×${modelL}` }
}

function isLaserFocus(): boolean {
  const sec = props.focus?.section || ''
  return sec === 'laser' || sec.startsWith('laser') || sec.startsWith('midback_') || sec.startsWith('ros:')
}

function visibleBox(object: THREE.Object3D, includeLasers: boolean): THREE.Box3 {
  const box = new THREE.Box3()
  object.updateWorldMatrix(true, true)
  const visit = (node: THREE.Object3D) => {
    if (!node.visible) return
    if (!includeLasers && node.userData.role === 'laser') return
    const meshOrLine = node as THREE.Mesh | THREE.Line
    if ((meshOrLine as THREE.Mesh).isMesh || (meshOrLine as THREE.Line).isLine) {
      const geom = meshOrLine.geometry
      if (geom) {
        if (!geom.boundingBox) geom.computeBoundingBox()
        if (geom.boundingBox && !geom.boundingBox.isEmpty()) {
          box.union(geom.boundingBox.clone().applyMatrix4(node.matrixWorld))
        }
      }
    }
    for (const child of node.children) visit(child)
  }
  visit(object)
  return box
}

function frameOf(object: THREE.Object3D) {
  const includeLasers = showLasers.value && isLaserFocus()
  let box = visibleBox(object, includeLasers)
  if (box.isEmpty()) box = visibleBox(object, true)
  if (box.isEmpty()) box.set(new THREE.Vector3(-1, 0, -1), new THREE.Vector3(1, 1, 1))
  return { box, center: box.getCenter(new THREE.Vector3()), size: box.getSize(new THREE.Vector3()) }
}

function showTop(resetUser = true) {
  if (!camera || !controls || !content) return
  viewMode = 'top'
  if (resetUser) userMovedCamera = false
  const { center, size } = frameOf(content)
  const vHalf = Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2)
  const hHalf = vHalf * Math.max(camera.aspect, 0.25)
  const distZ = (Math.max(size.z, 1) / 2 / vHalf) * 1.48
  const distX = (Math.max(size.x, 1) / 2 / hHalf) * 1.24
  const groundDist = Math.max(distZ, distX)
  const dist = groundDist + size.y * 0.5
  const visibleZ = 2 * groundDist * vHalf
  const targetZ = center.z + visibleZ * 0.055
  camera.up.set(0, 0, 1)
  camera.position.set(center.x, center.y + dist, targetZ)
  controls.target.set(center.x, center.y, targetZ)
  controls.update()
  render()
}

function showPerspective(resetUser = true) {
  if (!camera || !controls || !content) return
  viewMode = 'perspective'
  if (resetUser) userMovedCamera = false
  const { center, size } = frameOf(content)
  const radius = 0.5 * Math.hypot(Math.max(size.x, 1), Math.max(size.y, 1), Math.max(size.z, 1))
  const vHalf = THREE.MathUtils.degToRad(camera.fov) / 2
  const hHalf = Math.atan(Math.tan(vHalf) * Math.max(camera.aspect, 0.25))
  const dist = (radius / Math.sin(Math.min(vHalf, hHalf))) * 1.22
  camera.up.set(0, 1, 0)
  camera.position.set(center.x + dist * 0.52, center.y + dist * 0.54, center.z + dist * 0.66)
  controls.target.copy(center)
  controls.update()
  render()
}

function frameView(resetUser = false) {
  if (viewMode === 'top') showTop(resetUser)
  else showPerspective(resetUser)
}

function render() {
  if (renderer && scene && camera) renderer.render(scene, camera)
}

function resize() {
  const host = hostEl.value
  if (!host || !renderer || !camera) return
  const width = host.clientWidth || 640
  const height = host.clientHeight || 360
  camera.aspect = width / Math.max(height, 1)
  camera.updateProjectionMatrix()
  renderer.setSize(width, height, false)
  if (!userMovedCamera) frameView(false)
  else render()
}

async function boot() {
  const host = hostEl.value
  if (!host) return
  scene = new THREE.Scene()
  scene.background = new THREE.Color(0x0c120e)
  camera = new THREE.PerspectiveCamera(40, 1, 0.05, 200)
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true })
  } catch {
    note.value = '当前环境没有 WebGL'
    return
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  renderer.outputColorSpace = THREE.SRGBColorSpace
  host.appendChild(renderer.domElement)
  controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping = false
  controls.addEventListener('start', () => {
    userMovedCamera = true
  })
  controls.addEventListener('change', render)
  scene.add(new THREE.AmbientLight(0xffffff, 0.7))
  const sun = new THREE.DirectionalLight(0xffffff, 1.3)
  sun.position.set(4, 8, 6)
  scene.add(sun)
  content = new THREE.Group()
  scene.add(content)
  lastLaserFocus = isLaserFocus()
  drawOverlays()
  resize()
  observer = new ResizeObserver(resize)
  observer.observe(host)
  frameView(true)
  try {
    const model = await loadVehicleModel()
    if (stopped) {
      disposeVehicle(model.root)
      return
    }
    vehicle = model
    model.root.traverse((child) => {
      const mesh = child as THREE.Mesh
      if (mesh.isMesh) mesh.castShadow = false
    })
    content.add(model.root)
    if (placeVehicle()) {
      note.value = ''
      framedWithData = true
      drawOverlays()
      frameView(true)
    } else {
      note.value = '等待车体尺寸参数…'
      frameView(true)
    }
  } catch {
    if (!stopped) note.value = '车辆模型加载失败'
  }
}

watch(
  () => [props.sections, props.drafts, props.fileDrafts, props.rosLasers, props.focus],
  () => {
    const waiting = note.value === '等待车体尺寸参数…'
    const placed = placeVehicle()
    if (placed && waiting) note.value = ''
    drawOverlays()
    const laserFocus = isLaserFocus()
    const focusChanged = laserFocus !== lastLaserFocus
    lastLaserFocus = laserFocus
    const hasData = placed || Object.keys(props.sections || {}).length > 0
    if ((placed && waiting) || (!framedWithData && hasData)) {
      framedWithData = true
      frameView(false)
    } else if (focusChanged && !userMovedCamera) {
      frameView(false)
    } else {
      render()
    }
  },
  { deep: true }
)

onMounted(() => {
  frame = requestAnimationFrame(() => {
    void boot()
  })
})
onBeforeUnmount(() => {
  stopped = true
  cancelAnimationFrame(frame)
  observer?.disconnect()
  controls?.dispose()
  if (content) disposeObject(content)
  vehicle = null
  renderer?.dispose()
})
</script>

<style scoped>
.vehicle-view {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 280px;
  box-sizing: border-box;
  background: #0c120e;
  border: 1px solid rgba(182, 255, 59, 0.16);
  border-radius: 8px;
  overflow: hidden;
}
.vehicle-view :deep(canvas) {
  display: block;
  width: 100%;
  height: 100%;
}
.hud-top {
  position: absolute;
  top: 8px;
  left: 8px;
  right: 8px;
  z-index: 3;
  display: flex;
  flex-direction: column;
  gap: 6px;
  pointer-events: none;
}
.hud-row {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  flex-wrap: wrap;
}
.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  flex: 1 1 200px;
  min-width: 0;
  pointer-events: auto;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  border-radius: 4px;
  font-size: 11px;
  background: rgba(12, 18, 14, 0.82);
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #e2e8f0;
  backdrop-filter: blur(4px);
}
.chip .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}
.chip.outer .dot {
  background: #facc15;
}
.chip.inner .dot {
  background: #f87171;
}
.chip.body .dot {
  background: #94a3b8;
}
.chip.draft {
  border-color: rgba(182, 255, 59, 0.55);
  color: #b6ff3b;
}
.tools {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
  margin-left: auto;
  pointer-events: auto;
}
.laser-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  pointer-events: none;
}
.laser-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 11px;
  background: rgba(12, 18, 14, 0.78);
  border: 1px solid;
}
.laser-chip .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}
.note {
  margin: 0;
  color: #fbbf24;
  font-size: 12px;
}
.hints {
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 8px;
  z-index: 2;
  margin: 0;
  color: var(--hud-muted, #94a3b8);
  font-size: 11px;
  background: rgba(12, 18, 14, 0.65);
  padding: 4px 8px;
  border-radius: 4px;
}
.hints p {
  margin: 0;
  line-height: 1.45;
}
</style>
