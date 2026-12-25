<template>
  <div class="explorer">
    <aside class="tree-pane">
      <div class="tree-head">
        <el-input v-model="keyword" size="small" clearable placeholder="搜索文件名、路径或运行段..." />
        <el-segmented v-model="treeMode" size="small" :options="treeOptions" />
      </div>

      <div v-if="treeMode === 'runtime'" class="runtime-list">
        <div
          v-for="sec in filteredRuntimeSections"
          :key="sec"
          class="tree-item"
          :class="{ active: selectedRuntime === sec }"
          @click="selectRuntime(sec)"
        >
          <span class="item-name">{{ sectionMeta?.[sec]?.title || sec }}</span>
          <span class="item-sub">
            <code>{{ sec }}</code>
            <span>{{ Object.keys(sections[sec]?.items || {}).length }} 项</span>
          </span>
        </div>
      </div>

      <div v-else class="file-tree-wrap">
        <div v-if="!treeAvailable" class="tree-empty">
          车端参数目录不可用（{{ treeRoot }}）。开发机可设置环境变量 <code>FORKAI_JARVIS_PARAMS_DIR</code> 指向本地样本目录。
        </div>
        <template v-else>
          <div v-for="node in currentFlatNodes" :key="node.path" class="tree-row" :style="{ paddingLeft: `${node.depth * 14 + 8}px` }">
            <div v-if="node.type === 'dir'" class="dir-label">
              <span>📁 {{ node.name }}</span>
              <span v-if="node.legacy" class="badge legacy">旧布局</span>
            </div>
            <div
              v-else
              class="file-item"
              :class="{ active: selectedFilePath === node.path }"
              @click="openFile(node.path)"
            >
              <span class="file-name" :title="node.path">{{ node.name }}</span>
              <span class="badges">
                <span v-if="node.whitelist" class="badge white">白名单</span>
                <span v-else class="badge ro">只读</span>
                <span v-if="node.highRisk" class="badge risk">高危</span>
                <span v-if="node.activeRef" class="badge active-ref">活跃</span>
                <span v-else-if="node.legacy" class="badge legacy">旧布局</span>
              </span>
            </div>
          </div>
          <div v-if="!currentFlatNodes.length" class="tree-empty">无匹配配置文件</div>
        </template>
      </div>
    </aside>

    <section class="detail-pane">
      <!-- jarvis-g 原始运行段视图 -->
      <template v-if="treeMode === 'runtime'">
        <div v-if="selectedRuntime && sections[selectedRuntime]" class="runtime-detail">
          <div class="detail-head">
            <div>
              <h3>{{ sectionMeta?.[selectedRuntime]?.title || selectedRuntime }}</h3>
              <p class="sub">
                段名：<code>{{ selectedRuntime }}</code>
                · 共 {{ Object.keys(sections[selectedRuntime].items).length }} 项
                · {{ sections[selectedRuntime].editable ? '可编辑段' : '只读段（如需调整请编辑对应磁盘 JSON）' }}
              </p>
            </div>
          </div>
          <ParamEditor
            :section="selectedRuntime"
            :items="sections[selectedRuntime].items"
            :editing="editing && canWrite && sections[selectedRuntime].editable"
            @submit="(c) => emit('saveRuntime', selectedRuntime, c)"
          />
        </div>
        <div v-else class="placeholder">从左侧选择一个 jarvis-g 运行段查看全部原始参数</div>
      </template>

      <!-- 车端参数文件查看/JSON 编辑视图 -->
      <template v-else>
        <div v-if="loadingFile" class="placeholder">正在读取配置文件...</div>
        <div v-else-if="!fileDetail" class="placeholder">
          从左侧目录树选择 <code>jarvis/</code> 或 <code>params/</code> 下的配置文件进行查看或 JSON 编辑
        </div>
        <div v-else class="file-detail">
          <div class="detail-head">
            <div class="meta-col">
              <div class="meta-title">
                <h3>{{ fileDetail.label }}</h3>
                <span v-if="fileDetail.whitelist" class="badge white">白名单可编辑</span>
                <span v-else class="badge ro">非白名单（默认只读）</span>
                <span v-if="fileDetail.highRisk" class="badge risk">高危配置</span>
                <span class="badge restart">需重启 urobot.service</span>
              </div>
              <p class="sub">
                <code>{{ fileDetail.path }}</code>
                · {{ (fileDetail.size / 1024).toFixed(1) }} KB
                · SHA {{ fileDetail.sha256.slice(0, 8) }}
                <template v-if="fileDetail.referencedBy.length">
                  · 引用源：{{ fileDetail.referencedBy.join(', ') }}
                </template>
              </p>
              <p v-if="fileDetail.desc" class="desc">{{ fileDetail.desc }}</p>
            </div>

            <div class="head-actions">
              <el-segmented v-model="viewKind" size="small" :options="viewKindOptions" />
              <el-button size="small" @click="reloadCurrent">刷新</el-button>
            </div>
          </div>

          <div v-if="!fileDetail.whitelist && fileDetail.advancedWritable" class="unlock-bar">
            <span>该文件不在核心白名单内，默认只读保护。</span>
            <el-switch
              v-model="unlockAdvanced"
              :disabled="!canWrite"
              active-text="已解锁高级编辑"
              inactive-text="只读锁定"
              @change="onToggleUnlock"
            />
          </div>

          <el-alert
            v-if="jsonSyntaxError"
            type="error"
            :closable="false"
            show-icon
            :title="`JSON 语法错误：${jsonSyntaxError}`"
          />

          <!-- 结构化键值预览 -->
          <div v-if="viewKind === 'structured'" class="structured-box">
            <template v-if="fileDetail.isJson && fileDetail.parsed !== null">
              <div v-for="entry in flatJsonEntries" :key="entry.path" class="kv-row">
                <code class="kv-key">{{ entry.path }}</code>
                <span class="kv-val" :class="entry.type">{{ entry.display }}</span>
              </div>
            </template>
            <pre v-else class="raw-pre">{{ fileDetail.content }}</pre>
          </div>

          <!-- JSON 源码编辑器 -->
          <div v-else class="editor-box">
            <div class="editor-toolbar">
              <div class="left-tools">
                <el-button size="small" :disabled="!fileEditable || !fileDetail.isJson" @click="formatJson">格式化 JSON</el-button>
                <el-button size="small" :disabled="!isDirty" @click="resetDraft">还原修改</el-button>
                <span v-if="isDirty" class="dirty-tag">已修改（未保存）</span>
                <span v-else-if="!canWrite" class="muted">获取现场锁并开启编辑后可保存</span>
                <span v-else-if="!fileEditable" class="muted">当前文件为只读状态</span>
              </div>
              <el-button
                type="primary"
                size="small"
                :disabled="!fileEditable || !isDirty || !!jsonSyntaxError"
                @click="openSaveConfirm"
              >
                查看差异并保存
              </el-button>
            </div>
            <textarea
              v-model="editorText"
              class="json-textarea"
              :readonly="!fileEditable"
              spellcheck="false"
              data-testid="json-file-editor"
            />
          </div>
        </div>
      </template>
    </section>

    <el-dialog v-model="confirmDialog" title="确认保存配置文件" width="720px">
      <el-alert
        v-if="fileDetail?.highRisk"
        type="error"
        :closable="false"
        show-icon
        title="高危配置文件提醒：修改错误可能导致车端 ROS 节点或底盘无法启动。保存前会自动生成快照备份，可随时一键恢复。"
        style="margin-bottom: 10px"
      />
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="文件修改保存后需重启 urobot.service 才会生效。"
        style="margin-bottom: 10px"
      />
      <p class="diff-summary">目标文件：<code>{{ fileDetail?.path }}</code>（变更 {{ diffLines.length }} 处）</p>
      <div class="diff-view">
        <div v-for="(line, idx) in diffLines" :key="idx" class="diff-line" :class="line.kind">
          <span class="sign">{{ line.kind === 'add' ? '+' : line.kind === 'del' ? '-' : ' ' }}</span>
          <span class="txt">{{ line.text }}</span>
        </div>
        <div v-if="!diffLines.length" class="muted">格式化差异（语义无变化）</div>
      </div>
      <template #footer>
        <el-button @click="confirmDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingFile" @click="doSaveFile">确认写入文件</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ParamEditor from '@/components/ParamEditor.vue'
import {
  consoleErrorMessage,
  getParamFileContent,
  getParamFileTree,
  saveParamFile,
  type ParamFileDetail,
  type ParamFileNode,
  type ParamSection,
  type ParamSectionMeta,
  type PendingRestartState
} from '@/api/console'

const props = defineProps<{
  sections: Record<string, ParamSection>
  sectionMeta?: Record<string, ParamSectionMeta>
  editing: boolean
  canWrite: boolean
  initialFilePath?: string
}>()

const emit = defineEmits<{
  fileSaved: [payload: { path: string; pendingRestart?: PendingRestartState }]
  saveRuntime: [section: string, changes: Record<string, any>]
}>()

const keyword = ref('')
const treeMode = ref<'ros' | 'business' | 'runtime'>('ros')
const treeOptions = [
  { label: 'ROS (jarvis/)', value: 'ros' },
  { label: '业务/设备', value: 'business' },
  { label: '运行段(48)', value: 'runtime' }
]
const viewKind = ref<'structured' | 'json'>('json')
const viewKindOptions = [
  { label: 'JSON 源码', value: 'json' },
  { label: '结构化只读', value: 'structured' }
]

const treeAvailable = ref(false)
const treeRoot = ref('/usr/local/urobot/params')
const rosTree = ref<ParamFileNode[]>([])
const businessTree = ref<ParamFileNode[]>([])
const selectedFilePath = ref('')
const selectedRuntime = ref('')
const fileDetail = ref<ParamFileDetail | null>(null)
const loadingFile = ref(false)
const editorText = ref('')
const unlockAdvanced = ref(false)
const confirmDialog = ref(false)
const savingFile = ref(false)

type FlatNode = ParamFileNode & { depth: number }

function flattenNodes(nodes: ParamFileNode[], depth = 0, kw = ''): FlatNode[] {
  const out: FlatNode[] = []
  for (const n of nodes || []) {
    if (n.type === 'dir') {
      const children = flattenNodes(n.children || [], depth + 1, kw)
      if (!kw || children.length > 0 || n.name.toLowerCase().includes(kw)) {
        out.push({ ...n, depth })
        out.push(...children)
      }
    } else {
      const hay = `${n.name} ${n.path} ${n.label || ''} ${n.desc || ''}`.toLowerCase()
      if (!kw || hay.includes(kw)) {
        out.push({ ...n, depth })
      }
    }
  }
  return out
}

const currentFlatNodes = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const src = treeMode.value === 'ros' ? rosTree.value : businessTree.value
  return flattenNodes(src, 0, kw)
})

const filteredRuntimeSections = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return Object.keys(props.sections || {})
    .sort()
    .filter((sec) => {
      if (!kw) return true
      const title = props.sectionMeta?.[sec]?.title || ''
      return `${sec} ${title}`.toLowerCase().includes(kw)
    })
})

const fileEditable = computed(() => {
  if (!fileDetail.value || !props.canWrite || !props.editing) return false
  if (!fileDetail.value.isJson) return false
  if (fileDetail.value.whitelist) return true
  return unlockAdvanced.value && fileDetail.value.advancedWritable
})

const isDirty = computed(() => {
  if (!fileDetail.value) return false
  return editorText.value !== fileDetail.value.content
})

const jsonSyntaxError = computed(() => {
  if (!fileDetail.value?.isJson) return ''
  try {
    JSON.parse(editorText.value)
    return ''
  } catch (e: any) {
    return e?.message || 'JSON 格式非法'
  }
})

const flatJsonEntries = computed(() => {
  const out: { path: string; display: string; type: string }[] = []
  const parsed = fileDetail.value?.parsed
  if (parsed === null || parsed === undefined) return out
  const walk = (obj: any, prefix: string) => {
    if (out.length >= 600) return
    if (obj === null || typeof obj !== 'object') {
      out.push({ path: prefix || '(root)', display: JSON.stringify(obj), type: typeof obj })
      return
    }
    if (Array.isArray(obj)) {
      out.push({ path: prefix || '(root)', display: JSON.stringify(obj), type: 'array' })
      return
    }
    for (const [k, v] of Object.entries(obj)) {
      const next = prefix ? `${prefix}.${k}` : k
      if (v !== null && typeof v === 'object' && !Array.isArray(v)) {
        walk(v, next)
      } else {
        out.push({
          path: next,
          display: typeof v === 'string' ? v : JSON.stringify(v),
          type: Array.isArray(v) ? 'array' : typeof v
        })
      }
    }
  }
  walk(parsed, '')
  return out
})

const diffLines = computed(() => {
  if (!fileDetail.value) return []
  let beforeStr = fileDetail.value.content
  let afterStr = editorText.value
  try {
    beforeStr = JSON.stringify(JSON.parse(beforeStr), null, 2)
    afterStr = JSON.stringify(JSON.parse(afterStr), null, 2)
  } catch {
    // fallback raw lines
  }
  const a = beforeStr.split('\n')
  const b = afterStr.split('\n')
  const rows: { kind: 'add' | 'del'; text: string }[] = []
  const maxLen = Math.max(a.length, b.length)
  for (let i = 0; i < maxLen; i += 1) {
    if (a[i] !== b[i]) {
      if (a[i] !== undefined) rows.push({ kind: 'del', text: `L${i + 1}: ${a[i]}` })
      if (b[i] !== undefined) rows.push({ kind: 'add', text: `L${i + 1}: ${b[i]}` })
    }
    if (rows.length >= 160) break
  }
  return rows
})

async function loadTree() {
  try {
    const res = await getParamFileTree()
    treeAvailable.value = !!res.available
    treeRoot.value = res.root || '/usr/local/urobot/params'
    rosTree.value = res.rosTree || []
    businessTree.value = res.businessTree || []
  } catch (e: any) {
    treeAvailable.value = false
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function openFile(path: string) {
  if (!path) return
  if (path.startsWith('jarvis/')) treeMode.value = 'ros'
  else treeMode.value = 'business'
  selectedFilePath.value = path
  unlockAdvanced.value = false
  loadingFile.value = true
  try {
    const res = await getParamFileContent(path)
    fileDetail.value = res.file
    editorText.value = res.file.content
  } catch (e: any) {
    fileDetail.value = null
    ElMessage.error(consoleErrorMessage(e))
  } finally {
    loadingFile.value = false
  }
}

function selectRuntime(sec: string) {
  selectedRuntime.value = sec
}

function reloadCurrent() {
  if (selectedFilePath.value) void openFile(selectedFilePath.value)
}

function formatJson() {
  try {
    const parsed = JSON.parse(editorText.value)
    editorText.value = JSON.stringify(parsed, null, 2) + '\n'
  } catch (e: any) {
    ElMessage.error(`无法格式化：${e?.message || 'JSON 语法错误'}`)
  }
}

function resetDraft() {
  if (fileDetail.value) editorText.value = fileDetail.value.content
}

async function onToggleUnlock(val: string | number | boolean) {
  if (!val) return
  try {
    await ElMessageBox.confirm(
      '该文件不在白名单内，随意修改可能影响车端启动或业务流程。确认临时解锁高级编辑？',
      '解锁非白名单文件',
      { type: 'warning', confirmButtonText: '确认解锁', cancelButtonText: '取消' }
    )
  } catch {
    unlockAdvanced.value = false
  }
}

function openSaveConfirm() {
  if (jsonSyntaxError.value) {
    ElMessage.error(jsonSyntaxError.value)
    return
  }
  confirmDialog.value = true
}

async function doSaveFile() {
  if (!fileDetail.value) return
  savingFile.value = true
  try {
    const res = await saveParamFile({
      path: fileDetail.value.path,
      content: editorText.value,
      confirm: true,
      expectedSha256: fileDetail.value.sha256,
      unlockAdvanced: unlockAdvanced.value
    })
    confirmDialog.value = false
    ElMessage.success('已保存配置文件（重启 urobot.service 后生效）')
    await openFile(fileDetail.value.path)
    emit('fileSaved', { path: res.path, pendingRestart: res.pendingRestart })
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  } finally {
    savingFile.value = false
  }
}

watch(
  () => props.initialFilePath,
  (p) => {
    if (p) void openFile(p)
  },
  { immediate: true }
)

onMounted(() => {
  void loadTree()
})

defineExpose({ openFile, loadTree })
</script>

<style scoped>
.explorer {
  display: grid;
  grid-template-columns: 310px minmax(0, 1fr);
  gap: 14px;
  min-height: 560px;
  align-items: start;
}
@media (max-width: 960px) {
  .explorer {
    grid-template-columns: 1fr;
  }
}
.tree-pane {
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid rgba(182, 255, 59, 0.14);
  border-radius: 8px;
  padding: 10px;
  max-height: 680px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tree-head {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.file-tree-wrap,
.runtime-list {
  overflow: auto;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.tree-empty {
  padding: 16px 8px;
  font-size: 12px;
  color: var(--hud-muted, #8b9a90);
  line-height: 1.5;
}
.dir-label {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 4px;
  font-size: 12px;
  color: #cbd5e1;
  font-weight: 600;
}
.file-item,
.tree-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  padding: 6px 8px;
  border-radius: 5px;
  cursor: pointer;
  font-size: 12px;
}
.tree-item {
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
}
.file-item:hover,
.tree-item:hover {
  background: rgba(255, 255, 255, 0.05);
}
.file-item.active,
.tree-item.active {
  background: rgba(182, 255, 59, 0.14);
  border: 1px solid rgba(182, 255, 59, 0.35);
}
.file-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.item-name {
  font-weight: 600;
  color: #e2e8f0;
}
.item-sub {
  display: flex;
  gap: 8px;
  font-size: 11px;
  color: #94a3b8;
}
.badges {
  display: inline-flex;
  gap: 4px;
  flex-shrink: 0;
}
.badge {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
}
.badge.white {
  background: rgba(34, 197, 94, 0.16);
  color: #4ade80;
}
.badge.ro {
  background: rgba(148, 163, 184, 0.16);
  color: #94a3b8;
}
.badge.risk {
  background: rgba(239, 68, 68, 0.18);
  color: #f87171;
}
.badge.active-ref {
  background: rgba(56, 189, 248, 0.16);
  color: #38bdf8;
}
.badge.legacy {
  background: rgba(245, 158, 11, 0.14);
  color: #fbbf24;
}
.badge.restart {
  background: rgba(245, 158, 11, 0.16);
  color: #fbbf24;
}
.detail-pane {
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid rgba(182, 255, 59, 0.14);
  border-radius: 8px;
  padding: 14px;
  min-height: 560px;
}
.placeholder {
  color: var(--hud-muted, #8b9a90);
  padding: 48px 16px;
  text-align: center;
  font-size: 13px;
}
.file-detail,
.runtime-detail {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.detail-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  padding-bottom: 10px;
}
.meta-col {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.meta-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.meta-title h3,
.detail-head h3 {
  margin: 0;
  font-size: 15px;
}
.sub {
  margin: 0;
  font-size: 12px;
  color: #94a3b8;
}
.desc {
  margin: 0;
  font-size: 12px;
  color: #cbd5e1;
}
.head-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-shrink: 0;
}
.unlock-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 8px 12px;
  border-radius: 6px;
  background: rgba(245, 158, 11, 0.1);
  border: 1px solid rgba(245, 158, 11, 0.3);
  font-size: 12px;
  color: #fde68a;
}
.structured-box {
  max-height: 520px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.kv-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 5px 8px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.05);
  font-size: 12px;
}
.kv-key {
  color: #93c5fd;
  word-break: break-all;
}
.kv-val {
  color: #e2e8f0;
  text-align: right;
  word-break: break-all;
}
.kv-val.boolean {
  color: #4ade80;
}
.kv-val.number {
  color: #facc15;
}
.editor-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.editor-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.left-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}
.dirty-tag {
  font-size: 12px;
  color: #b6ff3b;
  font-weight: 600;
}
.muted {
  font-size: 12px;
  color: #8b9a90;
}
.json-textarea {
  width: 100%;
  min-height: 460px;
  resize: vertical;
  background: #080d0a;
  color: #e2e8f0;
  border: 1px solid rgba(182, 255, 59, 0.22);
  border-radius: 6px;
  padding: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
  line-height: 1.5;
  box-sizing: border-box;
}
.json-textarea:read-only {
  opacity: 0.85;
  border-color: rgba(255, 255, 255, 0.12);
}
.raw-pre {
  margin: 0;
  white-space: pre-wrap;
  font-size: 12px;
  color: #cbd5e1;
}
.diff-summary {
  margin: 0 0 8px;
  font-size: 12px;
  color: #cbd5e1;
}
.diff-view {
  max-height: 320px;
  overflow: auto;
  background: #080d0a;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 6px;
  padding: 8px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
}
.diff-line {
  display: flex;
  gap: 8px;
  padding: 1px 4px;
  white-space: pre-wrap;
  word-break: break-all;
}
.diff-line.add {
  background: rgba(34, 197, 94, 0.14);
  color: #86efac;
}
.diff-line.del {
  background: rgba(239, 68, 68, 0.14);
  color: #fca5a5;
}
</style>
