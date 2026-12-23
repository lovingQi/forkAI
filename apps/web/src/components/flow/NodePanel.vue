<template>
  <div class="node-panel" :class="{ 'is-hmi': isHmi }">
    <template v-if="node">
      <div class="head">
        <div class="head-left">
          <span class="title">{{ typeLabel(node.data.taskType) }}</span>
          <el-tag v-if="isEntry" type="success" size="small" effect="dark">起点</el-tag>
        </div>
        <span class="nid">{{ node.id }}</span>
      </div>

      <div class="node-actions">
        <el-button
          size="small"
          plain
          :disabled="disabled || isEntry"
          @click="emit('set-entry', node.id)"
        >
          设为起点
        </el-button>
        <el-button
          size="small"
          plain
          :disabled="disabled"
          title="复制节点 (Ctrl+D)"
          @click="emit('duplicate-node', node.id)"
        >
          复制
        </el-button>
        <el-button
          size="small"
          type="danger"
          plain
          :disabled="disabled"
          title="删除当前节点，并自动缝合前后连线"
          @click="emit('delete-node-stitch', node.id)"
        >
          删并缝合
        </el-button>
      </div>

      <div v-if="warnings.length" class="warn-box">
        <div class="warn-title">参数待完善（{{ warnings.length }}）</div>
        <ul>
          <li v-for="(w, idx) in warnings" :key="idx">{{ w }}</li>
        </ul>
      </div>

      <div v-if="failure" class="fail-box">
        <div class="fail-title">执行失败 · {{ failure.code }}</div>
        <div class="fail-text">{{ failure.title }}</div>
        <div v-if="failure.detail" class="fail-detail">{{ failure.detail }}</div>
        <div v-if="failure.suggestion" class="fail-advice">建议：{{ failure.suggestion }}</div>
      </div>

      <!-- 货叉升降 / 插齿伸缩 实时示教与快捷预设 -->
      <div v-if="isForkLift || isForkExtend" class="teach-box">
        <div class="teach-head">
          <span>行程 {{ activeRange.min }}–{{ activeRange.max }} mm</span>
          <span>当前 {{ liveForkValue }} mm</span>
        </div>
        <div class="teach-btns">
          <el-button size="small" type="primary" plain :disabled="disabled" @click="applyLiveFork">
            填入当前值
          </el-button>
          <el-button
            v-for="preset in forkPresets"
            :key="preset.label"
            size="small"
            :disabled="disabled"
            @click="setParam('pos', preset.value)"
          >
            {{ preset.label }}
          </el-button>
        </div>
      </div>

      <el-form label-position="top" :size="isHmi ? 'default' : 'small'" :disabled="disabled">
        <el-form-item v-for="[key, spec] in primaryEntries" :key="key">
          <template #label>
            <span class="param-label">
              <span v-if="spec.required" class="req">*</span>
              <el-tooltip placement="left" :show-after="120">
                <template #content>
                  <div class="param-tip">
                    <div class="param-tip-title">
                      {{ helpOf(key).zh }}
                      <span v-if="helpOf(key).unit">（{{ helpOf(key).unit }}）</span>
                    </div>
                    <div class="param-tip-desc">{{ helpOf(key).desc }}</div>
                  </div>
                </template>
                <span class="key-hover">{{ key }}</span>
              </el-tooltip>
              <span v-if="isHmi && helpOf(key).zh !== key" class="zh-inline">{{ helpOf(key).zh }}</span>
              <span v-if="helpOf(key).unit" class="unit-tag">{{ helpOf(key).unit }}</span>
              <el-tag v-if="spec.safety" type="warning" size="small" class="safety">安全关键</el-tag>
            </span>
          </template>

          <div v-if="helpOf(key).isPoint" class="point-row">
            <el-autocomplete
              :model-value="strValue(key)"
              :fetch-suggestions="(q: string, cb: any) => queryPoints(key, q, cb)"
              :placeholder="spec.ask || '选择或输入点位名'"
              style="flex: 1"
              @update:model-value="(v: any) => setParam(key, v)"
              @select="(item: any) => setParam(key, item.value)"
            />
            <el-button
              v-if="mapPoints.length"
              size="small"
              class="map-pick-btn"
              :disabled="disabled"
              @click="openMapPicker(key)"
            >
              地图
            </el-button>
          </div>
          <el-input-number
            v-else-if="spec.type === 'number'"
            :model-value="numValue(key)"
            :placeholder="spec.ask || ''"
            :controls="false"
            style="width: 100%"
            @update:model-value="(v: any) => setParam(key, v)"
          />
          <el-switch
            v-else-if="spec.type === 'bool'"
            :model-value="boolValue(key)"
            @update:model-value="(v: any) => setParam(key, v)"
          />
          <el-input
            v-else
            :model-value="strValue(key)"
            :placeholder="spec.ask || ''"
            @update:model-value="(v: any) => setParam(key, v)"
          />
          <div v-if="spec.ask" class="ask">提示：{{ spec.ask }}</div>
        </el-form-item>

        <!-- 高级参数折叠区 -->
        <div v-if="advancedEntries.length" class="adv-section">
          <button type="button" class="adv-toggle" @click="advOpen = !advOpen">
            <span>高级参数（{{ advancedEntries.length }}）</span>
            <span>{{ advOpen ? '收起 ▲' : '展开 ▼' }}</span>
          </button>
          <div v-show="advOpen" class="adv-body">
            <el-form-item v-for="[key, spec] in advancedEntries" :key="key">
              <template #label>
                <span class="param-label">
                  <span v-if="spec.required" class="req">*</span>
                  <el-tooltip placement="left" :show-after="120">
                    <template #content>
                      <div class="param-tip">
                        <div class="param-tip-title">
                          {{ helpOf(key).zh }}
                          <span v-if="helpOf(key).unit">（{{ helpOf(key).unit }}）</span>
                        </div>
                        <div class="param-tip-desc">{{ helpOf(key).desc }}</div>
                      </div>
                    </template>
                    <span class="key-hover">{{ key }}</span>
                  </el-tooltip>
                  <span v-if="isHmi && helpOf(key).zh !== key" class="zh-inline">{{ helpOf(key).zh }}</span>
                  <span v-if="helpOf(key).unit" class="unit-tag">{{ helpOf(key).unit }}</span>
                  <el-tag v-if="spec.safety" type="warning" size="small" class="safety">安全关键</el-tag>
                </span>
              </template>

              <el-input-number
                v-if="spec.type === 'number'"
                :model-value="numValue(key)"
                :placeholder="spec.ask || ''"
                :controls="false"
                style="width: 100%"
                @update:model-value="(v: any) => setParam(key, v)"
              />
              <el-switch
                v-else-if="spec.type === 'bool'"
                :model-value="boolValue(key)"
                @update:model-value="(v: any) => setParam(key, v)"
              />
              <el-input
                v-else
                :model-value="strValue(key)"
                :placeholder="spec.ask || ''"
                @update:model-value="(v: any) => setParam(key, v)"
              />
            </el-form-item>
          </div>
        </div>
      </el-form>
    </template>
    <el-empty v-else :description="isHmi ? '点选画布节点编辑参数' : '选中节点编辑参数（悬停英文键名看中文说明）'" :image-size="56" />

    <el-dialog v-model="mapPickerOpen" title="在地图上点击选择点位" width="700px" destroy-on-close>
      <div :class="isHmi ? 'map-dialog-hmi' : 'map-dialog-wrap'">
        <HmiMiniMap
          :selected="mapPickerKey ? strValue(mapPickerKey) : ''"
          @select="onMapPicked"
        />
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { NodeSchema, ParamSpec } from '@/api/flows'
import type { FlowFailure } from '@/utils/faults'
import { useRobotStore } from '@/stores/robot'
import HmiMiniMap from '@/hmi/components/HmiMiniMap.vue'
import { getParamHelp, NODE_TYPE_LABELS, type LimitsRange } from './flowParamMeta'

const props = defineProps<{
  themeVariant?: 'web' | 'hmi'
  node: any | null
  schemas: Record<string, NodeSchema>
  disabled: boolean
  isEntry?: boolean
  mapPoints: string[]
  liftLimits: LimitsRange
  extendLimits: LimitsRange
  warnings?: string[]
  failure?: FlowFailure | null
}>()

const isHmi = computed(() => props.themeVariant === 'hmi')

const emit = defineEmits<{
  (e: 'update-params', nodeId: string, params: Record<string, any>): void
  (e: 'set-entry', nodeId: string): void
  (e: 'duplicate-node', nodeId: string): void
  (e: 'delete-node-stitch', nodeId: string): void
}>()

const robot = useRobotStore()
const advOpen = ref(false)
const mapPickerOpen = ref(false)
const mapPickerKey = ref('')

watch(
  () => props.node?.id,
  () => {
    advOpen.value = false
  }
)

function typeLabel(t: string) {
  return NODE_TYPE_LABELS[t] || t
}

const taskType = computed(() => String(props.node?.data?.taskType || ''))
const isForkLift = computed(() => taskType.value === 'focklift')
const isForkExtend = computed(() => taskType.value === 'forkextend')
const warnings = computed(() => props.warnings || [])

const activeRange = computed(() => (isForkExtend.value ? props.extendLimits : props.liftLimits))
const liveForkValue = computed(() => {
  const raw = isForkExtend.value ? robot.forkInfo?.fork_cur_dis : robot.forkInfo?.fork_height
  const v = Number(raw)
  return Number.isFinite(v) ? Math.round(v) : 0
})

const forkPresets = computed(() => {
  const { min, max } = activeRange.value
  if (isForkExtend.value) {
    return [
      { label: '全缩 0', value: min },
      { label: `半伸 ${Math.round(max / 2)}`, value: Math.round(max / 2) },
      { label: `全伸 ${max}`, value: max }
    ]
  }
  const mid = Math.round((min + max) * 0.5)
  return [
    { label: `低 ${min}`, value: min },
    { label: `中 ${mid}`, value: mid },
    { label: `高 ${max}`, value: max }
  ]
})

function applyLiveFork() {
  const { min, max } = activeRange.value
  const clamped = Math.min(max, Math.max(min, liveForkValue.value))
  setParam('pos', clamped)
}

const paramSpecs = computed<Record<string, ParamSpec>>(() => {
  if (!props.node) return {}
  return props.schemas[taskType.value]?.params || {}
})

function helpOf(key: string) {
  return getParamHelp(taskType.value, key)
}

const primaryEntries = computed(() =>
  Object.entries(paramSpecs.value).filter(([k, spec]) => spec.required || !helpOf(k).advanced)
)
const advancedEntries = computed(() =>
  Object.entries(paramSpecs.value).filter(([k, spec]) => !spec.required && !!helpOf(k).advanced)
)

function cur(): Record<string, any> {
  return (props.node?.data?.params as Record<string, any>) || {}
}

function numValue(key: string) {
  const v = cur()[key]
  return typeof v === 'number' ? v : v === undefined || v === null || v === '' ? undefined : Number(v)
}
function boolValue(key: string) {
  return !!cur()[key]
}
function strValue(key: string) {
  const v = cur()[key]
  return v === undefined || v === null ? '' : String(v)
}

function setParam(key: string, value: any) {
  if (!props.node) return
  const next = { ...cur() }
  const spec = paramSpecs.value[key]
  if (!spec?.required && (value === null || value === undefined || value === '')) {
    delete next[key]
  } else {
    next[key] = value
  }
  emit('update-params', props.node.id, next)
}

function queryPoints(key: string, query: string, cb: (list: { value: string }[]) => void) {
  const q = (query || '').trim().toLowerCase()
  const base = taskType.value === 'charge' && key === 'goal'
    ? ['auto', ...props.mapPoints]
    : props.mapPoints
  const filtered = q ? base.filter((p) => p.toLowerCase().includes(q)) : base
  cb(filtered.map((value) => ({ value })))
}

function openMapPicker(key: string) {
  mapPickerKey.value = key
  mapPickerOpen.value = true
}

function onMapPicked(pointName: string) {
  if (mapPickerKey.value && pointName) {
    setParam(mapPickerKey.value, pointName)
  }
  mapPickerOpen.value = false
}
</script>

<style scoped>
.node-panel {
  padding: 10px;
  font-size: 12px;
  color: #e8f5e1;
  background: transparent;
}
.head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}
.head-left {
  display: flex;
  align-items: center;
  gap: 6px;
}
.title {
  font-weight: 700;
  font-size: 14px;
}
.nid {
  color: #7f8f84;
  font-size: 11px;
  font-family: Consolas, monospace;
}
.node-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.node-actions .el-button {
  margin-left: 0 !important;
}
.warn-box {
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid rgba(245, 158, 11, 0.45);
  color: #fde68a;
  padding: 6px 8px;
  margin-bottom: 10px;
  font-size: 11px;
}
.warn-title {
  font-weight: 700;
  margin-bottom: 4px;
}
.warn-box ul {
  margin: 0;
  padding-left: 16px;
}
.fail-box {
  background: rgba(239, 68, 68, 0.14);
  border: 1px solid rgba(239, 68, 68, 0.5);
  color: #fecaca;
  padding: 6px 8px;
  margin-bottom: 10px;
  font-size: 11px;
}
.fail-title {
  font-weight: 700;
  color: #fca5a5;
}
.fail-detail,
.fail-advice {
  margin-top: 3px;
  color: #fee2e2;
}
.teach-box {
  background: rgba(182, 255, 59, 0.06);
  border: 1px solid rgba(182, 255, 59, 0.24);
  padding: 8px;
  margin-bottom: 10px;
}
.teach-head {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: #b6ff3b;
  font-family: Consolas, monospace;
  margin-bottom: 6px;
}
.teach-btns {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.teach-btns .el-button {
  margin-left: 0 !important;
}
.param-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.key-hover {
  font-family: Consolas, monospace;
  border-bottom: 1px dashed rgba(182, 255, 59, 0.55);
  cursor: help;
  padding-bottom: 1px;
}
.unit-tag {
  font-size: 10px;
  color: #8ea396;
  font-family: Consolas, monospace;
}
.param-tip {
  max-width: 240px;
  line-height: 1.45;
}
.param-tip-title {
  font-weight: 700;
  margin-bottom: 2px;
}
.param-tip-desc {
  opacity: 0.9;
}
.req {
  color: #ef4444;
  margin-right: 1px;
}
.safety {
  margin-left: 4px;
}
.ask {
  color: #7f8f84;
  font-size: 11px;
  margin-top: 2px;
}
.point-row {
  display: flex;
  gap: 6px;
  width: 100%;
}
.map-pick-btn {
  flex-shrink: 0;
}
.adv-section {
  margin-top: 8px;
  border-top: 1px solid rgba(182, 255, 59, 0.16);
  padding-top: 8px;
}
.adv-toggle {
  width: 100%;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(182, 255, 59, 0.2);
  color: #a9bdb0;
  font-size: 11px;
  padding: 5px 8px;
  cursor: pointer;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.adv-body {
  margin-top: 8px;
}
.map-dialog-wrap {
  --hmi-surface-1: #0b110d;
  --hmi-surface-2: #111a14;
  --hmi-line: rgba(182, 255, 59, 0.22);
  --hmi-text: #e8f5e1;
  --hmi-text-2: #b9cbbd;
  --hmi-muted: #7f8f84;
  --hmi-accent: #b6ff3b;
  --hmi-accent-soft: rgba(182, 255, 59, 0.14);
  --hmi-accent-border: rgba(182, 255, 59, 0.45);
  --hmi-ok: #7ee787;
  --hmi-warn: #f59e0b;
}
.zh-inline {
  font-size: 12px;
  font-weight: 600;
  color: var(--hmi-text-2);
}

/* 车载屏 HMI 主题适配 */
.node-panel.is-hmi {
  padding: 12px;
  font-size: 13px;
  color: var(--hmi-text);
}
.node-panel.is-hmi .title {
  font-size: 16px;
  color: var(--hmi-text);
}
.node-panel.is-hmi .nid {
  color: var(--hmi-muted);
}
.node-panel.is-hmi .warn-box {
  border-radius: 10px;
  background: var(--hmi-warn-soft);
  border: 1px solid var(--hmi-warn);
  color: var(--hmi-warn);
  font-size: 12px;
  padding: 8px 10px;
}
.node-panel.is-hmi .fail-box {
  border-radius: 10px;
  background: var(--hmi-danger-soft);
  border: 1px solid var(--hmi-danger);
  color: var(--hmi-danger);
  font-size: 12px;
  padding: 8px 10px;
}
.node-panel.is-hmi .fail-title,
.node-panel.is-hmi .fail-detail,
.node-panel.is-hmi .fail-advice {
  color: var(--hmi-danger);
}
.node-panel.is-hmi .teach-box {
  border-radius: 10px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  padding: 9px;
}
.node-panel.is-hmi .teach-head {
  color: var(--hmi-accent);
  font-size: 12px;
  font-weight: 700;
}
.node-panel.is-hmi .key-hover {
  border-bottom-color: var(--hmi-accent-border);
  color: var(--hmi-text);
}
.node-panel.is-hmi .unit-tag,
.node-panel.is-hmi .ask {
  color: var(--hmi-muted);
}
.node-panel.is-hmi .adv-section {
  border-top-color: var(--hmi-line);
}
.node-panel.is-hmi .adv-toggle {
  border-radius: 8px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
  font-size: 12px;
  padding: 7px 10px;
}
</style>
