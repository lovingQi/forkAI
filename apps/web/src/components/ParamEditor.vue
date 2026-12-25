<template>
  <div class="param-editor">
    <div
      v-for="(meta, key) in visibleItems"
      :key="key"
      class="row"
      :class="{ changed: isChanged(String(key), meta), located: isLocated(String(key)) }"
      :data-param-key="`${section}:${String(key)}`"
      @focusin="emit('focus', String(key))"
      @click="emit('focus', String(key))"
    >
      <div class="label">
        <div class="title-line">
          <strong>{{ meta.name_zh || key }}</strong>
          <code class="raw-key">{{ key }}</code>
          <span v-if="meta.unit" class="unit">{{ meta.unit }}</span>
          <span v-if="meta.effect === 'immediate'" class="eff immediate">实时</span>
          <span v-else-if="meta.effect" class="eff restart">需重启</span>
        </div>
        <span class="desc">
          {{ meta.desc_zh || meta.desc || '' }}
          <template v-if="meta.ranges && meta.ranges.length >= 2">
            （范围 {{ meta.ranges[0] }} ~ {{ meta.ranges[1] }}{{ meta.unit ? ' ' + meta.unit : '' }}）
          </template>
        </span>
      </div>
      <div class="field">
        <el-switch
          v-if="meta.type === 'bool'"
          :model-value="!!draft[key]"
          :disabled="!canEdit(meta)"
          @change="onBool(key, $event)"
        />
        <el-input-number
          v-else-if="meta.type === 'int' || meta.type === 'double'"
          :model-value="draft[key]"
          :disabled="!canEdit(meta)"
          :min="range(meta)[0]"
          :max="range(meta)[1]"
          :step="meta.type === 'int' ? 1 : 0.01"
          controls-position="right"
          @change="onNumber(key, $event)"
        />
        <el-input v-else :model-value="String(draft[key] ?? '')" :disabled="!canEdit(meta)" @input="onText(key, $event)" />
        <el-button
          v-if="editing && isChanged(String(key), meta)"
          link
          size="small"
          type="warning"
          @click.stop="resetOne(String(key), meta)"
        >
          撤销
        </el-button>
      </div>
    </div>

    <div v-if="editing" class="actions">
      <span v-if="diff.length" class="diff-count">本段已修改 {{ diff.length }} 项</span>
      <el-button v-if="diff.length" size="small" @click="resetAll">还原</el-button>
      <el-button type="primary" :disabled="!diff.length" @click="dialog = true">保存</el-button>
    </div>

    <el-dialog v-model="dialog" title="确认参数改动" width="min(620px, 92vw)">
      <el-alert
        v-if="hasRestartEffect"
        type="warning"
        :closable="false"
        show-icon
        title="保存后需重启 urobot.service 才会完全生效"
        style="margin-bottom: 12px"
      />
      <el-table :data="diff" size="small">
        <el-table-column prop="section" label="段" width="110" />
        <el-table-column prop="name" label="参数" />
        <el-table-column prop="from" label="原值" width="110" />
        <el-table-column prop="to" label="新值" width="110" />
      </el-table>
      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" @click="confirm">确认保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, reactive, watch, ref } from 'vue'
import type { ParamItem } from '@/api/console'

const props = defineProps<{
  section: string
  items: Record<string, ParamItem>
  editing: boolean
  filter?: string
  onlyChanged?: boolean
  highlightKey?: string
}>()
const emit = defineEmits<{
  submit: [changes: Record<string, any>]
  draft: [changes: Record<string, any>]
  focus: [key: string]
}>()
const draft = reactive<Record<string, any>>({})
const dialog = ref(false)

watch(
  () => props.items,
  (items) => {
    for (const k of Object.keys(draft)) {
      if (!(k in (items || {}))) delete draft[k]
    }
    for (const [key, meta] of Object.entries(items || {})) draft[key] = meta.default
  },
  { immediate: true, deep: true }
)

function canEdit(meta: ParamItem) {
  return props.editing && !!meta.editable
}
function setDraft(key: string | number, value: unknown) {
  draft[String(key)] = value
}
function onBool(key: string | number, value: unknown) {
  setDraft(key, value)
}
function onNumber(key: string | number, value: unknown) {
  setDraft(key, value)
}
function onText(key: string | number, value: unknown) {
  setDraft(key, value)
}
function range(meta: ParamItem): [number | undefined, number | undefined] {
  const r = meta.ranges || []
  if (r.length >= 2) return [Number(r[0]), Number(r[1])]
  return [undefined, undefined]
}
function same(a: any, b: any) {
  return a === b || (typeof a === 'number' && typeof b === 'number' && a === b)
}
function isChanged(key: string, meta: ParamItem) {
  return !!meta.editable && !same(draft[key], meta.default)
}
function isLocated(key: string) {
  return !!props.highlightKey && key === props.highlightKey
}
watch(
  () => [props.section, props.highlightKey] as const,
  async ([, key]) => {
    if (!key) return
    await nextTick()
    const el = document.querySelector(`[data-param-key="${CSS.escape(`${props.section}:${key}`)}"]`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  },
  { immediate: true }
)
function resetOne(key: string, meta: ParamItem) {
  draft[key] = meta.default
}
function resetAll() {
  for (const [key, meta] of Object.entries(props.items || {})) {
    draft[key] = meta.default
  }
}

const visibleItems = computed(() => {
  const kw = (props.filter || '').trim().toLowerCase()
  const out: Record<string, ParamItem> = {}
  for (const [key, meta] of Object.entries(props.items || {})) {
    if (props.onlyChanged && !isChanged(key, meta)) continue
    if (kw) {
      const hay = `${key} ${meta.name_zh || ''} ${meta.desc_zh || ''} ${meta.desc || ''}`.toLowerCase()
      if (!hay.includes(kw)) continue
    }
    out[key] = meta
  }
  return out
})

const diff = computed(() => {
  const rows: { section: string; key: string; name: string; from: any; to: any; effect?: string }[] = []
  for (const [key, meta] of Object.entries(props.items || {})) {
    if (!meta.editable) continue
    if (same(draft[key], meta.default)) continue
    rows.push({
      section: props.section,
      key,
      name: meta.name_zh || key,
      from: meta.default,
      to: draft[key],
      effect: meta.effect
    })
  }
  return rows
})

const hasRestartEffect = computed(() => diff.value.some((r) => r.effect !== 'immediate'))

watch(diff, (rows) => {
  const changes: Record<string, any> = {}
  for (const row of rows) changes[row.key] = row.to
  emit('draft', changes)
})

function confirm() {
  const changes: Record<string, any> = {}
  for (const row of diff.value) changes[row.key] = row.to
  dialog.value = false
  emit('submit', changes)
}
</script>

<style scoped>
.param-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.row {
  display: grid;
  grid-template-columns: minmax(200px, 1fr) minmax(170px, 240px);
  gap: 12px;
  align-items: center;
  padding: 6px 8px;
  border-radius: 6px;
  border: 1px solid transparent;
}
.row:hover {
  background: rgba(255, 255, 255, 0.03);
}
.row.changed {
  border-color: rgba(182, 255, 59, 0.4);
  background: rgba(182, 255, 59, 0.05);
}
.row.located {
  border-color: #38bdf8;
  background: rgba(56, 189, 248, 0.14);
  box-shadow: 0 0 0 1px rgba(56, 189, 248, 0.35);
}
.label {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.title-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.raw-key {
  font-size: 11px;
  color: #94a3b8;
  background: rgba(255, 255, 255, 0.06);
  padding: 1px 5px;
  border-radius: 3px;
}
.unit {
  font-size: 11px;
  color: #38bdf8;
}
.eff {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
}
.eff.immediate {
  background: rgba(34, 197, 94, 0.16);
  color: #4ade80;
}
.eff.restart {
  background: rgba(245, 158, 11, 0.16);
  color: #fbbf24;
}
.desc {
  color: var(--hud-muted, #7f8f84);
  font-size: 12px;
  line-height: 1.35;
}
.field {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}
.actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 6px;
}
.diff-count {
  font-size: 12px;
  color: #b6ff3b;
}
</style>
