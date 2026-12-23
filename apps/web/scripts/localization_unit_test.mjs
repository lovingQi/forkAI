/**
 * 定位状态统一判读与评分归一化单元测试（无需浏览器，Node 20+ 直接运行）。
 * 运行：cd apps/web && node scripts/localization_unit_test.mjs
 */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const srcDir = path.resolve(__dirname, '../src')

function loadTsModule(relPath, extraDeps = {}) {
  const code = fs.readFileSync(path.join(srcDir, relPath), 'utf8')
  const out = ts.transpileModule(code, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 }
  }).outputText
  const mod = { exports: {} }
  const req = (id) => {
    if (extraDeps[id]) return extraDeps[id]
    throw new Error(`Unexpected import ${id} in ${relPath}`)
  }
  new Function('exports', 'require', 'module', out)(mod.exports, req, mod)
  return mod.exports
}

const telemetry = loadTsModule('utils/telemetry.ts')
const locMod = loadTsModule('utils/localization.ts', { '@/utils/telemetry': telemetry })

const { normalizeLocScorePct, isLocScoreLow } = telemetry
const { evaluateLocalizationStatus } = locMod

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`  [PASS] ${name}`)
}

function makeLoc(overrides = {}) {
  return {
    available: true,
    phase: 5,
    phaseName: 'TRACKING',
    scanSeen: true,
    odomAvailable: true,
    mapLoading: false,
    mapReady: true,
    initialized: true,
    healthAvailable: true,
    mapEpoch: 1,
    activeMapName: '2026-12-15-16-45-40',
    activeMapPath: '/usr/local/urobot/params/map/fmditu/project.json',
    lastMapError: '',
    detail: 'localization health is available',
    updatedAtMs: 1700000000000,
    switchState: 'idle',
    switchId: '',
    targetMapEntry: '',
    targetMapName: '',
    targetMapPath: '',
    oldEpoch: 0,
    indexSaved: true,
    switchError: '',
    switchMessage: '',
    ...overrides
  }
}

console.log('=== localization.ts & telemetry.ts 单元测试 ===')

test('千分制整型 score=1 严禁误判 100%，小数 0.98 正确转 98%', () => {
  assert.equal(normalizeLocScorePct(940), 94)
  assert.equal(normalizeLocScorePct(520), 52)
  assert.equal(normalizeLocScorePct(1), 0)
  assert.equal(normalizeLocScorePct(0), 0)
  assert.equal(normalizeLocScorePct(0.98), 98)
  assert.equal(isLocScoreLow(1), true)
  assert.equal(isLocScoreLow(520), true)
  assert.equal(isLocScoreLow(940), false)
  assert.equal(isLocScoreLow(0.98), false)
})

test('离线态返回 offline 且不展开详情', () => {
  const s = evaluateLocalizationStatus({ connected: false, localizationMode: '3d', localizationState: null })
  assert.equal(s.kind, 'offline')
  assert.equal(s.showDetail, false)
  assert.equal(s.canAutoLocalize, false)
})

test('初连未收到 localizationMode 时不闪显「定位成功」', () => {
  const s = evaluateLocalizationStatus({ connected: true, localizationMode: '', localizationState: null, score: 0.98 })
  assert.equal(s.kind, 'loading')
  assert.equal(s.shortLabel, '定位中')
  assert.equal(s.showDetail, false)
})

test('3D TRACKING 且健康无报错 → 仅简显「定位成功」且 showDetail=false', () => {
  const s = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc(),
    score: 938,
    alarm: 'normal'
  })
  assert.equal(s.kind, 'ok')
  assert.equal(s.shortLabel, '定位成功')
  assert.equal(s.showDetail, false)
  assert.equal(s.activeMapName, '2026-12-15-16-45-40')
})

test('3D LOADING_MAP(1) 与 INITIALIZING(4) 无报错 → 简显「定位中」', () => {
  const s1 = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ phase: 1, phaseName: 'LOADING_MAP', mapLoading: true })
  })
  assert.equal(s1.kind, 'loading')
  assert.equal(s1.shortLabel, '定位中')
  assert.equal(s1.showDetail, false)
  assert.ok(s1.blockAutoLocalizeReason.length > 0)

  const s4 = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ phase: 4, phaseName: 'INITIALIZING', healthAvailable: false })
  })
  assert.equal(s4.kind, 'loading')
  assert.equal(s4.shortLabel, '定位中')
  assert.equal(s4.showDetail, false)
})

test('3D 服务从未成功查询时 available=false → 显示「定位状态未知」+「暂无成功记录」，绝不伪造时间戳或 ERROR', () => {
  const s = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ available: false, updatedAtMs: 1700000123456 }),
    lastSuccessAtMs: 0
  })
  assert.equal(s.kind, 'anomaly')
  assert.equal(s.shortLabel, '定位状态未知')
  assert.equal(s.showDetail, true)
  assert.match(s.reason, /暂无成功记录/)
  assert.doesNotMatch(s.reason, /ERROR/)
  assert.equal(s.canAutoLocalize, false)
  assert.ok(s.blockAutoLocalizeReason.length > 0)
})

test('3D 服务曾成功查询后失联 → 显示「定位状态未知」+ 上次成功查询时间', () => {
  const s = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ available: false, updatedAtMs: 1700000999000 }),
    lastSuccessAtMs: 1700000000000
  })
  assert.equal(s.shortLabel, '定位状态未知')
  assert.match(s.reason, /上次成功查询：\d{2}:\d{2}:\d{2}/)
  assert.doesNotMatch(s.reason, /暂无成功记录/)
})

test('3D 阶段 0(WAITING_SENSORS)、2(WAITING_MAP)、3(WAITING_INITIAL_POSE)、100(ERROR) 均准确展开', () => {
  const s0 = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ phase: 0, phaseName: 'WAITING_SENSORS', scanSeen: false, odomAvailable: true })
  })
  assert.equal(s0.showDetail, true)
  assert.match(s0.reason, /未收到点云/)
  assert.ok(s0.blockAutoLocalizeReason.length > 0)

  const s2 = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ phase: 2, phaseName: 'WAITING_MAP', mapReady: false, lastMapError: 'missing pcd' })
  })
  assert.equal(s2.showDetail, true)
  assert.match(s2.reason, /missing pcd/)

  const s3 = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ phase: 3, phaseName: 'WAITING_INITIAL_POSE', initialized: false, healthAvailable: false })
  })
  assert.equal(s3.showDetail, true)
  assert.equal(s3.shortLabel, '等待初始位姿')
  assert.equal(s3.canAutoLocalize, true)
  assert.equal(s3.blockAutoLocalizeReason, '')

  // 数值 phase=100 优先于滞后的 phaseName
  const s100 = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ phase: 100, phaseName: 'TRACKING', detail: 'fatal error' })
  })
  assert.equal(s100.phaseCode, 100)
  assert.equal(s100.stageLabel, '定位异常 (ERROR)')
  assert.match(s100.reason, /fatal error/)
})

test('3D TRACKING 期间 health_available=false / lastMapError / alarm=lost / scoreLow 均按异常展开', () => {
  const sh = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ healthAvailable: false }),
    score: 940
  })
  assert.equal(sh.showDetail, true)
  assert.match(sh.reason, /health_available=false/)

  const se = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc({ lastMapError: 'load failed' }),
    score: 940
  })
  assert.equal(se.showDetail, true)
  assert.match(se.reason, /load failed/)

  const sl = evaluateLocalizationStatus({
    connected: true,
    localizationMode: '3d',
    localizationState: makeLoc(),
    alarm: 'lost',
    score: 940
  })
  assert.equal(sl.showDetail, true)
  assert.match(sl.reason, /定位已丢失/)
})

console.log(`总计: ${passed} 通过, 0 失败`)
