<template>
  <div class="explorer">
    <aside class="tree-pane">
      <div class="tree-head">
        <el-input
          v-model="keyword"
          size="small"
          clearable
          placeholder="搜索参数名、key、文件名或运行段..."
          data-testid="explorer-search-input"
        />
        <el-segmented v-model="treeMode" size="small" :options="treeOptions" />
      </div>

      <div v-if="treeMode === 'runtime'" class="runtime-list">
        <div
          v-for="item in filteredRuntimeSections"
          :key="item.sec"
          class="tree-item"
          :class="{ active: selectedRuntime === item.sec }"
          @click="selectRuntime(item.sec)"
        >
          <div class="item-top">
            <span class="item-name">{{ sectionMeta?.[item.sec]?.title || item.sec }}</span>
            <span v-if="item.matchedCount > 0" class="badge match">命中 {{ item.matchedCount }} 项</span>
          </div>
          <span class="item-sub">
            <code>{{ item.sec }}</code>
            <span>{{ Object.keys(sections[item.sec]?.items || {}).length }} 项</span>
          </span>
        </div>
        <div v-if="!filteredRuntimeSections.length" class="tree-empty">无匹配运行段或参数</div>
      </div>

      <div v-else class="file-tree-wrap">
        <div v-if="!treeAvailable" class="tree-empty">
          车端参数目录不可用（{{ treeRoot }}）。开发机可设置环境变量 <code>FORKAI_JARVIS_PARAMS_DIR</code> 指向本地样本目录。
        </div>
        <template v-else>
          <!-- 跨文件参数内容检索结果 -->
          <div v-if="trimmedKeyword" class="param-hits-box" data-testid="explorer-param-hits">
            <div class="hits-head">
              <span>文件内参数命中</span>
              <span v-if="searchingFiles" class="muted">检索中...</span>
              <span v-else class="hits-count">{{ fileSearchTotal }}{{ fileSearchTruncated ? '+' : '' }} 条</span>
            </div>
            <div v-if="!searchingFiles && !fileSearchHits.length" class="hits-empty">无匹配参数内容</div>
            <div v-else class="hits-list">
              <div
                v-for="(hit, idx) in fileSearchHits"
                :key="`${hit.path}:${hit.keyPath}:${hit.line}:${idx}`"
                class="hit-item"
                :class="{
                  active:
                    selectedFilePath === hit.path &&
                    locateTarget?.line === hit.line &&
                    (locateTarget?.keyPath || '') === (hit.keyPath || '')
                }"
                @click="openFileHit(hit)"
              >
                <div class="hit-main">
                  <code class="hit-key" :title="hit.keyPath || hit.valuePreview">
                    {{ hit.keyPath || `第 ${hit.line} 行` }}
                  </code>
                  <span class="hit-val" :title="hit.valuePreview">{{ hit.valuePreview }}</span>
                </div>
                <div class="hit-meta">
                  <span class="hit-path" :title="hit.path">{{ hit.path }}</span>
                  <span class="badges">
                    <span class="badge" :class="hit.scope === 'ros' ? 'active-ref' : 'scope-biz'">
                      {{ hit.scope === 'ros' ? 'ROS' : '业务' }}
                    </span>
                    <span v-if="hit.whitelist" class="badge white">白名单</span>
                    <span v-else class="badge ro">只读</span>
                    <span v-if="hit.legacy" class="badge legacy">旧布局</span>
                  </span>
                </div>
              </div>
            </div>
          </div>

          <div v-if="trimmedKeyword" class="tree-section-label">文件名 / 路径匹配</div>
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
          <div v-if="!currentFlatNodes.length" class="tree-empty">无匹配配置文件名</div>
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
            <div class="head-actions">
              <el-input
                v-model="runtimeDetailFilter"
                size="small"
                clearable
                placeholder="筛选本段参数..."
                style="width: 180px"
              />
            </div>
          </div>
          <div v-if="activeRuntimeFilter" class="locate-bar">
            <span>
              当前参数筛选：<code>{{ activeRuntimeFilter }}</code>
              <template v-if="locatedRuntimeKey">（已定位 <code>{{ locatedRuntimeKey }}</code>）</template>
            </span>
            <el-button size="small" link type="primary" @click="clearRuntimeFilter">显示本段全部参数</el-button>
          </div>
          <ParamEditor
            :section="selectedRuntime"
            :items="sections[selectedRuntime].items"
            :editing="editing && canWrite && sections[selectedRuntime].editable"
            :filter="activeRuntimeFilter"
            :highlight-key="locatedRuntimeKey"
            @submit="(c) => emit('saveRuntime', selectedRuntime, c)"
          />
        </div>
        <div v-else class="placeholder">从左侧选择一个 jarvis-g 运行段，或在搜索框输入参数名直接检索</div>
      </template>

      <!-- 车端参数文件查看/JSON 编辑视图 -->
      <template v-else>
        <div v-if="loadingFile" class="placeholder">正在读取配置文件...</div>
        <div v-else-if="!fileDetail" class="placeholder">
          从左侧目录树选择 <code>jarvis/</code> 或 <code>params/</code> 下的配置文件，或直接搜索参数名定位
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

          <div v-if="locateTarget" class="locate-bar" data-testid="file-locate-bar">
            <span>
              已定位参数：
              <code v-if="locateTarget.keyPath">{{ locateTarget.keyPath }}</code>
              <code v-else-if="locateTarget.query">{{ locateTarget.query }}</code>
              <span v-if="locateTarget.line" class="muted">（第 {{ locateTarget.line }} 行）</span>
            </span>
            <div class="locate-actions">
              <el-button v-if="viewKind === 'json'" size="small" link type="primary" @click="scrollToLocatedLine">
                重新定位行
              </el-button>
              <el-button size="small" link @click="locateTarget = null">清除定位</el-button>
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
          <div v-if="viewKind === 'structured'" class="structured-wrap">
            <div v-if="fileDetail.isJson && fileDetail.parsed !== null" class="struct-toolbar">
              <el-input
                v-model="structFilter"
                size="small"
                clearable
                placeholder="筛选当前文件内的参数 key 或值..."
              />
              <span class="muted">共 {{ filteredFlatJsonEntries.length }} / {{ flatJsonEntries.length }} 项</span>
            </div>
            <div class="structured-box">
              <template v-if="fileDetail.isJson && fileDetail.parsed !== null">
                <div
                  v-for="entry in filteredFlatJsonEntries"
                  :key="entry.path"
                  class="kv-row"
                  :class="{ located: locateTarget?.keyPath === entry.path }"
                  :data-kv-path="entry.path"
                >
                  <code class="kv-key">{{ entry.path }}</code>
                  <span class="kv-val" :class="entry.type">{{ entry.display }}</span>
                </div>
                <div v-if="!filteredFlatJsonEntries.length" class="tree-empty">无匹配键值</div>
              </template>
              <pre v-else class="raw-pre">{{ fileDetail.content }}</pre>
            </div>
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
              ref="editorTextareaRef"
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
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ParamEditor from '@/components/ParamEditor.vue'
import {
  consoleErrorMessage,
  getParamFileContent,
  getParamFileTree,
  saveParamFile,
  searchParamFiles,
  type ParamFileDetail,
  type ParamFileNode,
  type ParamFileSearchHit,
  type ParamSection,
  type ParamSectionMeta,
  type PendingRestartState
} from '@/api/console'

export type FileLocateTarget = {
  keyPath?: string
  line?: number
  query?: string
}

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
const runtimeDetailFilter = ref('')
const locatedRuntimeKey = ref('')
const fileDetail = ref<ParamFileDetail | null>(null)
const loadingFile = ref(false)
const editorText = ref('')
const editorTextareaRef = ref<HTMLTextAreaElement | null>(null)
const unlockAdvanced = ref(false)
const confirmDialog = ref(false)
const savingFile = ref(false)
const locateTarget = ref<FileLocateTarget | null>(null)
const structFilter = ref('')

const searchingFiles = ref(false)
const fileSearchHits = ref<ParamFileSearchHit[]>([])
const fileSearchTotal = ref(0)
const fileSearchTruncated = ref(false)
let fileSearchTimer: number | null = null
let fileSearchSeq = 0

const trimmedKeyword = computed(() => keyword.value.trim())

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
  const kw = trimmedKeyword.value.toLowerCase()
  const src = treeMode.value === 'ros' ? rosTree.value : businessTree.value
  return flattenNodes(src, 0, kw)
})

function countSectionParamMatches(sec: string, kw: string): number {
  if (!kw) return 0
  const items = props.sections?.[sec]?.items || {}
  let n = 0
  for (const [k, meta] of Object.entries(items)) {
    const hay = `${k} ${meta?.name_zh || ''} ${meta?.desc_zh || ''} ${meta?.desc || ''}`.toLowerCase()
    if (hay.includes(kw)) n += 1
  }
  return n
}

const filteredRuntimeSections = computed(() => {
  const kw = trimmedKeyword.value.toLowerCase()
  const list = Object.keys(props.sections || {})
    .sort()
    .map((sec) => {
      const title = props.sectionMeta?.[sec]?.title || ''
      const nameMatched = !kw || `${sec} ${title}`.toLowerCase().includes(kw)
      const matchedCount = kw ? countSectionParamMatches(sec, kw) : 0
      return { sec, nameMatched, matchedCount }
    })
    .filter((item) => !kw || item.nameMatched || item.matchedCount > 0)
  if (kw) {
    list.sort((a, b) => {
      if (a.matchedCount !== b.matchedCount) return b.matchedCount - a.matchedCount
      return a.sec.localeCompare(b.sec)
    })
  }
  return list
})

const activeRuntimeFilter = computed(() => {
  if (runtimeDetailFilter.value.trim()) return runtimeDetailFilter.value.trim()
  const kw = trimmedKeyword.value.toLowerCase()
  if (kw && selectedRuntime.value && countSectionParamMatches(selectedRuntime.value, kw) > 0) {
    return trimmedKeyword.value
  }
  return ''
})

function clearRuntimeFilter() {
  runtimeDetailFilter.value = ''
  locatedRuntimeKey.value = ''
  if (treeMode.value === 'runtime') keyword.value = ''
}

watch(
  [trimmedKeyword, treeMode, treeAvailable],
  ([kw, mode, avail]) => {
    if (fileSearchTimer !== null) {
      window.clearTimeout(fileSearchTimer)
      fileSearchTimer = null
    }
    if (!kw || !avail || mode === 'runtime') {
      fileSearchSeq += 1
      searchingFiles.value = false
      fileSearchHits.value = []
      fileSearchTotal.value = 0
      fileSearchTruncated.value = false
      return
    }
    const seq = ++fileSearchSeq
    searchingFiles.value = true
    fileSearchTimer = window.setTimeout(async () => {
      try {
        const res = await searchParamFiles(kw, 80)
        if (seq !== fileSearchSeq) return
        fileSearchHits.value = res.items || []
        fileSearchTotal.value = res.total || 0
        fileSearchTruncated.value = !!res.truncated
      } catch {
        if (seq !== fileSearchSeq) return
        fileSearchHits.value = []
        fileSearchTotal.value = 0
        fileSearchTruncated.value = false
      } finally {
        if (seq === fileSearchSeq) searchingFiles.value = false
      }
    }, 220)
  },
  { immediate: true }
)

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
    if (out.length >= 2000) return
    if (obj === null || typeof obj !== 'object') {
      out.push({ path: prefix || '(root)', display: JSON.stringify(obj), type: typeof obj })
      return
    }
    if (Array.isArray(obj)) {
      if (obj.some((el) => el !== null && typeof el === 'object')) {
        obj.forEach((el, idx) => {
          walk(el, prefix ? `${prefix}[${idx}]` : `[${idx}]`)
        })
      } else {
        out.push({ path: prefix || '(root)', display: JSON.stringify(obj), type: 'array' })
      }
      return
    }
    const entries = Object.entries(obj)
    if (!entries.length && prefix) {
      out.push({ path: prefix, display: '{}', type: 'object' })
      return
    }
    for (const [k, v] of entries) {
      const next = prefix ? `${prefix}.${k}` : k
      if (v !== null && typeof v === 'object') {
        walk(v, next)
      } else {
        out.push({
          path: next,
          display: typeof v === 'string' ? v : JSON.stringify(v),
          type: typeof v
        })
      }
    }
  }
  walk(parsed, '')
  return out
})

const filteredFlatJsonEntries = computed(() => {
  const kw = structFilter.value.trim().toLowerCase()
  if (!kw) return flatJsonEntries.value
  return flatJsonEntries.value.filter(
    (entry) => entry.path.toLowerCase().includes(kw) || entry.display.toLowerCase().includes(kw)
  )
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

async function scrollToLocatedLine() {
  const target = locateTarget.value
  if (!target) return
  await nextTick()
  if (viewKind.value === 'structured') {
    if (target.keyPath) {
      const el = document.querySelector(`[data-kv-path="${CSS.escape(target.keyPath)}"]`)
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
    return
  }
  const ta = editorTextareaRef.value
  if (!ta) return
  const text = editorText.value || ''
  const lines = text.split('\n')
  let lineIdx = Math.max(0, Math.min((target.line || 1) - 1, Math.max(0, lines.length - 1)))
  const leaf = target.keyPath ? target.keyPath.split('.').pop()?.replace(/\[\d+\]$/, '') || '' : target.query || ''
  if (!target.line && leaf) {
    const found = lines.findIndex((l) => l.toLowerCase().includes(leaf.toLowerCase()))
    if (found >= 0) lineIdx = found
  }
  let offset = 0
  for (let i = 0; i < lineIdx; i += 1) {
    offset += lines[i].length + 1
  }
  const lineText = lines[lineIdx] || ''
  let selStart = offset
  let selEnd = offset + lineText.length
  if (leaf) {
    const idxInLine = lineText.toLowerCase().indexOf(leaf.toLowerCase())
    if (idxInLine >= 0) {
      selStart = offset + idxInLine
      selEnd = selStart + leaf.length
    }
  }
  const lineHeight = 18
  ta.focus({ preventScroll: true })
  ta.setSelectionRange(selStart, selEnd)
  ta.scrollTop = Math.max(0, lineIdx * lineHeight - ta.clientHeight / 2 + lineHeight)
}

async function openFile(path: string, locate?: FileLocateTarget | null) {
  if (!path) return
  if (path.startsWith('jarvis/')) treeMode.value = 'ros'
  else treeMode.value = 'business'
  selectedFilePath.value = path
  locateTarget.value = locate || null
  structFilter.value = ''
  if (fileDetail.value?.path === path && !loadingFile.value) {
    if (locate) void scrollToLocatedLine()
    return
  }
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
  if (locate) {
    void scrollToLocatedLine()
  }
}

function openFileHit(hit: ParamFileSearchHit) {
  void openFile(hit.path, {
    keyPath: hit.keyPath || undefined,
    line: hit.line || undefined,
    query: hit.leafKey || trimmedKeyword.value || undefined
  })
}

function openRuntimeSection(sec: string, paramKey?: string) {
  if (!sec || !props.sections?.[sec]) return
  treeMode.value = 'runtime'
  selectedRuntime.value = sec
  locatedRuntimeKey.value = paramKey || ''
  runtimeDetailFilter.value = paramKey || ''
}

function selectRuntime(sec: string) {
  selectedRuntime.value = sec
  locatedRuntimeKey.value = ''
}

function reloadCurrent() {
  if (!selectedFilePath.value) return
  const path = selectedFilePath.value
  const prevLocate = locateTarget.value
  fileDetail.value = null
  void openFile(path, prevLocate)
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

watch(viewKind, () => {
  if (locateTarget.value) {
    void scrollToLocatedLine()
  }
})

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

onBeforeUnmount(() => {
  if (fileSearchTimer !== null) {
    window.clearTimeout(fileSearchTimer)
    fileSearchTimer = null
  }
})

defineExpose({ openFile, openRuntimeSection, loadTree })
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
  background: var(--hud-panel);
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius, 8px);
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
.item-top {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
}
.badge.match {
  background: rgba(56, 189, 248, 0.2);
  color: #38bdf8;
  flex-shrink: 0;
}
.badge.scope-biz {
  background: rgba(168, 85, 247, 0.18);
  color: #c084fc;
}
.param-hits-box {
  border: 1px solid rgba(56, 189, 248, 0.28);
  background: rgba(56, 189, 248, 0.05);
  border-radius: 6px;
  padding: 6px;
  margin-bottom: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.hits-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11px;
  font-weight: 600;
  color: #7dd3fc;
  padding: 0 2px;
}
.hits-count {
  font-size: 11px;
  color: var(--hud-accent);
}
.hits-empty {
  font-size: 11px;
  color: #8b9a90;
  padding: 4px 2px;
}
.hits-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 240px;
  overflow: auto;
}
.hit-item {
  padding: 5px 6px;
  border-radius: 5px;
  cursor: pointer;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid transparent;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.hit-item:hover {
  background: rgba(255, 255, 255, 0.07);
}
.hit-item.active {
  background: rgba(56, 189, 248, 0.14);
  border-color: rgba(56, 189, 248, 0.45);
}
.hit-main {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 6px;
}
.hit-key {
  font-size: 11px;
  color: #93c5fd;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hit-val {
  font-size: 11px;
  color: #facc15;
  flex-shrink: 0;
  max-width: 90px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hit-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 4px;
  font-size: 10px;
  color: #94a3b8;
}
.hit-path {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tree-section-label {
  font-size: 11px;
  color: #8b9a90;
  padding: 2px 4px 4px;
}
.locate-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 6px 10px;
  border-radius: 6px;
  background: rgba(56, 189, 248, 0.12);
  border: 1px solid rgba(56, 189, 248, 0.35);
  font-size: 12px;
  color: #e0f2fe;
}
.locate-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.structured-wrap {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.struct-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
}
.kv-row.located {
  background: rgba(56, 189, 248, 0.16);
  border: 1px solid rgba(56, 189, 248, 0.45);
  border-radius: 4px;
}
.file-item:hover,
.tree-item:hover {
  background: rgba(255, 255, 255, 0.05);
}
.file-item.active,
.tree-item.active {
  background: var(--hud-accent-soft);
  border: 1px solid var(--hud-line-strong);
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
  background: var(--hud-panel);
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius, 8px);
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
  color: var(--hud-accent);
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
  background: var(--hud-surface-inset);
  color: var(--hud-text);
  border: 1px solid var(--hud-line);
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
