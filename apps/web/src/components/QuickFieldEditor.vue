<template>
  <div class="quick-editor">
    <div v-for="group in visibleGroups" :key="group.id" class="group-card">
      <div class="group-head">
        <div class="group-title">
          <strong>{{ group.title }}</strong>
          <span class="tag" :class="group.effect === 'immediate' ? 'immediate' : 'restart'">
            {{ group.effect === 'immediate' ? '实时生效' : '需重启 urobot' }}
          </span>
          <span v-if="group.source === 'file' && group.file" class="file-link" @click="emit('openFile', group.file)">
            查看原始 JSON ↗
          </span>
        </div>
        <span v-if="!group.available" class="unavail">当前环境未找到该配置源</span>
      </div>

      <div v-if="group.available && group.fields.length" class="rows">
        <div
          v-for="field in group.fields"
          :key="field.id"
          class="row"
          :class="{ changed: isChanged(field), located: isLocated(field) }"
          :data-field-id="field.id"
          @focusin="onFocus(field)"
          @click="onFocus(field)"
        >
          <div class="label">
            <div class="title-line">
              <strong>{{ field.name_zh || field.key }}</strong>
              <code class="raw-key">{{ field.key }}</code>
              <span v-if="field.unit" class="unit">{{ field.unit }}</span>
            </div>
            <span class="desc">
              {{ field.desc_zh || '' }}
              <template v-if="field.ranges && field.ranges.length >= 2">
                （范围 {{ field.ranges[0] }} ~ {{ field.ranges[1] }}{{ field.unit ? ' ' + field.unit : '' }}）
              </template>
            </span>
          </div>
          <div class="field">
            <el-switch
              v-if="field.type === 'bool'"
              :model-value="!!draft[field.id]"
              :disabled="!canEdit(field)"
              @change="setVal(field.id, $event)"
            />
            <el-input-number
              v-else-if="field.type === 'int' || field.type === 'double'"
              :model-value="draft[field.id]"
              :disabled="!canEdit(field)"
              :min="rangeOf(field)[0]"
              :max="rangeOf(field)[1]"
              :step="field.type === 'int' ? 1 : 0.01"
              controls-position="right"
              @change="setVal(field.id, $event)"
            />
            <el-input
              v-else
              :model-value="String(draft[field.id] ?? '')"
              :disabled="!canEdit(field)"
              @input="setVal(field.id, $event)"
            />
            <el-button
              v-if="editing && isChanged(field)"
              link
              size="small"
              type="warning"
              @click.stop="draft[field.id] = field.default"
            >
              撤销
            </el-button>
          </div>
        </div>
      </div>
      <div v-else-if="group.available" class="empty">无匹配参数项</div>
    </div>

    <div v-if="editing" class="footer-bar">
      <div class="footer-info">
        <span v-if="diffRows.length" class="changed-badge">待保存 {{ diffRows.length }} 项改动</span>
        <span v-else class="muted">在上方修改参数后点击保存</span>
      </div>
      <div class="footer-actions">
        <el-button v-if="diffRows.length" size="small" @click="resetAll">还原全部</el-button>
        <el-button type="primary" :disabled="!diffRows.length" @click="dialog = true">保存</el-button>
      </div>
    </div>

    <el-dialog v-model="dialog" title="确认参数改动" width="min(680px, 92vw)">
      <el-alert
        v-if="hasRestartItem"
        type="warning"
        :closable="false"
        show-icon
        title="本次包含文件级或需重启生效的参数，保存后请重启 urobot.service 使车端加载新配置。"
        style="margin-bottom: 12px"
      />
      <el-table :data="diffRows" size="small" max-height="360">
        <el-table-column prop="target" label="目标" width="160" show-overflow-tooltip />
        <el-table-column prop="name" label="参数" min-width="150" show-overflow-tooltip />
        <el-table-column prop="from" label="原值" width="95" />
        <el-table-column prop="to" label="新值" width="95" />
        <el-table-column label="生效" width="84">
          <template #default="{ row }">
            <span class="tag" :class="row.effect === 'immediate' ? 'immediate' : 'restart'">
              {{ row.effect === 'immediate' ? '实时' : '需重启' }}
            </span>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="confirmSave">确认保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import type { QuickField, QuickGroup } from '@/api/console'

export type QuickSubmitPayload = {
  runtime: Record<string, Record<string, any>>
  files: Record<string, { patches: Record<string, any>; expectedSha256?: string }>
}

const props = defineProps<{
  groups: QuickGroup[]
  editing: boolean
  saving?: boolean
  filter?: string
  onlyChanged?: boolean
  highlightKey?: string
}>()

const emit = defineEmits<{
  submit: [payload: QuickSubmitPayload]
  draft: [payload: { runtime: Record<string, Record<string, any>>; files: Record<string, Record<string, any>> }]
  focus: [focus: { section: string; key: string }]
  openFile: [path: string]
}>()

const draft = reactive<Record<string, any>>({})
const dialog = ref(false)

const allFields = computed(() => props.groups.flatMap((g) => g.fields || []))

watch(
  () => props.groups,
  (groups) => {
    const validIds = new Set<string>()
    for (const g of groups || []) {
      for (const f of g.fields || []) {
        validIds.add(f.id)
        draft[f.id] = f.default
      }
    }
    for (const k of Object.keys(draft)) {
      if (!validIds.has(k)) delete draft[k]
    }
  },
  { immediate: true, deep: true }
)

function same(a: any, b: any) {
  return a === b || (typeof a === 'number' && typeof b === 'number' && a === b)
}

function canEdit(field: QuickField) {
  return props.editing && !!field.editable
}

function setVal(id: string, val: any) {
  draft[id] = val
}

function isChanged(field: QuickField) {
  return !!field.editable && !same(draft[field.id], field.default)
}

function isLocated(field: QuickField) {
  if (!props.highlightKey) return false
  return field.id === props.highlightKey || field.key === props.highlightKey
}

watch(
  () => props.highlightKey,
  async (val) => {
    if (!val) return
    await nextTick()
    const el = document.querySelector(`[data-field-id="${CSS.escape(val)}"]`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  },
  { immediate: true }
)

function rangeOf(field: QuickField): [number | undefined, number | undefined] {
  const r = field.ranges || []
  if (r.length >= 2) return [Number(r[0]), Number(r[1])]
  return [undefined, undefined]
}

function resetAll() {
  for (const f of allFields.value) {
    draft[f.id] = f.default
  }
}

function onFocus(field: QuickField) {
  if (field.source === 'runtime' && field.section) {
    emit('focus', { section: field.section, key: field.key })
  } else if (field.file === 'jarvis/sensors/lasers.json' || field.file === 'jarvis/sensors/lidars.json') {
    emit('focus', { section: 'laser', key: field.key })
  }
}

const visibleGroups = computed(() => {
  const kw = (props.filter || '').trim().toLowerCase()
  return (props.groups || [])
    .map((g) => {
      const fields = (g.fields || []).filter((f) => {
        if (props.onlyChanged && !isChanged(f)) return false
        if (!kw) return true
        const hay = `${f.name_zh} ${f.key} ${f.desc_zh || ''} ${g.title} ${g.file || ''} ${g.section || ''}`.toLowerCase()
        return hay.includes(kw)
      })
      return { ...g, fields }
    })
    .filter((g) => {
      if (!kw && !props.onlyChanged) return true
      return g.fields.length > 0
    })
})

const diffRows = computed(() => {
  const rows: {
    id: string
    source: 'runtime' | 'file'
    target: string
    section?: string
    file?: string
    sha256?: string
    key: string
    name: string
    from: any
    to: any
    effect: string
  }[] = []
  for (const g of props.groups || []) {
    for (const f of g.fields || []) {
      if (!isChanged(f)) continue
      rows.push({
        id: f.id,
        source: f.source,
        target: f.source === 'runtime' ? String(f.section || '') : String(f.file || ''),
        section: f.section,
        file: f.file,
        sha256: g.sha256,
        key: f.source === 'file' ? String(f.path || f.key) : f.key,
        name: f.name_zh || f.key,
        from: f.default,
        to: draft[f.id],
        effect: f.effect
      })
    }
  }
  return rows
})

const hasRestartItem = computed(() => diffRows.value.some((r) => r.effect !== 'immediate'))

watch(diffRows, (rows) => {
  const runtime: Record<string, Record<string, any>> = {}
  const files: Record<string, Record<string, any>> = {}
  for (const r of rows) {
    if (r.source === 'runtime' && r.section) {
      if (!runtime[r.section]) runtime[r.section] = {}
      runtime[r.section][r.key] = r.to
    } else if (r.source === 'file' && r.file) {
      if (!files[r.file]) files[r.file] = {}
      files[r.file][r.key] = r.to
    }
  }
  emit('draft', { runtime, files })
})

function confirmSave() {
  const runtime: Record<string, Record<string, any>> = {}
  const files: Record<string, { patches: Record<string, any>; expectedSha256?: string }> = {}
  for (const r of diffRows.value) {
    if (r.source === 'runtime' && r.section) {
      if (!runtime[r.section]) runtime[r.section] = {}
      runtime[r.section][r.key] = r.to
    } else if (r.source === 'file' && r.file) {
      if (!files[r.file]) files[r.file] = { patches: {}, expectedSha256: r.sha256 }
      files[r.file].patches[r.key] = r.to
    }
  }
  dialog.value = false
  emit('submit', { runtime, files })
}
</script>

<style scoped>
.quick-editor {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.group-card {
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid rgba(182, 255, 59, 0.14);
  border-radius: 8px;
  padding: 12px;
}
.group-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  padding-bottom: 8px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.07);
}
.group-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
}
.file-link {
  font-size: 12px;
  color: #38bdf8;
  cursor: pointer;
}
.file-link:hover {
  text-decoration: underline;
}
.unavail {
  font-size: 12px;
  color: #f59e0b;
}
.rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.row {
  display: grid;
  grid-template-columns: minmax(190px, 1fr) minmax(170px, 230px);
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
  border-color: rgba(182, 255, 59, 0.42);
  background: rgba(182, 255, 59, 0.06);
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
  font-size: 13px;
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
.desc {
  font-size: 12px;
  color: var(--hud-muted, #8b9a90);
}
.field {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}
.tag {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
}
.tag.immediate {
  background: rgba(34, 197, 94, 0.16);
  color: #4ade80;
}
.tag.restart {
  background: rgba(245, 158, 11, 0.16);
  color: #fbbf24;
}
.empty {
  font-size: 12px;
  color: var(--hud-muted, #7f8f84);
  padding: 8px 0;
}
.footer-bar {
  position: sticky;
  bottom: 0;
  z-index: 4;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  background: rgba(12, 18, 14, 0.94);
  border: 1px solid rgba(182, 255, 59, 0.28);
  border-radius: 8px;
  backdrop-filter: blur(6px);
}
.changed-badge {
  color: #b6ff3b;
  font-size: 13px;
  font-weight: 600;
}
.muted {
  color: var(--hud-muted, #7f8f84);
  font-size: 12px;
}
.footer-actions {
  display: flex;
  gap: 8px;
}
</style>
