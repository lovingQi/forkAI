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
  computeDefaultBezierControls,
  computeHullBounds,
  computeLineStraightenDeltaDeg,
  isBezierConn,
  isQuarterAngleDeg,
  mirrorBezierControls,
  normalizeAngleDeg,
  originRigidToPivotTransform,
  pivotTransformToOriginRigid,
  snapPointToTangentRay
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

test('8. 常用安全/业务区新建（拖框矩形/多边形/禁行线）、编辑限速与未改区域无损保留', () => {
  const session = new MapEditorSession(umcl3Raw, { txMm: 0, tyMm: 0, yawRad: 0 })

  // 拖框创建避障修正区（AvoidFixArea）与限速区（VelLimitArea）
  const afUid = session.addRectObject('AvoidFixArea', { x: 1000, y: 1000 }, { x: 4200, y: 3100 })
  const vlUid = session.addRectObject('VelLimitArea', { x: 5000, y: 1000 }, { x: 7000, y: 2600 })
  const flUid = session.addLineObject('ForbiddenLine', { x: 0, y: 0 }, { x: 0, y: 3000 })
  const polyUid = session.addPolygonObject('ForbiddenArea', [
    { x: 0, y: 5000 },
    { x: 2000, y: 5000 },
    { x: 2500, y: 7000 },
    { x: 500, y: 7200 }
  ])
  assert.ok(afUid && vlUid && flUid && polyUid)

  // 修改限速值并验证回写
  const upd = session.updateObject(vlUid, { name: '慢行通道', vel: 350 })
  assert.equal(upd.ok, true)

  const out = session.toMap().map
  assert.equal(out.Objs.AvoidFixArea.length, 1)
  assert.equal(out.Objs.AvoidFixArea[0].points, '1000 1000 4200 3100')
  assert.equal(out.Objs.VelLimitArea[0].name, '慢行通道')
  assert.equal(out.Objs.VelLimitArea[0].vel, 350)
  assert.equal(out.Objs.ForbiddenLine[0].points, '0 0 0 3000')
  assert.equal(out.Objs.ForbiddenArea[0].points, '0 5000 2000 5000 2500 7000 500 7200')

  // 原有未编辑的 LaserShrinkArea / IOSheildArea 必须仍字节级一致
  assert.deepEqual(out.Objs.LaserShrinkArea, umcl3Raw.Objs.LaserShrinkArea)
  assert.deepEqual(out.Objs.IOSheildArea, umcl3Raw.Objs.IOSheildArea)

  // 多边形内部命中与点位优先于重叠区域
  const pOver = session.addObject('PathPoint', { x: 1500, y: 6000 }, { name: 'p_over' })
  assert.ok(pOver)
  const pickedPoint = session.pick({ x: 1500, y: 6000 }, 200)
  assert.equal(pickedPoint?.uid, pOver, 'point inside polygon must win over polygon')
  const pickedPoly = session.pick({ x: 1000, y: 6000 }, 100)
  assert.equal(pickedPoly?.uid, polyUid, 'clicking inside polygon must pick polygon')
})

test('9. 路径连线点选、直线↔贝塞尔弯道对称同步、单向反转、实时拖柄与删除', () => {
  const mini = { Header: 'umcl-map3', MapRes: 50, ObsPoints: [[0, 0]], Objs: {} }
  const session = new MapEditorSession(mini, { txMm: 0, tyMm: 0, yawRad: 0 })
  const u1 = session.addObject('PathPoint', { x: 0, y: 0 }, { name: 'p1' })
  const u2 = session.addObject('PathPoint', { x: 4000, y: 0 }, { name: 'p2' })

  // 自动连线（双向直线）
  const linkRes = session.ensurePathConnection(u1, u2, { bidirectional: true, postureDir: 'F', curve: false })
  assert.equal(linkRes.ok, true)
  assert.equal(linkRes.added, true)

  // 画布点选直线命中
  const picked = session.pickPathEdge({ x: 2000, y: 50 }, 200)
  assert.ok(picked)
  assert.equal(picked.hasReverse, true)
  assert.equal(isBezierConn(picked.conn), false)

  // 一键转为贝塞尔弯道（双向对称控制点自动生成）
  const toCurve = session.updatePathEdge(u1, u2, { type: 1 })
  assert.equal(toCurve.ok, true)
  const curvedEdge = session.getPathEdge(u1, u2)
  assert.ok(curvedEdge && isBezierConn(curvedEdge.conn) && curvedEdge.reverseConn && isBezierConn(curvedEdge.reverseConn))
  const expectedMirror = mirrorBezierControls(
    { x: 0, y: 0 },
    { x: 4000, y: 0 },
    {
      x1: curvedEdge.conn.x1,
      y1: curvedEdge.conn.y1,
      x2: curvedEdge.conn.x2,
      y2: curvedEdge.conn.y2
    }
  )
  assert.equal(curvedEdge.reverseConn.x1, expectedMirror.x1)
  assert.equal(curvedEdge.reverseConn.y1, expectedMirror.y1)
  assert.equal(curvedEdge.reverseConn.x2, expectedMirror.x2)
  assert.equal(curvedEdge.reverseConn.y2, expectedMirror.y2)

  // 实时拖拽 C1/C2 控制点 + 单次撤销恢复
  session.beginObjectDrag()
  const liveCtrl = { x1: 1200, y1: 1500, x2: 2800, y2: 1500 }
  assert.equal(session.setPathEdgeBezierLive(u1, u2, liveCtrl, true), true)
  assert.equal(session.endObjectDrag(), true)
  const afterDrag = session.getPathEdge(u1, u2)
  assert.equal(afterDrag.conn.y1, 1500)
  assert.equal(afterDrag.reverseConn.y2, 1500)

  // 贝塞尔弯道中点命中测试（曲线拱顶在 y > 1000 处）
  const hitCurve = session.pickPathEdge({ x: 2000, y: 1125 }, 180)
  assert.ok(hitCurve, 'should hit curved Bezier path near arc apex')

  // 切换单向并反转方向
  assert.equal(session.updatePathEdge(u1, u2, { bidirectional: false }).ok, true)
  assert.equal(session.getPathEdge(u1, u2).hasReverse, false)
  const flipped = session.updatePathEdge(u1, u2, { reverseDirection: true })
  assert.equal(flipped.ok, true)
  assert.deepEqual(flipped.edge, { fromUid: u2, toUid: u1 })
  assert.equal(session.getPathEdge(u1, u2), null)
  assert.ok(session.getPathEdge(u2, u1))

  // 删除连线与撤销
  assert.equal(session.removePathEdge(u2, u1, true), true)
  assert.equal(session.getPathEdge(u2, u1), null)
  assert.equal(session.undo(), true)
  assert.ok(session.getPathEdge(u2, u1))

  // 默认弯道控制点合理性
  const defCtrl = computeDefaultBezierControls({ x: 0, y: 0 }, { x: 2000, y: 0 })
  assert.ok(Math.abs(defCtrl.y1) >= 250 && Math.abs(defCtrl.y2) >= 250)
})

test('10. 拖动或改坐标移动路径点时，双向贝塞尔弯道保持来去完全重合且支持单步撤销', () => {
  const mini = { Header: 'umcl-map3', MapRes: 50, ObsPoints: [[0, 0]], Objs: {} }
  const session = new MapEditorSession(mini, { txMm: 0, tyMm: 0, yawRad: 0 })
  const u1 = session.addObject('PathPoint', { x: 0, y: 0 }, { name: 'p1' })
  const u2 = session.addObject('PathPoint', { x: 2000, y: 0 }, { name: 'p2' })
  const u3 = session.addObject('PathPoint', { x: 4000, y: -2000 }, { name: 'p3' })
  const u4 = session.addObject('PathPoint', { x: 4000, y: -4000 }, { name: 'p4' })

  session.ensurePathConnection(u1, u2, { bidirectional: true, postureDir: 'F', curve: false })
  session.ensurePathConnection(u2, u3, { bidirectional: true, postureDir: 'F', curve: true })
  session.ensurePathConnection(u3, u4, { bidirectional: true, postureDir: 'F', curve: false })

  const assertBidirectionalCoincident = (label) => {
    const p2 = session.objects.find((o) => o.uid === u2)
    const p3 = session.objects.find((o) => o.uid === u3)
    const edge = session.getPathEdge(u2, u3)
    assert.ok(edge && edge.reverseConn, `${label}: edge must remain bidirectional`)
    const fwdC1 = { x: p2.position.x + edge.conn.x1, y: p2.position.y + edge.conn.y1 }
    const fwdC2 = { x: p2.position.x + edge.conn.x2, y: p2.position.y + edge.conn.y2 }
    const revC1 = { x: p3.position.x + edge.reverseConn.x1, y: p3.position.y + edge.reverseConn.y1 }
    const revC2 = { x: p3.position.x + edge.reverseConn.x2, y: p3.position.y + edge.reverseConn.y2 }
    assert.deepEqual(revC1, fwdC2, `${label}: rev C1 must equal fwd C2`)
    assert.deepEqual(revC2, fwdC1, `${label}: rev C2 must equal fwd C1`)
  }

  assertBidirectionalCoincident('initial')
  const beforeEdge = JSON.parse(JSON.stringify(session.getPathEdge(u2, u3)))

  // 1) 模拟画布连续拖拽 p3：p2->p3 与 p3->p2 必须全程重合，且 p2 端控制点 C1 世界坐标不变
  const p2Before = session.objects.find((o) => o.uid === u2)
  const c1WorldBefore = { x: p2Before.position.x + beforeEdge.conn.x1, y: p2Before.position.y + beforeEdge.conn.y1 }
  session.beginObjectDrag()
  assert.equal(session.setPathPointPositionLive(u3, { x: 4320.4, y: -2450.6 }), true)
  assertBidirectionalCoincident('mid-drag-1')
  assert.equal(session.setPathPointPositionLive(u3, { x: 4600, y: -2700 }), true)
  assertBidirectionalCoincident('mid-drag-2')
  assert.equal(session.endObjectDrag(), true)
  assertBidirectionalCoincident('after-drag')

  const afterDragEdge = session.getPathEdge(u2, u3)
  assert.equal(p2Before.position.x + afterDragEdge.conn.x1, c1WorldBefore.x, 'p2 handle C1 must stay anchored to p2')
  assert.equal(p2Before.position.y + afterDragEdge.conn.y1, c1WorldBefore.y, 'p2 handle C1 must stay anchored to p2')

  // 单步撤销恢复 p3 位置及双向控制点
  assert.equal(session.undo(), true)
  assert.deepEqual(session.objects.find((o) => o.uid === u3).position, { x: 4000, y: -2000 })
  assert.deepEqual(JSON.parse(JSON.stringify(session.getPathEdge(u2, u3).conn)), beforeEdge.conn)
  assert.deepEqual(
    JSON.parse(JSON.stringify(session.getPathEdge(u2, u3).reverseConn)),
    beforeEdge.reverseConn
  )

  // 2) 属性面板修改 p3 坐标（updateObject）：同样保持双向贝塞尔重合
  assert.equal(session.updateObject(u3, { position: { x: 4500, y: -2300 } }).ok, true)
  assertBidirectionalCoincident('after-updateObject')
})

test('11. 贝塞尔与直线相切：自动生成相切弯道、拖动 p4/p3 检测与吸附、以及一键对齐切线', () => {
  const mini = { Header: 'umcl-map3', MapRes: 50, ObsPoints: [[0, 0]], Objs: {} }
  const session = new MapEditorSession(mini, { txMm: 0, tyMm: 0, yawRad: 0 })
  const u1 = session.addObject('PathPoint', { x: 0, y: 0 }, { name: 'p1' })
  const u2 = session.addObject('PathPoint', { x: 2000, y: 0 }, { name: 'p2' })
  const u3 = session.addObject('PathPoint', { x: 4000, y: -2000 }, { name: 'p3' })
  const u4 = session.addObject('PathPoint', { x: 4000, y: -4000 }, { name: 'p4' })

  session.ensurePathConnection(u1, u2, { bidirectional: true, postureDir: 'F', curve: false })
  session.ensurePathConnection(u2, u3, { bidirectional: true, postureDir: 'F', curve: false })
  session.ensurePathConnection(u3, u4, { bidirectional: true, postureDir: 'F', curve: false })

  // 一键转为贝塞尔弯道时，应自动与 p1-p2（水平向右）及 p3-p4（竖直向下）两端严格相切
  assert.equal(session.updatePathEdge(u2, u3, { type: 1 }).ok, true)
  const tangency0 = session.getBezierEdgeTangency(u2, u3)
  assert.ok(tangency0.start && tangency0.start.isTangent, `p2 end should be tangent, got ${tangency0.start?.angleDiffDeg}`)
  assert.ok(tangency0.end && tangency0.end.isTangent, `p3 end should be tangent, got ${tangency0.end?.angleDiffDeg}`)

  // 选中 p4 时可检测到与 p2-p3 相切
  const p4Checks0 = session.getPointTangencyChecks(u4)
  assert.equal(p4Checks0.length, 1)
  assert.equal(p4Checks0[0].isTangent, true)
  assert.ok(p4Checks0[0].angleDiffDeg <= 0.5)

  // 拖动 p4 偏离竖直线（向右偏 400mm）后，立即检出偏角非 0
  assert.equal(session.updateObject(u4, { position: { x: 4400, y: -4000 } }).ok, true)
  const p4ChecksOff = session.getPointTangencyChecks(u4)
  assert.equal(p4ChecksOff.length, 1)
  assert.equal(p4ChecksOff[0].isTangent, false)
  assert.ok(p4ChecksOff[0].angleDiffDeg > 10 && p4ChecksOff[0].angleDiffDeg < 13, `expected ~11.3°, got ${p4ChecksOff[0].angleDiffDeg}`)

  // 拖动 p4 靠近出弯切线时，磁吸辅助应将其吸附回 x=4000
  const p4Rays = session.getTangentSnapRaysForPoint(u4)
  const snappedP4 = snapPointToTangentRay({ x: 4060, y: -4200 }, p4Rays, 120)
  assert.ok(snappedP4, 'p4 near exit tangent should snap')
  assert.equal(snappedP4.pt.x, 4000)
  assert.equal(snappedP4.pt.y, -4200)

  // 一键对齐 p4 到出弯切线：保持 p3-p4 长度并恢复相切
  const origDist = Math.hypot(4400 - 4000, -4000 - -2000)
  const alignPtRes = session.alignPointToTangent(u4, u3, u2)
  assert.equal(alignPtRes.ok, true)
  const p4AfterAlign = session.objects.find((o) => o.uid === u4)
  assert.equal(p4AfterAlign.position.x, 4000)
  assert.ok(Math.abs(Math.hypot(p4AfterAlign.position.x - 4000, p4AfterAlign.position.y - -2000) - origDist) <= 2)
  assert.equal(session.getPointTangencyChecks(u4)[0].isTangent, true)

  // 故意把 p4 移到斜方向，测试边属性面板「自动对齐两端切线」反过来让弯道对齐新直线
  assert.equal(session.updateObject(u4, { position: { x: 4600, y: -4000 } }).ok, true)
  assert.equal(session.getBezierEdgeTangency(u2, u3).end.isTangent, false)
  assert.equal(session.updatePathEdge(u2, u3, { alignTangents: true }).ok, true)
  const tangencyAfter = session.getBezierEdgeTangency(u2, u3)
  assert.equal(tangencyAfter.start.isTangent, true)
  assert.equal(tangencyAfter.end.isTangent, true)

  // 续画直线场景：从 p3 获取新点切线吸附射线应包含当前出弯方向（kind === 'bezier'）
  const newPtRays = session.getTangentSnapRaysForNewPoint(u3)
  const bzRay = newPtRays.find((r) => r.kind === 'bezier')
  assert.ok(bzRay, 'should include bezier exit tangent ray')
  const p3Pos = session.objects.find((o) => o.uid === u3).position
  const p4Pos = session.objects.find((o) => o.uid === u4).position
  const expectedLen = Math.hypot(p4Pos.x - p3Pos.x, p4Pos.y - p3Pos.y)
  const expectedDirX = (p4Pos.x - p3Pos.x) / expectedLen
  const expectedDirY = (p4Pos.y - p3Pos.y) / expectedLen
  assert.ok(Math.abs(bzRay.dir.x - expectedDirX) < 0.02)
  assert.ok(Math.abs(bzRay.dir.y - expectedDirY) < 0.02)
})

test('12. 两段直线共线辅助：续画延长吸附、拖动外端点/中间点共线吸附与一键对齐、直角拐角不误报', () => {
  const mini = { Header: 'umcl-map3', MapRes: 50, ObsPoints: [[0, 0]], Objs: {} }
  const session = new MapEditorSession(mini, { txMm: 0, tyMm: 0, yawRad: 0 })

  // 构造 p3 -> p4（竖直）-> p5（水平，90°直角拐角）-> p6（略微歪斜 ~5.7°）
  const u3 = session.addObject('PathPoint', { x: 4000, y: 2000 }, { name: 'p3' })
  const u4 = session.addObject('PathPoint', { x: 4000, y: 0 }, { name: 'p4' })
  const u5 = session.addObject('PathPoint', { x: 2000, y: 0 }, { name: 'p5' })
  const u6 = session.addObject('PathPoint', { x: 0, y: -200 }, { name: 'p6' })

  session.ensurePathConnection(u3, u4, { bidirectional: true, postureDir: 'F', curve: false })
  session.ensurePathConnection(u4, u5, { bidirectional: true, postureDir: 'F', curve: false })
  session.ensurePathConnection(u5, u6, { bidirectional: true, postureDir: 'F', curve: false })

  // 1) 直角拐角 p3-p4-p5（90°）不应在 p4 产生误报折角告警
  const p4Checks = session.getPointTangencyChecks(u4)
  assert.equal(
    p4Checks.some((c) => c.kind === 'straight-mid'),
    false,
    '90° corner p3-p4-p5 must not show false straight-mid warning'
  )

  // 2) 选中外端点 p6：应检出与 p4-p5 的偏角（~5.7°），支持磁吸和一键对齐延长线
  const p6Checks = session.getPointTangencyChecks(u6)
  assert.equal(p6Checks.length, 1)
  assert.equal(p6Checks[0].kind, 'straight-ext')
  assert.equal(p6Checks[0].isTangent, false)
  assert.ok(p6Checks[0].angleDiffDeg > 5 && p6Checks[0].angleDiffDeg < 6.5)

  const p6Rays = session.getTangentSnapRaysForPoint(u6)
  const snappedP6 = snapPointToTangentRay({ x: -100, y: -60 }, p6Rays, 120)
  assert.ok(snappedP6 && snappedP6.ray.kind === 'straight-ext')
  assert.equal(snappedP6.pt.y, 0)

  // 3) 选中中间点 p5：应检出 p4-p5-p6 折角（~5.7°），支持向 p4-p6 连线磁吸与一键投影对齐
  const p5Checks = session.getPointTangencyChecks(u5)
  const midChk = p5Checks.find((c) => c.kind === 'straight-mid')
  assert.ok(midChk && !midChk.isTangent)
  const p5Rays = session.getTangentSnapRaysForPoint(u5)
  const snappedP5 = snapPointToTangentRay({ x: 2000, y: -80 }, p5Rays, 120)
  assert.ok(snappedP5 && snappedP5.ray.kind === 'straight-mid')
  assert.equal(snappedP5.pt.y, -100) // p4(4000,0) 与 p6(0,-200) 中点 y=-100

  assert.equal(session.alignPointToTangent(u5, u5, u4, 'straight-mid').ok, true)
  const midAfter = session.getPointTangencyChecks(u5).find((c) => c.kind === 'straight-mid')
  assert.ok(midAfter && midAfter.isTangent, 'p5 should be collinear after straight-mid align')

  // 4) 斜向两段直线续画新点：p7(0,0) -> p8(1000,1000) 续画新点靠近 (2040, 1980) 应吸附到 45° 延长线
  const u7 = session.addObject('PathPoint', { x: 0, y: 10000 }, { name: 'p7' })
  const u8 = session.addObject('PathPoint', { x: 1000, y: 11000 }, { name: 'p8' })
  session.ensurePathConnection(u7, u8, { bidirectional: true, postureDir: 'F', curve: false })
  const newRays = session.getTangentSnapRaysForNewPoint(u8)
  assert.equal(newRays.length, 1)
  assert.equal(newRays[0].kind, 'straight-ext')
  const snappedNew = snapPointToTangentRay({ x: 2040, y: 11980 }, newRays, 120)
  assert.ok(snappedNew, 'diagonal continuation should snap onto straight extension')
  assert.equal(snappedNew.pt.x - 1000, snappedNew.pt.y - 11000)
})

test('13. 车端各安全/业务区域专属参数解析、新建默认值、编辑回写与撤销（对齐 jarvis-fork）', () => {
  // 1) 从 umcl-map3.json 解析已有 IOSheildArea / LaserShrinkArea / OutPalletArea：开放编辑且提取专属参数
  const session = new MapEditorSession(umcl3Raw, { txMm: 0, tyMm: 0, yawRad: 0 })
  const ioObj = session.objects.find((o) => o.group === 'IOSheildArea')
  const lsObj = session.objects.find((o) => o.group === 'LaserShrinkArea')
  const opObj = session.objects.find((o) => o.group === 'OutPalletArea')
  assert.ok(ioObj && !ioObj.readonly)
  assert.ok(lsObj && !lsObj.readonly)
  assert.ok(opObj && !opObj.readonly)
  assert.equal(ioObj.areaParams.io_number_1, 'io_21_disable')
  assert.equal(ioObj.areaParams.io_number_2, 'io_28_disable')
  assert.equal(lsObj.areaParams.left_laser_right_limit, -10)
  assert.equal(lsObj.areaParams.right_laser_left_limit, 10)
  assert.equal(opObj.areaParams.back_laser_shrink, false)

  // 未修改前必须仍字节级一致
  const untouchedOut = session.toMap().map
  assert.deepEqual(untouchedOut.Objs.IOSheildArea, umcl3Raw.Objs.IOSheildArea)
  assert.deepEqual(untouchedOut.Objs.LaserShrinkArea, umcl3Raw.Objs.LaserShrinkArea)
  assert.deepEqual(untouchedOut.Objs.OutPalletArea, umcl3Raw.Objs.OutPalletArea)

  // 2) 编辑已有 LaserShrinkArea 限角与 IOSheildArea 槽位，再验证撤销恢复
  assert.equal(
    session.updateObject(lsObj.uid, {
      name: 'L1',
      areaParams: {
        left_laser_left_limit: -70,
        left_laser_right_limit: 90,
        right_laser_left_limit: -80,
        right_laser_right_limit: 85
      }
    }).ok,
    true
  )
  assert.equal(
    session.updateObject(ioObj.uid, {
      name: 'io1',
      areaParams: {
        io_number_1: 'io_21_disable',
        io_number_2: '',
        io_number_3: 'io_12_disable',
        io_number_4: ''
      }
    }).ok,
    true
  )
  const editedOut = session.toMap().map
  assert.equal(editedOut.Objs.LaserShrinkArea[0].name, 'L1')
  assert.equal(editedOut.Objs.LaserShrinkArea[0].left_laser_left_limit, -70)
  assert.equal(editedOut.Objs.LaserShrinkArea[0].right_laser_right_limit, 85)
  assert.equal(editedOut.Objs.IOSheildArea[0].name, 'io1')
  assert.equal(editedOut.Objs.IOSheildArea[0].io_number_2, '')
  assert.equal(editedOut.Objs.IOSheildArea[0].io_number_3, 'io_12_disable')

  // 撤销 IOSheildArea 修改应完整恢复 areaParams
  assert.equal(session.undo(), true)
  assert.equal(session.objects.find((o) => o.uid === ioObj.uid).areaParams.io_number_2, 'io_28_disable')

  // 3) 新建 AvoidFixArea / OutPalletArea / DetourArea / DevComArea 默认值与回写
  const afUid = session.addRectObject('AvoidFixArea', { x: 0, y: 0 }, { x: 2000, y: 2000 }, { name: 'AF_gate' })
  const dtUid = session.addRectObject('DetourArea', { x: 3000, y: 0 }, { x: 5000, y: 2000 }, { name: 'DT1' })
  const dcUid = session.addRectObject('DevComArea', { x: 6000, y: 0 }, { x: 8000, y: 2000 }, { name: 'P001' })
  assert.equal(
    session.updateObject(afUid, {
      areaParams: {
        clearance_fast_vel: 400,
        clearance_slow_vel: 100,
        clearance_front_min: 50,
        clearance_front_max: 800,
        clearance_back_min: 50,
        clearance_back_max: 800,
        clearance_side_min: 0,
        clearance_side_max: 50
      }
    }).ok,
    true
  )
  assert.equal(session.updateObject(dtUid, { areaParams: { wait_time_ms: 15000 } }).ok, true)
  assert.equal(session.updateObject(dcUid, { areaParams: { devType: 'door', devParams: 'D01' } }).ok, true)
  const newOut = session.toMap().map
  assert.equal(newOut.Objs.AvoidFixArea[0].clearance_front_max, 800)
  assert.equal(newOut.Objs.AvoidFixArea[0].clearance_side_max, 50)
  assert.equal(newOut.Objs.DetourArea[0].wait_time_ms, 15000)
  assert.equal(newOut.Objs.DevComArea[0].devType, 'door')
  assert.equal(newOut.Objs.DevComArea[0].devParams, 'D01')

  // 4) VelLimitArea 从 jarvis-fork 原生名称 V400 自动解析限速值
  const velMap = {
    Header: 'umcl-map3',
    MapRes: 50,
    ObsPoints: [[0, 0]],
    Objs: {
      VelLimitArea: [{ name: 'V400', points: '0 0 1000 1000', pose: '500 500 0' }]
    }
  }
  const velSession = new MapEditorSession(velMap, { txMm: 0, tyMm: 0, yawRad: 0 })
  assert.equal(velSession.objects[0].vel, 400)
})

test('14. 多层重叠区域支持 pickAll 全量命中、点击循环拾取与 getOverlappingAreas 重叠列表查询', () => {
  const session = new MapEditorSession(umcl3Raw, { txMm: 0, tyMm: 0, yawRad: 0 })
  // umcl-map3.json 中 IOSheildArea / LaserShrinkArea / OutPalletArea 三个区域在 (-15200, 3850) 处完全重叠
  const overlapPt = { x: -15200, y: 3850 }
  const all = session.pickAll(overlapPt, 100)
  const areaGroups = all.map((o) => o.group)
  assert.equal(all.length, 3, `expected 3 stacked areas, got ${areaGroups.join(',')}`)
  assert.ok(areaGroups.includes('IOSheildArea'))
  assert.ok(areaGroups.includes('LaserShrinkArea'))
  assert.ok(areaGroups.includes('OutPalletArea'))

  // 连续 pick 应按面积从小到大循环选中 3 个不同区域
  const p1 = session.pick(overlapPt, 100)
  const p2 = session.pick(overlapPt, 100, p1.uid)
  const p3 = session.pick(overlapPt, 100, p2.uid)
  const p4 = session.pick(overlapPt, 100, p3.uid)
  assert.equal(new Set([p1.uid, p2.uid, p3.uid]).size, 3)
  assert.equal(p4.uid, p1.uid)

  // getOverlappingAreas 应返回全部重叠区域并按面积排序；按可见性过滤后只返回可见项
  const overlaps = session.getOverlappingAreas(p1.uid)
  assert.equal(overlaps.length, 3)
  const onlyNonLaser = session.getOverlappingAreas(p1.uid, (o) => o.group !== 'LaserShrinkArea')
  assert.equal(onlyNonLaser.length, 2)
  assert.equal(onlyNonLaser.some((o) => o.group === 'LaserShrinkArea'), false)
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
