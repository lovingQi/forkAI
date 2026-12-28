import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import ts from 'typescript'

const srcPath = resolve(process.cwd(), 'src/utils/pallet.ts')
const tsCode = readFileSync(srcPath, 'utf8')
const transpiled = ts.transpileModule(tsCode, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 }
}).outputText
const mod = await import(`data:text/javascript;base64,${Buffer.from(transpiled).toString('base64')}`)

const {
  DEFAULT_PALLET_DEPTH_MM,
  buildFpvForkGuides,
  buildPalletGeometry,
  computePalletAlignment,
  formatPalletStage,
  formatSignedMs,
  palletDetectEqual,
  parsePalletDetect,
  timeSyncSeverity
} = mod

// 1. 前沿面中心 + 外法线 th=0°（面向 +x 来车，主体向 -x 延伸 1200mm 默认深度）
{
  const g = buildPalletGeometry({ x: 1000, y: 200, th: 0 }, 1000, 0)
  assert.equal(g.isDefaultDepth, true)
  assert.equal(g.depthMm, DEFAULT_PALLET_DEPTH_MM)
  assert.equal(g.widthMm, 1000)
  // frontLeft = (1000, 700), frontRight = (1000, -300), backRight = (-200, -300), backLeft = (-200, 700)
  assert.ok(Math.abs(g.corners[0].x - 1000) < 1e-6 && Math.abs(g.corners[0].y - 700) < 1e-6)
  assert.ok(Math.abs(g.corners[1].x - 1000) < 1e-6 && Math.abs(g.corners[1].y - -300) < 1e-6)
  assert.ok(Math.abs(g.corners[2].x - -200) < 1e-6 && Math.abs(g.corners[2].y - -300) < 1e-6)
  assert.ok(Math.abs(g.corners[3].x - -200) < 1e-6 && Math.abs(g.corners[3].y - 700) < 1e-6)
  assert.ok(g.normalTip.x > 1000 && Math.abs(g.normalTip.y - 200) < 1e-6)
  assert.equal(g.pockets.length, 2)
  assert.ok(g.pockets[0][2].x < 1000 && g.pockets[1][2].x < 1000)
  console.log('[PALLET-UNIT] PASS  1. 前沿面中心与默认深度 1200mm 几何')
}

// 2. 显式 pallet_length=800 + 旋转 th=90°（面向 +y，主体向 -y 延伸 800mm）
{
  const g = buildPalletGeometry({ x: 0, y: 0, th: 90 }, 1200, 800)
  assert.equal(g.isDefaultDepth, false)
  assert.equal(g.depthMm, 800)
  // th=90: u=(0,1), v=(-1,0); frontLeft=(-600,0), backRight=(600,-800)
  assert.ok(Math.abs(g.corners[0].x - -600) < 1e-6 && Math.abs(g.corners[0].y - 0) < 1e-6)
  assert.ok(Math.abs(g.corners[2].x - 600) < 1e-6 && Math.abs(g.corners[2].y - -800) < 1e-6)
  console.log('[PALLET-UNIT] PASS  2. 旋转 90° 与显式 pallet_length=800 几何')
}

// 3. 横向偏差 / 纵向距离 / ±180° 航向归一化
{
  const al = computePalletAlignment([2000, 50, 178], { x: 0, y: 0, th: -179 })
  // th=-179°, u ≈ (-1, 0), v ≈ (0, -1), heading = 178 - (-179) = 357 -> -3°
  assert.ok(Math.abs(al.headingDeg - -3) < 1e-6)

  const al2 = computePalletAlignment([2000, 120, 4], { x: 0, y: 0, th: 0 })
  assert.ok(Math.abs(al2.longitudinalMm - 2000) < 1e-6)
  assert.ok(Math.abs(al2.lateralMm - 120) < 1e-6)
  assert.ok(Math.abs(al2.headingDeg - 4) < 1e-6)
  console.log('[PALLET-UNIT] PASS  3. 纵向/横向/航向偏差与跨±180°归一化')
}

// 4. 解析与去重比较 + 阶段中文格式化
{
  const parsed = parsePalletDetect({
    version: 7,
    updated_ms: 1700000000000,
    active: false,
    source: 'get_pallet',
    stage: 'Succeed',
    frame: 'map',
    source_frame: 'odom',
    filtered: true,
    sample_count: 10,
    need_frames: 10,
    pallet_width: 1000,
    pallet_length: 0,
    pose: { x: 100, y: 200, th: 90 },
    raw_pose: { x: 102, y: 198, th: 90.4 },
    raw_local: { x: -1850, y: 15, th: 0.5 },
    raw_samples: [{ x: 102, y: 198, th: 90.4 }],
    ref_line: [{ x: 100, y: 2700 }, { x: 100, y: 1200 }],
    time_sync: {
      pose_diff_ms: -8,
      max_abs_pose_diff_ms: 21,
      cam_age_ms: 68,
      sync_reject_count: 0,
      sync_ok: true,
      threshold_ms: 300
    }
  })
  assert.ok(parsed)
  assert.equal(parsed.version, 7)
  assert.equal(parsed.sourceFrame, 'odom')
  assert.equal(parsed.rawSamples.length, 1)
  assert.equal(parsed.refLine?.length, 2)
  assert.equal(parsed.timeSync?.poseDiffMs, -8)
  assert.equal(parsed.timeSync?.maxAbsPoseDiffMs, 21)
  assert.equal(parsed.timeSync?.camAgeMs, 68)
  assert.equal(timeSyncSeverity(parsed.timeSync), 'ok')
  assert.equal(timeSyncSeverity({ ...parsed.timeSync, poseDiffMs: 85 }), 'warn')
  assert.equal(timeSyncSeverity({ ...parsed.timeSync, syncOk: false, syncRejectCount: 2 }), 'bad')
  assert.equal(formatSignedMs(-8), '-8ms')
  assert.equal(formatSignedMs(12), '+12ms')
  assert.equal(palletDetectEqual(parsed, { ...parsed }), true)
  assert.equal(palletDetectEqual(parsed, { ...parsed, version: 8 }), false)
  assert.equal(palletDetectEqual(parsed, { ...parsed, timeSync: { ...parsed.timeSync, poseDiffMs: 12 } }), false)
  assert.equal(parsePalletDetect({ version: 0 }), null)
  assert.equal(formatPalletStage('PalletObserve', true), '相机观察攒帧')
  assert.equal(formatPalletStage('Succeed', false), '已完成（保留）')
  console.log('[PALLET-UNIT] PASS  4. 协议解析、等价比较与阶段格式化')
}

// 5. 方案 B：按真实车端标定内外参反投影 3D 双插齿引导线与距离标尺
{
  const guides = buildFpvForkGuides({
    source: 'file',
    fx: 444.358978,
    fy: 449.509644,
    cx: 333.112517,
    cy: 243.224294,
    posX: -46.597,
    posY: -433.297,
    posZ: -535.969,
    rotX: 0.275,
    rotY: 1.195,
    rotZ: 0.033,
    calibWidth: 640,
    calibHeight: 480,
    forkSpacingMm: 560,
    forkYmm: 0
  })
  assert.ok(guides)
  assert.equal(guides.width, 640)
  assert.equal(guides.height, 480)
  assert.equal(guides.distanceTicks.length, 4)
  assert.equal(guides.distanceTicks[0].label, '1.0m')
  // 近端左插齿 < 中轴 < 右插齿，且远端收敛于灭点附近
  assert.ok(guides.leftForkLine.p1.x < guides.centerLine.p1.x && guides.centerLine.p1.x < guides.rightForkLine.p1.x)
  assert.ok(guides.leftForkLine.p2.x < guides.centerLine.p2.x && guides.centerLine.p2.x < guides.rightForkLine.p2.x)
  assert.ok(
    Math.abs(guides.rightForkLine.p2.x - guides.leftForkLine.p2.x) <
      Math.abs(guides.rightForkLine.p1.x - guides.leftForkLine.p1.x)
  )
  assert.ok(guides.vanishingPoint && guides.vanishingPoint.x > 330 && guides.vanishingPoint.x < 355)
  assert.ok(guides.vanishingPoint && guides.vanishingPoint.y > 235 && guides.vanishingPoint.y < 255)
  // 无效或缺失标定返回 null（不乱画误导性参考线）
  assert.equal(buildFpvForkGuides(null), null)
  assert.equal(buildFpvForkGuides({ fx: 0, fy: 450, cx: 320, cy: 240, posX: 0, posY: 0, posZ: 0, rotX: 0, rotY: 0, rotZ: 0, calibWidth: 640, calibHeight: 480 }), null)
  console.log('[PALLET-UNIT] PASS  5. 相机标定 3D 双插齿引导线、灭点与距离标尺投影')
}

console.log('[PALLET-UNIT] ===== 5/5 PASS =====')
