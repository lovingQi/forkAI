#!/usr/bin/env node
/**
 * 地图编辑器核心逻辑单元测试（E1）：
 * 验证 UMCL-v3 无损回写（umcl-map3.json 实图）、大笔刷不爆栈、刚体变换同步贝塞尔与多边形安全区、
 * 车位打点不网格吸附、重名拦截、撤销栈上限。
 *
 * 用法（仓库根目录）：
 *   node apps/web/scripts/editor_unit_test.mjs
 */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { createRequire } from 'node:module'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const WEB_DIR = path.resolve(__dirname, '..')
const REPO_ROOT = path.resolve(WEB_DIR, '../..')

// 复用 vite 自带的 esbuild 打包内存/临时测试模块（零新增依赖）
const require = createRequire(path.join(WEB_DIR, 'package.json'))
const esbuild = require('esbuild')

const tmpOut = path.join(os.tmpdir(), `forkai-editor-unit-${process.pid}.mjs`)
await esbuild.build({
  entryPoints: [path.join(WEB_DIR, 'src/editor/mapEditorSession.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  outfile: tmpOut
})

const {
  MapEditorSession,
  applyRigidPoint,
  computeHullBounds,
  computeLineStraightenDeltaDeg,
  isQuarterAngleDeg,
  normalizeAngleDeg,
  originRigidToPivotTransform,
  pivotTransformToOriginRigid
} = await import(pathToFileURL(tmpOut).href)
fs.rmSync(tmpOut, { force: true })

let passed = 0
function test(name, fn) {
  try {
    fn()
    passed += 1
    console.log(`[EDITOR-UNIT] PASS  ${name}`)
  } catch (err) {
    console.error(`[EDITOR-UNIT] FAIL  ${name}`)
    console.error(err)
    process.exitCode = 1
  }
}

const umcl3Path = path.join(REPO_ROOT, 'services/mock-jarvis/maps/umcl-map3.json')
const umcl3Raw = JSON.parse(fs.readFileSync(umcl3Path, 'utf8'))

test('1. umcl-map3.json 无损回写：costs数组 / bezier四元组 / ext字段 / 安全区原样保留', () => {
  const session = new MapEditorSession(umcl3Raw, { txMm: 0, tyMm: 0, yawRad: 0 })
  const out = session.toMap().map

  // 障碍点零丢失
  assert.equal(out.NumPoints, umcl3Raw.NumPoints, 'NumPoints must stay identical')

  // 安全区字节级一致
  for (const grp of ['IOSheildArea', 'LaserShrinkArea', 'OutPalletArea']) {
    assert.deepEqual(out.Objs[grp], umcl3Raw.Objs[grp], `${grp} must round-trip verbatim`)
  }

  // PathPoint p1/p2/p3 路网 schema 一致
  const byName = Object.fromEntries(out.Objs.PathPoint.map((p) => [p.name, p]))
  const origByName = Object.fromEntries(umcl3Raw.Objs.PathPoint.map((p) => [p.name, p]))

  assert.deepEqual(byName.p1.costs, origByName.p1.costs, 'p1.costs must stay numeric array')
  assert.equal(byName.p1.bezier, '', 'p1.bezier must stay empty string')
  assert.deepEqual(byName.p1.connections[0].ext, {}, 'p1 connection ext must be preserved')
  assert.equal(byName.p1.connections[0].posture, '::B')
  assert.equal('x1' in byName.p1.connections[0], false, 'straight conn should not gain extra x1')

  assert.deepEqual(byName.p2.costs, origByName.p2.costs, 'p2.costs must stay numeric array [1,1]')
  assert.equal(byName.p2.bezier, origByName.p2.bezier, 'p2.bezier must stay native 4-tuple string')
  assert.equal(byName.p2.postures, origByName.p2.postures)
  assert.equal(byName.p2.vertex, origByName.p2.vertex)
  assert.deepEqual(byName.p2.connections[0].ext, {}, 'p2 bezier conn ext must be preserved')

  assert.equal(byName.p3.bezier, origByName.p3.bezier, 'p3.bezier must stay native 4-tuple string')
})

test('2. 大笔刷（直径 2000mm，拖 3 米）栅格化不爆栈', () => {
  const mini = { Header: 'umcl-map3', MapRes: 20, ObsPoints: [[0, 0]], Objs: {} }
  const session = new MapEditorSession(mini, { txMm: 0, tyMm: 0, yawRad: 0 })
  const pathPts = [
    { x: 0, y: 0 },
    { x: 1000, y: 0 },
    { x: 2000, y: 0 },
    { x: 3000, y: 0 }
  ]
  const res = session.paint(pathPts, 1000, 'paint')
  assert.equal(res.ok, true, `expected ok, got: ${JSON.stringify(res)}`)
  assert.ok(session.points.length > 1000, 'painted points should be added')
})

test('3. 整图 90° 刚体变换同步旋转贝塞尔控制点与多边形安全区顶点', () => {
  const mapWithPoly = {
    Header: 'umcl-map3',
    MapRes: 20,
    ObsPoints: [[0, 0]],
    Objs: {
      AvoidArea: [
        {
          name: 'poly1',
          points: '100 0 200 0 200 300',
          pose: '150 100 0'
        }
      ],
      PathPoint: [
        {
          name: 'p1',
          pose: '100 0 0',
          connections: [{ name: 'p2', cost: 1, posture: '::F', type: 1, x1: 100, y1: 0, x2: 200, y2: 50, ext: { k: 1 } }],
          costs: [1],
          vertex: 'p2',
          postures: '::F',
          bezier: '100 0 200 50'
        },
        { name: 'p2', pose: '400 0 0', connections: [], costs: [], vertex: '', postures: '', bezier: '' }
      ]
    }
  }
  const session = new MapEditorSession(mapWithPoly, { txMm: 0, tyMm: 0, yawRad: 0 })
  // 非 90° 旋转必须被拦截
  const badRot = session.transformBy(0, 0, 30)
  assert.equal(badRot.ok, false)

  // +90° 旋转 + 平移 (1000, -500)
  const okRot = session.transformBy(1000, -500, 90)
  assert.equal(okRot.ok, true)
  const out = session.toMap().map

  // (100,0) rot +90° => (0,100) + (1000,-500) => (1000, -400)
  // (200,0) => (1000, -300), (200,300) => (700, -300)
  assert.equal(out.Objs.AvoidArea[0].points, '1000 -400 1000 -300 700 -300')
  assert.equal(out.Objs.AvoidArea[0].pose, '900 -350 90')

  // Bezier (100, 0) rot +90° => (0, 100); (200, 50) rot +90° => (-50, 200)
  const p1 = out.Objs.PathPoint.find((p) => p.name === 'p1')
  assert.equal(p1.connections[0].x1, 0)
  assert.equal(p1.connections[0].y1, 100)
  assert.equal(p1.connections[0].x2, -50)
  assert.equal(p1.connections[0].y2, 200)
  assert.equal(p1.bezier, '0 100 -50 200')
  assert.deepEqual(p1.connections[0].ext, { k: 1 })
})

test('4. raw 未知组同样受 90° 旋转约束并原样保留', () => {
  const m = {
    Header: 'umcl-map3',
    MapRes: 20,
    ObsPoints: [[0, 0]],
    Objs: { CustomVendorZone: [{ foo: 'bar', coords: [1, 2, 3] }] }
  }
  const session = new MapEditorSession(m, { txMm: 0, tyMm: 0, yawRad: 0 })
  assert.equal(session.hasZones(), true)
  assert.equal(session.transformBy(0, 0, 15).ok, false)
  assert.deepEqual(session.toMap().map.Objs.CustomVendorZone, m.Objs.CustomVendorZone)
})

test('5. 按车位打点保持精确整数毫米，且 PathPoint 重名拦截与原生 ::F 连线', () => {
  const session = new MapEditorSession(umcl3Raw, { txMm: 0, tyMm: 0, yawRad: 0 })
  const uidA = session.addObjectAtPose('PathPoint', { x: 123.4, y: -456.7, yaw: 12.34 }, 'p_car')
  const objA = session.objects.find((o) => o.uid === uidA)
  assert.equal(objA.position.x, 123)
  assert.equal(objA.position.y, -457)
  assert.equal(objA.name, 'p_car')

  // 重命名撞已有 p1 应拒绝
  const dupRes = session.updateObject(uidA, { name: 'p1' })
  assert.equal(dupRes.ok, false)
  assert.equal(session.objects.find((o) => o.uid === uidA).name, 'p_car')

  // 双向连线使用原生 ::F posture
  const p1 = session.objects.find((o) => o.kind === 'path' && o.name === 'p1')
  const linkRes = session.togglePathConnection(uidA, p1.uid, { bidirectional: true, postureDir: 'F' })
  assert.equal(linkRes.ok, true)
  const out = session.toMap().map
  const outCar = out.Objs.PathPoint.find((p) => p.name === 'p_car')
  assert.equal(outCar.connections[0].posture, '::F')
  assert.equal(outCar.postures, '::F')
})

test('6. 撤销栈受 40 步上限约束防止大地图内存膨胀', () => {
  const mini = { Header: 'umcl-map3', MapRes: 20, ObsPoints: [[0, 0]], Objs: {} }
  const session = new MapEditorSession(mini, { txMm: 0, tyMm: 0, yawRad: 0 })
  for (let i = 0; i < 55; i += 1) {
    session.addObject('GoalWithHeading', { x: i * 100, y: 0 })
  }
  let undoCount = 0
  while (session.undo()) undoCount += 1
  assert.equal(undoCount, 40)
})

test('7. 绕中心旋转与支点切换等价换算、拉线摆正及凸包范围计算精确', () => {
  // 绕中心 (1000, 1000) 旋转 +90° 且平移 (0, 0)：中心点本身保持在 (1000, 1000)，点 (2000, 1000) 落到 (1000, 2000)
  const pivot = { x: 1000, y: 1000 }
  const originRigid = pivotTransformToOriginRigid(0, 0, 90, pivot)
  const pCenter = applyRigidPoint(pivot, originRigid)
  const pRight = applyRigidPoint({ x: 2000, y: 1000 }, originRigid)
  assert.ok(Math.abs(pCenter.x - 1000) < 1e-6 && Math.abs(pCenter.y - 1000) < 1e-6)
  assert.ok(Math.abs(pRight.x - 1000) < 1e-6 && Math.abs(pRight.y - 2000) < 1e-6)

  // 切换到原点 (0,0) 再切回 center 必须完全可逆
  const asOrigin = originRigidToPivotTransform(originRigid, { x: 0, y: 0 })
  const backToOriginRigid = pivotTransformToOriginRigid(
    asOrigin.txMm,
    asOrigin.tyMm,
    asOrigin.yawDeg,
    { x: 0, y: 0 }
  )
  assert.ok(Math.abs(backToOriginRigid.txMm - originRigid.txMm) < 1e-6)
  assert.ok(Math.abs(backToOriginRigid.tyMm - originRigid.tyMm) < 1e-6)

  // Session.transformAround + getContentHull 范围一致
  const rectMap = {
    Header: 'umcl-map3',
    MapRes: 50,
    ObsPoints: [
      [1000, 1000, 2000],
      [3000, 1000, 2000]
    ],
    Objs: {}
  }
  const session = new MapEditorSession(rectMap, { txMm: 0, tyMm: 0, yawRad: 0 })
  const boundsBefore = session.getContentBounds()
  assert.deepEqual(boundsBefore.center, { x: 2000, y: 1500 })
  const hull = session.getContentHull()
  const previewRigid = pivotTransformToOriginRigid(500, -200, 90, boundsBefore.center)
  const previewBounds = computeHullBounds(hull, previewRigid)
  const res = session.transformAround(500, -200, 90, boundsBefore.center)
  assert.equal(res.ok, true)
  const boundsAfter = session.getContentBounds()
  assert.ok(Math.abs(boundsAfter.minX - previewBounds.minX) < 1e-3)
  assert.ok(Math.abs(boundsAfter.maxX - previewBounds.maxX) < 1e-3)
  assert.ok(Math.abs(boundsAfter.minY - previewBounds.minY) < 1e-3)
  assert.ok(Math.abs(boundsAfter.maxY - previewBounds.maxY) < 1e-3)

  // 两点拉平：倾斜 +3° 的墙应算出 -3°；倾斜 88° 的墙应算出 +2° 拉成 90° 垂直
  const d1 = computeLineStraightenDeltaDeg({ x: 0, y: 0 }, { x: Math.cos((3 * Math.PI) / 180) * 1000, y: Math.sin((3 * Math.PI) / 180) * 1000 })
  assert.ok(Math.abs(d1 - -3) < 1e-6, `expected -3, got ${d1}`)
  const d2 = computeLineStraightenDeltaDeg({ x: 0, y: 0 }, { x: Math.cos((88 * Math.PI) / 180) * 1000, y: Math.sin((88 * Math.PI) / 180) * 1000 })
  assert.ok(Math.abs(d2 - 2) < 1e-6, `expected +2, got ${d2}`)

  // 角度归一化与 90° 倍数判定
  assert.equal(normalizeAngleDeg(270), -90)
  assert.equal(normalizeAngleDeg(-180), 180)
  assert.equal(isQuarterAngleDeg(-90), true)
  assert.equal(isQuarterAngleDeg(15), false)
})

// 若本机存在真实 28 万点地图 weiron.json，附加一次只读性能与零丢点回归
const realWeiron = '/usr/local/urobot/params/map/weiron.json'
if (fs.existsSync(realWeiron)) {
  test('7. 真车 28 万点 weiron.json 只读解析/序列化零丢点且耗时 < 1500ms', () => {
    const raw = JSON.parse(fs.readFileSync(realWeiron, 'utf8'))
    const t0 = performance.now()
    const session = new MapEditorSession(raw, { txMm: 0, tyMm: 0, yawRad: 0 })
    const out = session.toMap().map
    const elapsed = performance.now() - t0
    assert.equal(out.NumPoints, raw.NumPoints, 'weiron.json NumPoints must not lose points')
    assert.ok(elapsed < 1500, `round-trip too slow: ${elapsed.toFixed(1)}ms`)
    console.log(`    weiron.json (${raw.NumPoints} pts) round-trip=${elapsed.toFixed(1)}ms`)
  })
}

console.log(`[EDITOR-UNIT] ===== 汇总: ${passed} PASS =====`)
