import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '../../..')
const threeRoot = path.join(root, 'node_modules/three')
const modelPath = path.join(root, 'apps/web/src/assets/vehicle/r15-forklift.glb')
const outDir = path.join(root, 'apps/web/src/assets/vehicle')

const pageSource = `<!doctype html>
<html><body style="margin:0;background:transparent;"><canvas id="c"></canvas>
<script type="importmap">
{ "imports": {
  "three": "/three/build/three.module.js",
  "three/addons/": "/three/examples/jsm/"
} }
</script>
<script type="module">
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'

const TAIL_LIMIT_Z = 1.686
const MARGIN = 0.05
const WIDTH = 820
const HEIGHT = 820

const loader = new GLTFLoader()
loader.setMeshoptDecoder(MeshoptDecoder)
const response = await fetch('/model.glb')
if (!response.ok) throw new Error('模型请求失败')
const bytes = await response.arrayBuffer()
const gltf = await new Promise((resolve, reject) => loader.parse(bytes, '', resolve, reject))
const model = gltf.scene

const cameras = []
model.traverse((child) => { if (child.isCamera) cameras.push(child) })
cameras.forEach((cam) => cam.removeFromParent())
model.updateWorldMatrix(true, true)

model.traverse((child) => {
  if (!child.isMesh) return
  const box = new THREE.Box3().setFromObject(child)
  const unnamed = !child.userData.name && /^mesh_\\d+(_instance_\\d+)?$/.test(child.name)
  if (unnamed && box.max.z > TAIL_LIMIT_Z + MARGIN) {
    child.visible = false
    return
  }
  child.castShadow = true
  child.receiveShadow = true
})

const bounds = new THREE.Box3()
model.traverse((child) => {
  if (!child.isMesh || !child.visible) return
  if (!child.geometry.boundingBox) child.geometry.computeBoundingBox()
  bounds.union(child.geometry.boundingBox.clone().applyMatrix4(child.matrixWorld))
})

const center = bounds.getCenter(new THREE.Vector3())
const size = bounds.getSize(new THREE.Vector3())
model.position.set(-center.x, -bounds.min.y, -center.z)
model.updateWorldMatrix(true, true)

const centeredBox = new THREE.Box3(
  new THREE.Vector3(-size.x / 2, 0, -size.z / 2),
  new THREE.Vector3(size.x / 2, size.y, size.z / 2)
)

const canvas = document.getElementById('c')
canvas.width = WIDTH
canvas.height = HEIGHT
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true })
renderer.setSize(WIDTH, HEIGHT, false)
renderer.setClearColor(0x000000, 0)
renderer.outputColorSpace = THREE.SRGBColorSpace
renderer.toneMapping = THREE.ACESFilmicToneMapping
renderer.shadowMap.enabled = true
renderer.shadowMap.type = THREE.PCFSoftShadowMap

const pmrem = new THREE.PMREMGenerator(renderer)
const envTex = pmrem.fromScene(new RoomEnvironment(), 0.04).texture

// Heroic front-3/4 telephoto camera: forks reach diagonally right, tall mast & chassis well proportioned
const camera = new THREE.PerspectiveCamera(27, WIDTH / HEIGHT, 0.05, 50)
const target = new THREE.Vector3(0, size.y * 0.45, 0.02)
const azim = THREE.MathUtils.degToRad(54)
const elev = THREE.MathUtils.degToRad(16)
const dir = new THREE.Vector3(
  Math.sin(azim) * Math.cos(elev),
  Math.sin(elev),
  -Math.cos(azim) * Math.cos(elev)
).normalize()

const corners = []
for (const x of [centeredBox.min.x, centeredBox.max.x]) {
  for (const y of [centeredBox.min.y, centeredBox.max.y]) {
    for (const z of [centeredBox.min.z, centeredBox.max.z]) {
      corners.push(new THREE.Vector3(x, y, z))
    }
  }
}

function fitCamera(padX = 0.88, padY = 0.86) {
  let lo = 1.5
  let hi = 18
  for (let i = 0; i < 28; i++) {
    const mid = (lo + hi) / 2
    camera.position.copy(target).addScaledVector(dir, mid)
    camera.lookAt(target)
    camera.updateMatrixWorld(true)
    let maxAbsX = 0
    let maxAbsY = 0
    for (const pt of corners) {
      const p = pt.clone().project(camera)
      maxAbsX = Math.max(maxAbsX, Math.abs(p.x))
      maxAbsY = Math.max(maxAbsY, Math.abs(p.y))
    }
    if (maxAbsX <= padX && maxAbsY <= padY) hi = mid
    else lo = mid
  }
  camera.position.copy(target).addScaledVector(dir, hi)
  camera.lookAt(target)
  camera.updateMatrixWorld(true)
}
fitCamera(0.88, 0.86)

function cropCanvas(source, pad = 18) {
  const ctx2d = document.createElement('canvas')
  ctx2d.width = source.width
  ctx2d.height = source.height
  const g = ctx2d.getContext('2d')
  g.drawImage(source, 0, 0)
  const data = g.getImageData(0, 0, source.width, source.height).data
  let minX = source.width
  let minY = source.height
  let maxX = 0
  let maxY = 0
  for (let y = 0; y < source.height; y++) {
    for (let x = 0; x < source.width; x++) {
      if (data[(y * source.width + x) * 4 + 3] > 6) {
        if (x < minX) minX = x
        if (y < minY) minY = y
        if (x > maxX) maxX = x
        if (y > maxY) maxY = y
      }
    }
  }
  const sx = Math.max(0, minX - pad)
  const sy = Math.max(0, minY - pad)
  const sw = Math.min(source.width - sx, maxX - minX + 1 + pad * 2)
  const sh = Math.min(source.height - sy, maxY - minY + 1 + pad * 2)
  const out = document.createElement('canvas')
  out.width = sw
  out.height = sh
  out.getContext('2d').drawImage(ctx2d, sx, sy, sw, sh, 0, 0, sw, sh)
  return { png: out.toDataURL('image/png'), width: sw, height: sh }
}

function renderVariant(mode) {
  const scene = new THREE.Scene()
  scene.environment = envTex
  scene.add(model)

  const shadowMat = new THREE.ShadowMaterial({ opacity: mode === 'dark' ? 0.56 : 0.28 })
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(14, 14), shadowMat)
  ground.rotation.x = -Math.PI / 2
  ground.position.y = -0.002
  ground.receiveShadow = true
  scene.add(ground)

  const key = new THREE.DirectionalLight(mode === 'dark' ? 0xf8fafc : 0xffffff, mode === 'dark' ? 2.4 : 2.6)
  key.position.set(2.8, 6.4, -2.2)
  key.castShadow = true
  key.shadow.mapSize.set(2048, 2048)
  key.shadow.camera.near = 0.5
  key.shadow.camera.far = 18
  key.shadow.camera.left = -2.4
  key.shadow.camera.right = 2.4
  key.shadow.camera.top = 2.4
  key.shadow.camera.bottom = -2.4
  key.shadow.bias = -0.0005
  key.shadow.radius = 5
  scene.add(key)

  if (mode === 'light') {
    renderer.toneMappingExposure = 1.08
    scene.environmentIntensity = 0.72
    scene.add(new THREE.HemisphereLight(0xf1f5f9, 0x64748b, 0.52))
    const fill = new THREE.DirectionalLight(0xe2e8f0, 0.85)
    fill.position.set(4.5, 1.8, -4.0)
    scene.add(fill)
    const rim = new THREE.DirectionalLight(0xbfdbfe, 1.8)
    rim.position.set(-4.2, 3.8, 3.4)
    scene.add(rim)
  } else {
    renderer.toneMappingExposure = 1.12
    scene.environmentIntensity = 0.68
    scene.add(new THREE.HemisphereLight(0x93c5fd, 0x0f172a, 0.45))
    const fill = new THREE.DirectionalLight(0x94a3b8, 0.75)
    fill.position.set(4.8, 1.8, -3.2)
    scene.add(fill)
    const rimTop = new THREE.DirectionalLight(0x60a5fa, 3.8)
    rimTop.position.set(-3.6, 4.4, 3.6)
    scene.add(rimTop)
    const rimEdge = new THREE.DirectionalLight(0x38bdf8, 2.4)
    rimEdge.position.set(-4.8, 1.4, -2.2)
    scene.add(rimEdge)
  }

  renderer.render(scene, camera)
  const cropped = cropCanvas(canvas, 18)
  scene.remove(model)
  ground.geometry.dispose()
  shadowMat.dispose()
  return cropped
}

window.__hero = {
  light: renderVariant('light'),
  dark: renderVariant('dark')
}
</script></body></html>`

const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader'] })
const page = await browser.newPage()
await page.route('**/*', async (route) => {
  const url = new URL(route.request().url())
  if (url.pathname === '/index.html') {
    await route.fulfill({ contentType: 'text/html', body: pageSource })
    return
  }
  if (url.pathname === '/model.glb') {
    await route.fulfill({ contentType: 'model/gltf-binary', body: fs.readFileSync(modelPath) })
    return
  }
  if (url.pathname.startsWith('/three/')) {
    const file = path.join(threeRoot, decodeURIComponent(url.pathname.slice('/three/'.length)))
    if (!file.startsWith(threeRoot) || !fs.existsSync(file)) {
      await route.fulfill({ status: 404, body: file })
      return
    }
    const type = file.endsWith('.js') ? 'text/javascript' : 'application/octet-stream'
    await route.fulfill({ contentType: type, body: fs.readFileSync(file) })
    return
  }
  await route.fulfill({ status: 404, body: url.pathname })
})
const messages = []
page.on('pageerror', (error) => messages.push(`pageerror ${error}`))
page.on('console', (msg) => messages.push(`${msg.type()} ${msg.text()}`))

await page.goto('http://vehicle.local/index.html', { waitUntil: 'networkidle', timeout: 25000 })
await page.waitForFunction(() => window.__hero, null, { timeout: 35000 })
const hero = await page.evaluate(() => window.__hero)
await browser.close()
if (messages.length) console.log(messages.join('\n'))

fs.mkdirSync(outDir, { recursive: true })
for (const key of ['light', 'dark']) {
  const item = hero[key]
  const buf = Buffer.from(item.png.replace(/^data:image\/png;base64,/, ''), 'base64')
  fs.writeFileSync(path.join(outDir, `hero-${key}.png`), buf)
  console.log(`wrote hero-${key}.png (${buf.length} bytes, ${item.width}x${item.height})`)
}
