<template>
  <div ref="host" class="cloud">
    <div v-if="!fallback" class="hud">
      <button type="button" :class="{ active: follow }" @click="toggleFollow">
        {{ follow ? '跟随车辆' : '自由视角' }}
      </button>
      <button type="button" @click="centerOnVehicle">居中</button>
    </div>
    <p v-if="fallback" class="fallback">当前环境没有 WebGL，点云计数仍会更新</p>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { disposeVehicle, loadVehicleModel, robotCenterZ, type VehicleModel } from '@/vehicle/model'
import { useRobotStore } from '@/stores/robot'

interface Pose3D {
  x: number
  y: number
  z?: number
  qx?: number
  qy?: number
  qz?: number
  qw?: number
  yaw?: number
  trackingState?: string
}

const props = defineProps<{
  points: Float32Array
  localPoints?: Float32Array
  registeredPoints?: Float32Array
  pose?: Pose3D | null
  trajectory?: number[][]
}>()

const Z_AXIS = new THREE.Vector3(0, 0, 1)
const host = ref<HTMLDivElement | null>(null)
const fallback = ref(false)
const follow = ref(true)

let renderer: THREE.WebGLRenderer | null = null
let scene: THREE.Scene | null = null
let camera: THREE.PerspectiveCamera | null = null
let cloud: THREE.Points | null = null
let localCloud: THREE.Points | null = null
let registeredCloud: THREE.Points | null = null
let trajectoryLine: THREE.Line | null = null
let vehicleGroup: THREE.Group | null = null
let controls: OrbitControls | null = null
let frame = 0
let fitted = false
let observer: ResizeObserver | null = null
let vehicle: VehicleModel | null = null
let closed = false
let hasLastPose = false
const lastPosePos = new THREE.Vector3()
const robot = useRobotStore()

function buildPointGeometry(source: Float32Array | undefined, heightColored: boolean): { geometry: THREE.BufferGeometry; count: number } {
  const count = source ? Math.floor(source.length / 4) : 0
  const geometry = new THREE.BufferGeometry()
  if (count <= 0 || !source) {
    return { geometry, count: 0 }
  }
  const positions = new Float32Array(count * 3)
  let minZ = Infinity
  let maxZ = -Infinity
  for (let index = 0; index < count; index += 1) {
    const z = source[index * 4 + 2]
    positions[index * 3] = source[index * 4]
    positions[index * 3 + 1] = source[index * 4 + 1]
    positions[index * 3 + 2] = z
    if (z < minZ) minZ = z
    if (z > maxZ) maxZ = z
  }
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
  if (heightColored) {
    const colors = new Float32Array(count * 3)
    const span = maxZ - minZ || 1
    for (let index = 0; index < count; index += 1) {
      const height = (positions[index * 3 + 2] - minZ) / span
      colors[index * 3] = 0.4 + height * 0.6
      colors[index * 3 + 1] = 0.85
      colors[index * 3 + 2] = 0.2
    }
    geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3))
  }
  return { geometry, count }
}

function fitOnce(geometry: THREE.BufferGeometry, count: number) {
  if (fitted || count <= 10 || !camera || !controls) return
  geometry.computeBoundingSphere()
  const sphere = geometry.boundingSphere
  if (!sphere) return
  const center = hasLastPose ? lastPosePos.clone() : sphere.center.clone()
  const radius = Math.min(Math.max(sphere.radius || 8, 6), 28)
  camera.position.copy(center).add(new THREE.Vector3(-radius * 0.7, -radius * 0.7, radius * 0.6))
  controls.target.copy(center)
  controls.update()
  fitted = true
}

function drawCloud() {
  if (!cloud) return
  const { geometry, count } = buildPointGeometry(props.points, true)
  cloud.geometry.dispose()
  cloud.geometry = geometry
  fitOnce(geometry, count)
}

function drawLocalCloud() {
  if (!localCloud) return
  const { geometry, count } = buildPointGeometry(props.localPoints, false)
  localCloud.geometry.dispose()
  localCloud.geometry = geometry
  fitOnce(geometry, count)
}

function drawRegisteredCloud() {
  if (!registeredCloud) return
  const { geometry, count } = buildPointGeometry(props.registeredPoints, false)
  registeredCloud.geometry.dispose()
  registeredCloud.geometry = geometry
  fitOnce(geometry, count)
}

function drawTrajectory() {
  if (!trajectoryLine) return
  const pts = props.trajectory || []
  const geometry = new THREE.BufferGeometry()
  if (pts.length > 1) {
    const positions = new Float32Array(pts.length * 3)
    for (let i = 0; i < pts.length; i += 1) {
      positions[i * 3] = Number(pts[i][0]) || 0
      positions[i * 3 + 1] = Number(pts[i][1]) || 0
      positions[i * 3 + 2] = Number(pts[i][2] ?? 0.05) || 0
    }
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
  }
  trajectoryLine.geometry.dispose()
  trajectoryLine.geometry = geometry
}

function applyPose() {
  const p = props.pose
  if (!p || !vehicleGroup) return
  const x = Number(p.x)
  const y = Number(p.y)
  const z = Number(p.z ?? 0)
  if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) return
  const nextPos = new THREE.Vector3(x, y, z)
  if (follow.value && hasLastPose && camera && controls) {
    const delta = nextPos.clone().sub(lastPosePos)
    camera.position.add(delta)
    controls.target.add(delta)
  }
  lastPosePos.copy(nextPos)
  hasLastPose = true
  vehicleGroup.position.copy(nextPos)
  const qx = Number(p.qx)
  const qy = Number(p.qy)
  const qz = Number(p.qz)
  const qw = Number(p.qw)
  if (Number.isFinite(qx) && Number.isFinite(qy) && Number.isFinite(qz) && Number.isFinite(qw)) {
    const len2 = qx * qx + qy * qy + qz * qz + qw * qw
    if (len2 > 1e-8) {
      vehicleGroup.quaternion.set(qx, qy, qz, qw).normalize()
      return
    }
  }
  if (Number.isFinite(Number(p.yaw))) {
    vehicleGroup.quaternion.setFromAxisAngle(Z_AXIS, Number(p.yaw))
  }
}

function centerOnVehicle() {
  if (!camera || !controls || !vehicleGroup) return
  const target = vehicleGroup.position.clone()
  const offset = camera.position.clone().sub(controls.target)
  if (offset.lengthSq() < 1) offset.set(-8, -8, 6)
  controls.target.copy(target)
  camera.position.copy(target).add(offset)
  controls.update()
}

function toggleFollow() {
  follow.value = !follow.value
  if (follow.value) centerOnVehicle()
}

function resize() {
  const el = host.value
  if (!el || !renderer || !camera) return
  const width = el.clientWidth || 640
  const height = el.clientHeight || 360
  camera.aspect = width / Math.max(height, 1)
  camera.updateProjectionMatrix()
  renderer.setSize(width, height)
}

onMounted(() => {
  const el = host.value!
  scene = new THREE.Scene()
  camera = new THREE.PerspectiveCamera(50, 1, 0.05, 500)
  camera.up.set(0, 0, 1)
  camera.position.set(-8, -8, 6)
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true })
  } catch {
    fallback.value = true
    return
  }
  renderer.setPixelRatio(window.devicePixelRatio || 1)
  el.appendChild(renderer.domElement)
  controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping = true

  cloud = new THREE.Points(
    new THREE.BufferGeometry(),
    new THREE.PointsMaterial({ size: 0.06, vertexColors: true })
  )
  scene.add(cloud)

  localCloud = new THREE.Points(
    new THREE.BufferGeometry(),
    new THREE.PointsMaterial({ size: 0.06, color: 0x21b6d7, transparent: true, opacity: 0.85 })
  )
  scene.add(localCloud)

  registeredCloud = new THREE.Points(
    new THREE.BufferGeometry(),
    new THREE.PointsMaterial({ size: 0.08, color: 0x39ff14, transparent: true, opacity: 0.75 })
  )
  scene.add(registeredCloud)

  trajectoryLine = new THREE.Line(
    new THREE.BufferGeometry(),
    new THREE.LineBasicMaterial({ color: 0x38bdf8 })
  )
  scene.add(trajectoryLine)

  vehicleGroup = new THREE.Group()
  scene.add(vehicleGroup)

  scene.add(new THREE.AmbientLight(0xffffff, 0.65))
  const sun = new THREE.DirectionalLight(0xffffff, 1.1)
  sun.position.set(6, -4, 10)
  scene.add(sun)

  void loadVehicleModel().then((model) => {
    if (closed || !scene || !vehicleGroup) {
      disposeVehicle(model.root)
      return
    }
    vehicle = model
    const front = Number(robot.paramsInfo.robot?.size_length_front?.default)
    const centerZ = robotCenterZ(model, Number.isFinite(front) ? front : 0)
    model.root.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(
      new THREE.Vector3(0, 1, 0),
      new THREE.Vector3(0, 0, 1),
      new THREE.Vector3(1, 0, 0)
    ))
    model.root.position.set(-centerZ, 0, -model.bounds.min.y)
    vehicleGroup.add(model.root)
    applyPose()
    if (!fitted) {
      const box = new THREE.Box3().setFromObject(vehicleGroup)
      const sphere = box.getBoundingSphere(new THREE.Sphere())
      const radius = Math.max(sphere.radius || 3, 4)
      camera?.position.copy(sphere.center).add(new THREE.Vector3(-radius, -radius, radius * 0.7))
      controls?.target.copy(sphere.center)
      controls?.update()
    }
  }).catch(() => {})

  resize()
  observer = new ResizeObserver(resize)
  observer.observe(el)
  const loop = () => {
    frame = requestAnimationFrame(loop)
    controls?.update()
    if (renderer && scene && camera) renderer.render(scene, camera)
  }
  loop()
  drawCloud()
  drawLocalCloud()
  drawRegisteredCloud()
  drawTrajectory()
  applyPose()
})

watch(() => props.points, drawCloud)
watch(() => props.localPoints, drawLocalCloud)
watch(() => props.registeredPoints, drawRegisteredCloud)
watch(() => props.trajectory, drawTrajectory)
watch(() => props.pose, applyPose)

onBeforeUnmount(() => {
  closed = true
  cancelAnimationFrame(frame)
  observer?.disconnect()
  controls?.dispose()
  cloud?.geometry.dispose()
  ;(cloud?.material as THREE.Material | undefined)?.dispose()
  localCloud?.geometry.dispose()
  ;(localCloud?.material as THREE.Material | undefined)?.dispose()
  registeredCloud?.geometry.dispose()
  ;(registeredCloud?.material as THREE.Material | undefined)?.dispose()
  trajectoryLine?.geometry.dispose()
  ;(trajectoryLine?.material as THREE.Material | undefined)?.dispose()
  if (vehicle) disposeVehicle(vehicle.root)
  renderer?.dispose()
})
</script>

<style scoped>
.cloud { width: 100%; height: 100%; min-height: 240px; position: relative; background: #0c120e; }
.hud { position: absolute; left: 12px; top: 12px; z-index: 2; display: flex; gap: 8px; }
.hud button {
  background: rgba(16, 23, 18, 0.85);
  color: var(--hud-text, #e8f5e1);
  border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.28));
  padding: 6px 12px;
  min-height: 36px;
  font-size: 13px;
  cursor: pointer;
}
.hud button.active {
  border-color: #b6ff3b;
  color: #b6ff3b;
}
.fallback { margin: 16px; color: var(--hud-muted, #7f8f84); }
</style>
