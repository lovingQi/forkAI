<template>
  <div class="params">
    <header class="top-bar">
      <div class="title-group">
        <h1>车端参数</h1>
        <span v-if="robotSubType" class="model-pill">{{ robotSubType }}</span>
        <span class="root-pill" :class="{ ok: paramsRootAvailable }">
          {{ paramsRootAvailable ? '配置目录已挂载' : '仅运行时接口' }}
        </span>
      </div>
      <div class="top-actions">
        <div ref="searchBoxRef" class="global-search-box" data-testid="global-param-search">
          <el-input
            v-model="searchText"
            size="small"
            clearable
            placeholder="全局搜索中文名 / 参数 key / 文件..."
            class="search-input"
            @focus="onSearchFocus"
            @keydown.esc="searchOpen = false"
          />

          <div
            v-if="searchOpen && normalizedSearch"
            class="search-dropdown"
            data-testid="global-search-dropdown"
          >
            <div class="sd-header">
              <span>全局参数检索：<code>{{ searchText.trim() }}</code></span>
              <span class="sd-summary">
                卡片 {{ globalQuickHits.length }} · 运行段 {{ globalRuntimeHits.length }} · 配置文件
                {{ globalFileLoading ? '检索中...' : `${globalFileTotal}${globalFileTruncated ? '+' : ''}` }}
              </span>
            </div>

            <div class="sd-body">
              <!-- 1. 快捷卡片参数命中 -->
              <div v-if="globalQuickHits.length" class="sd-group">
                <div class="sd-group-title">快捷卡片参数（{{ globalQuickHits.length }}）</div>
                <button
                  v-for="hit in globalQuickHits.slice(0, 15)"
                  :key="`${hit.cardId}:${hit.field.id}`"
                  type="button"
                  class="sd-item"
                  @click="selectQuickHit(hit)"
                >
                  <div class="sd-item-top">
                    <span class="sd-name">{{ hit.field.name_zh || hit.field.key }}</span>
                    <code class="sd-key">{{ hit.field.key }}</code>
                    <span class="sd-val">{{ formatMetric(hit.field.default, hit.field.unit) }}</span>
                  </div>
                  <div class="sd-item-sub">
                    <span class="sd-badge card">{{ hit.cardTitle }}</span>
                    <span>{{ hit.groupTitle }}</span>
                    <span v-if="hit.field.desc_zh" class="sd-desc">{{ hit.field.desc_zh }}</span>
                  </div>
                </button>
              </div>

              <!-- 2. 全部 48 个运行段参数命中 -->
              <div v-if="globalRuntimeHits.length" class="sd-group">
                <div class="sd-group-title">运行段参数（{{ globalRuntimeHits.length }}）</div>
                <button
                  v-for="hit in globalRuntimeHits.slice(0, 20)"
                  :key="`${hit.section}:${hit.key}`"
                  type="button"
                  class="sd-item"
                  @click="selectRuntimeHit(hit)"
                >
                  <div class="sd-item-top">
                    <span class="sd-name">{{ hit.nameZh || hit.key }}</span>
                    <code class="sd-key">{{ hit.section }}.{{ hit.key }}</code>
                    <span class="sd-val">{{ formatMetric(hit.value, hit.unit) }}</span>
                  </div>
                  <div class="sd-item-sub">
                    <span class="sd-badge rt">{{ hit.sectionTitle }}</span>
                    <span class="sd-badge" :class="hit.editable ? 'edit' : 'ro'">
                      {{ hit.editable ? '可编辑' : '只读' }}
                    </span>
                    <span v-if="hit.desc" class="sd-desc">{{ hit.desc }}</span>
                  </div>
                </button>
              </div>

              <!-- 3. 磁盘配置文件参数命中 -->
              <div v-if="globalFileLoading || globalFileHits.length" class="sd-group">
                <div class="sd-group-title">
                  磁盘配置文件参数（{{ globalFileLoading ? '检索中...' : `${globalFileTotal}${globalFileTruncated ? '+' : ''}` }}）
                </div>
                <div v-if="globalFileLoading" class="sd-empty">正在扫描车端配置文件...</div>
                <button
                  v-for="(hit, idx) in globalFileHits.slice(0, 30)"
                  :key="`${hit.path}:${hit.keyPath}:${hit.line}:${idx}`"
                  type="button"
                  class="sd-item"
                  @click="selectFileHit(hit)"
                >
                  <div class="sd-item-top">
                    <code class="sd-key file-key">{{ hit.keyPath || `第 ${hit.line} 行` }}</code>
                    <span class="sd-val">{{ hit.valuePreview }}</span>
                  </div>
                  <div class="sd-item-sub">
                    <span class="sd-badge" :class="hit.scope === 'ros' ? 'ros' : 'biz'">
                      {{ hit.scope === 'ros' ? 'ROS' : '业务' }}
                    </span>
                    <span class="sd-badge" :class="hit.whitelist ? 'edit' : 'ro'">
                      {{ hit.whitelist ? '白名单' : '只读' }}
                    </span>
                    <span v-if="hit.legacy" class="sd-badge legacy">旧布局</span>
                    <code class="sd-path">{{ hit.path }}:{{ hit.line }}</code>
                  </div>
                </button>
              </div>

              <div
                v-if="!globalFileLoading && !globalQuickHits.length && !globalRuntimeHits.length && !globalFileHits.length"
                class="sd-empty"
              >
                未在快捷卡片、运行段或磁盘配置文件中找到与「{{ searchText.trim() }}」匹配的参数
              </div>
            </div>
          </div>
        </div>
        <el-button
          :type="editing ? 'primary' : 'default'"
          :disabled="!session.iAmHolder"
          @click="toggleEdit"
        >
          修改
        </el-button>
        <el-button
          :type="pendingRestart.pending ? 'warning' : 'default'"
          :disabled="!session.iAmHolder"
          :loading="restarting"
          @click="confirmRestart"
        >
          {{ pendingRestart.pending ? '重启生效 (待重启)' : '重启导航服务' }}
        </el-button>
        <el-button @click="router.push('/calibration')">3D 自动标定</el-button>
        <el-button @click="backupOpen = true">备份与恢复</el-button>
        <el-button @click="logOpen = true">修改记录</el-button>
        <el-button @click="rerun">重新运行初始向导</el-button>
      </div>
    </header>

    <div v-if="pendingRestart.pending" class="restart-banner" data-testid="pending-restart-banner">
      <div class="banner-text">
        <strong>待重启生效：</strong>
        <span>以下配置已写入车端，需重启 <code>{{ restartService }}</code> 后加载：</span>
        <code>{{ pendingRestart.targets.join('、') }}</code>
      </div>
      <el-button
        size="small"
        type="warning"
        :disabled="!session.iAmHolder"
        :loading="restarting"
        @click="confirmRestart"
      >
        立即重启 {{ restartService }}
      </el-button>
    </div>

    <div class="tabs-bar">
      <el-segmented v-model="activeTab" :options="tabOptions" />
      <div v-if="activeTab !== 'advanced'" class="tab-filters">
        <el-checkbox v-model="onlyChanged" size="small">仅看已修改</el-checkbox>
        <span v-if="!session.iAmHolder" class="lock-hint">请先点击右上角「现场解锁」以修改车端参数</span>
      </div>
    </div>

    <!-- 视图 1：首页快捷卡片 + 右侧 3D 预览 -->
    <div v-if="activeTab === 'quick'" class="layout">
      <div class="left-col">
        <div class="cards-grid" data-testid="quick-cards-grid">
          <button
            v-for="card in quickCards"
            :key="card.id"
            type="button"
            class="quick-card"
            :class="{
              active: selectedCardId === card.id,
              dimmed: !!normalizedSearch && cardMatchCounts[card.id] === 0
            }"
            :data-card-id="card.id"
            @click="selectCard(card)"
          >
            <div class="card-top">
              <span class="card-title">{{ card.title }}</span>
              <span class="card-top-right">
                <span v-if="normalizedSearch && cardMatchCounts[card.id] > 0" class="card-match-pill">
                  命中 {{ cardMatchCounts[card.id] }} 项
                </span>
                <code class="card-id">{{ card.id }}</code>
              </span>
            </div>
            <p class="card-sub">{{ card.subtitle }}</p>
            <div class="card-metrics">
              <div v-for="m in card.summaries" :key="m.label" class="metric">
                <span class="m-label">{{ m.label }}</span>
                <strong class="m-val">{{ formatMetric(m.value, m.unit) }}</strong>
              </div>
            </div>
          </button>
        </div>

        <div v-if="activeCard" class="card-detail">
          <QuickFieldEditor
            :key="`${activeCard.id}-${editing && session.iAmHolder}`"
            :groups="activeCard.groups"
            :editing="editing && session.iAmHolder"
            :saving="savingQuick"
            :filter="searchText"
            :only-changed="onlyChanged"
            :highlight-key="locatedQuickFieldId"
            @draft="onQuickDraft"
            @submit="saveQuick"
            @focus="(f) => (focus = f)"
            @open-file="jumpToFile"
          />
          <div
            v-if="normalizedSearch && cardMatchCounts[activeCard.id] === 0"
            class="cross-hint"
          >
            当前卡片无匹配参数；
            <button type="button" class="link-btn" @click="searchOpen = true">
              查看全部运行段与磁盘配置文件中的搜索结果 ↗
            </button>
          </div>
        </div>
      </div>

      <div class="preview">
        <VehicleParamView
          :sections="sections"
          :drafts="drafts"
          :file-drafts="fileDrafts"
          :ros-lasers="rosLasers"
          :focus="focus"
        />
      </div>
    </div>

    <!-- 视图 2：现场实施/运维常用参数分组 + 右侧 3D 预览 -->
    <div v-else-if="activeTab === 'groups'" class="layout">
      <div class="left-col">
        <el-collapse v-model="openGroups" class="list">
          <el-collapse-item
            v-for="card in visibleGroupCards"
            :key="card.id"
            :name="card.id"
            :title="`${card.title} (${card.id}) — ${card.subtitle}`"
          >
            <QuickFieldEditor
              :key="`grp-${card.id}-${editing && session.iAmHolder}`"
              :groups="card.groups"
              :editing="editing && session.iAmHolder"
              :saving="savingQuick"
              :filter="searchText"
              :only-changed="onlyChanged"
              @draft="onQuickDraft"
              @submit="saveQuick"
              @focus="(f) => (focus = f)"
              @open-file="jumpToFile"
            />
          </el-collapse-item>

          <el-collapse-item
            v-for="name in visibleExtraEditableSections"
            :key="name"
            :name="`rt:${name}`"
            :title="`${sectionMeta[name]?.title || name} (${name})`"
          >
            <ParamEditor
              :key="`${name}-${editing && session.iAmHolder}`"
              :section="name"
              :items="sections[name].items"
              :editing="editing && session.iAmHolder"
              :filter="searchText"
              :only-changed="onlyChanged"
              @submit="(c) => saveRuntime(name, c)"
              @draft="(c) => onRuntimeDraft(name, c)"
              @focus="(key) => (focus = { section: name, key })"
            />
          </el-collapse-item>
        </el-collapse>
        <div
          v-if="normalizedSearch && !visibleGroupCards.length && !visibleExtraEditableSections.length"
          class="cross-hint"
        >
          常用运维分组中无匹配参数；
          <button type="button" class="link-btn" @click="searchOpen = true">
            查看 48 个运行段与磁盘配置文件中的搜索结果 ↗
          </button>
        </div>
      </div>

      <div class="preview">
        <VehicleParamView
          :sections="sections"
          :drafts="drafts"
          :file-drafts="fileDrafts"
          :ros-lasers="rosLasers"
          :focus="focus"
        />
      </div>
    </div>

    <!-- 视图 3：高级目录树 / JSON 视图（全宽） -->
    <div v-else class="advanced-wrap">
      <ParamFileExplorer
        ref="explorerRef"
        :sections="sections"
        :section-meta="sectionMeta"
        :editing="editing"
        :can-write="session.iAmHolder"
        :initial-file-path="jumpFilePath"
        @file-saved="onFileSaved"
        @save-runtime="saveRuntime"
      />
    </div>

    <!-- 重启恢复进度弹窗 -->
    <el-dialog
      v-model="restartModalOpen"
      title="正在重启车端导航服务"
      width="min(460px, 92vw)"
      :close-on-click-modal="false"
      :show-close="!restartPolling"
    >
      <div class="restart-progress">
        <p>{{ restartStatusText }}</p>
        <el-progress :percentage="restartProgress" :status="restartDone ? 'success' : undefined" />
        <p class="muted-small">
          已等待 {{ restartElapsed }} 秒（<code>jarvis-g</code> 含约 35 秒保护延时，恢复后将自动刷新参数）
        </p>
      </div>
      <template #footer>
        <el-button v-if="!restartPolling" type="primary" @click="restartModalOpen = false">关闭</el-button>
      </template>
    </el-dialog>

    <!-- 备份与恢复抽屉 -->
    <el-drawer v-model="backupOpen" title="备份与恢复" size="min(480px, 92vw)">
      <div v-if="!backups.length" class="empty-drawer">暂无备份记录</div>
      <div v-for="item in backups" :key="item.id" class="backup-row">
        <div class="backup-meta">
          <div class="backup-top">
            <span class="b-tag" :class="item.kind === 'file' ? 'file' : 'rt'">
              {{ item.kind === 'file' ? '文件快照' : '运行时快照' }}
            </span>
            <strong>{{ item.target || '参数快照' }}</strong>
          </div>
          <span class="b-time">{{ new Date(item.ts).toLocaleString() }}</span>
          <span v-if="item.summary" class="b-sum">{{ item.summary }}</span>
        </div>
        <el-button size="small" :disabled="!session.iAmHolder" @click="restore(item)">恢复</el-button>
      </div>
    </el-drawer>

    <!-- 修改记录抽屉 -->
    <el-drawer v-model="logOpen" title="修改记录" size="min(520px, 92vw)">
      <div v-if="!logs.length" class="empty-drawer">暂无修改记录</div>
      <div v-for="(row, i) in reversedLogs" :key="i" class="log-card">
        <div class="log-head">
          <span class="log-act">{{ actionLabel(row.action) }}</span>
          <code>{{ row.target || '-' }}</code>
          <span class="log-time">{{ row.ts ? new Date(row.ts).toLocaleString() : '' }}</span>
        </div>
        <pre v-if="row.changes" class="log-pre">{{ JSON.stringify(row.changes, null, 2) }}</pre>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ParamEditor from '@/components/ParamEditor.vue'
import QuickFieldEditor, { type QuickSubmitPayload } from '@/components/QuickFieldEditor.vue'
import ParamFileExplorer from '@/components/ParamFileExplorer.vue'

const VehicleParamView = defineAsyncComponent(() => import('@/components/vehicle/VehicleParamView.vue'))
import {
  applyConsoleParams,
  consoleErrorMessage,
  getConsoleParams,
  getParamBackups,
  getParamLog,
  getSelfCheck,
  patchParamFile,
  resetSetup,
  restartUrobotService,
  restoreParamBackup,
  searchParamFiles,
  type ParamBackupItem,
  type ParamFileSearchHit,
  type ParamSection,
  type ParamSectionMeta,
  type PendingRestartState,
  type QuickCard,
  type QuickField,
  type RosLaserPreview
} from '@/api/console'
import { useConsoleStore } from '@/stores/console'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const consoleStore = useConsoleStore()
const router = useRouter()

const activeTab = ref<'quick' | 'groups' | 'advanced'>('quick')
const tabOptions = [
  { label: '首页快捷卡片', value: 'quick' },
  { label: '实施运维分组', value: 'groups' },
  { label: '高级目录树 / JSON', value: 'advanced' }
]

const sections = ref<Record<string, ParamSection>>({})
const sectionMeta = ref<Record<string, ParamSectionMeta>>({})
const quickCards = ref<QuickCard[]>([])
const rosLasers = ref<Record<string, RosLaserPreview>>({})
const robotSubType = ref('')
const paramsRootAvailable = ref(false)
const restartService = ref('urobot.service')
const pendingRestart = ref<PendingRestartState>({ pending: false, targets: [], updatedAt: 0 })

const editing = ref(false)
const searchText = ref('')
const searchOpen = ref(false)
const searchBoxRef = ref<HTMLElement | null>(null)
const locatedQuickFieldId = ref('')
const globalFileHits = ref<ParamFileSearchHit[]>([])
const globalFileTotal = ref(0)
const globalFileTruncated = ref(false)
const globalFileLoading = ref(false)
let globalSearchTimer: number | null = null
let globalSearchSeq = 0

const onlyChanged = ref(false)
const selectedCardId = ref('avoid')
const openGroups = ref<string[]>(['avoid'])
const drafts = ref<Record<string, Record<string, any>>>({})
const fileDrafts = ref<Record<string, Record<string, any>>>({})
const focus = ref<{ section: string; key: string } | null>({ section: 'avoid', key: '' })
const savingQuick = ref(false)

const jumpFilePath = ref('')
const explorerRef = ref<InstanceType<typeof ParamFileExplorer> | null>(null)

const backupOpen = ref(false)
const logOpen = ref(false)
const backups = ref<ParamBackupItem[]>([])
const logs = ref<Record<string, any>[]>([])

const restarting = ref(false)
const restartModalOpen = ref(false)
const restartPolling = ref(false)
const restartDone = ref(false)
const restartElapsed = ref(0)
const restartStatusText = ref('')
let pollTimer: number | null = null

const activeCard = computed(() => quickCards.value.find((c) => c.id === selectedCardId.value) || quickCards.value[0] || null)
const reversedLogs = computed(() => [...logs.value].reverse())

const extraEditableSections = computed(() => {
  const covered = new Set(['avoid', 'robot'])
  return Object.keys(sections.value).filter((name) => sections.value[name].editable && !covered.has(name))
})

const normalizedSearch = computed(() => searchText.value.trim().toLowerCase())

type GlobalQuickHit = {
  cardId: string
  cardTitle: string
  groupTitle: string
  field: QuickField
  rank: number
}

type GlobalRuntimeHit = {
  section: string
  sectionTitle: string
  key: string
  nameZh: string
  desc: string
  unit: string
  value: any
  editable: boolean
  rank: number
}

function scoreTextMatch(key: string, nameZh: string, extra: string, kw: string): number | null {
  const k = key.toLowerCase()
  const n = nameZh.toLowerCase()
  const leaf = k.split('.').pop() || k
  if (leaf === kw || k === kw || n === kw) return 0
  if (leaf.startsWith(kw) || k.startsWith(kw) || n.startsWith(kw)) return 1
  if (k.includes(kw) || n.includes(kw)) return 2
  if (extra.toLowerCase().includes(kw)) return 3
  return null
}

const globalQuickHits = computed<GlobalQuickHit[]>(() => {
  const kw = normalizedSearch.value
  if (!kw) return []
  const out: GlobalQuickHit[] = []
  for (const card of quickCards.value) {
    for (const grp of card.groups || []) {
      for (const field of grp.fields || []) {
        const extra = `${field.desc_zh || ''} ${field.path || ''} ${grp.title} ${grp.file || ''} ${grp.section || ''} ${card.title} ${card.id}`
        const rank = scoreTextMatch(field.key, field.name_zh || '', extra, kw)
        if (rank !== null) {
          out.push({
            cardId: card.id,
            cardTitle: card.title,
            groupTitle: grp.title,
            field,
            rank
          })
        }
      }
    }
  }
  out.sort((a, b) => a.rank - b.rank || a.field.key.localeCompare(b.field.key))
  return out
})

const globalRuntimeHits = computed<GlobalRuntimeHit[]>(() => {
  const kw = normalizedSearch.value
  if (!kw) return []
  const out: GlobalRuntimeHit[] = []
  for (const [sec, secObj] of Object.entries(sections.value || {})) {
    const secTitle = sectionMeta.value?.[sec]?.title || sec
    for (const [key, meta] of Object.entries(secObj?.items || {})) {
      const fullKey = `${sec}.${key}`
      const extra = `${meta?.desc_zh || ''} ${meta?.desc || ''} ${sec} ${secTitle}`
      const rank = scoreTextMatch(fullKey, meta?.name_zh || '', extra, kw)
      const directKeyRank = scoreTextMatch(key, meta?.name_zh || '', '', kw)
      const best = directKeyRank !== null ? directKeyRank : rank
      if (best !== null) {
        out.push({
          section: sec,
          sectionTitle: secTitle,
          key,
          nameZh: meta?.name_zh || '',
          desc: meta?.desc_zh || meta?.desc || '',
          unit: meta?.unit || '',
          value: meta?.default,
          editable: !!meta?.editable,
          rank: best
        })
      }
    }
  }
  out.sort((a, b) => a.rank - b.rank || (b.editable ? 1 : 0) - (a.editable ? 1 : 0) || a.key.localeCompare(b.key))
  return out
})

const cardMatchCounts = computed<Record<string, number>>(() => {
  const kw = normalizedSearch.value
  const counts: Record<string, number> = {}
  for (const card of quickCards.value) {
    if (!kw) {
      counts[card.id] = 0
      continue
    }
    let n = 0
    for (const grp of card.groups || []) {
      for (const f of grp.fields || []) {
        const hay = `${f.name_zh} ${f.key} ${f.desc_zh || ''} ${grp.title} ${grp.file || ''} ${grp.section || ''}`.toLowerCase()
        if (hay.includes(kw)) n += 1
      }
    }
    counts[card.id] = n
  }
  return counts
})

const visibleGroupCards = computed(() => {
  const kw = normalizedSearch.value
  if (!kw) return quickCards.value
  return quickCards.value.filter((c) => (cardMatchCounts.value[c.id] || 0) > 0)
})

const visibleExtraEditableSections = computed(() => {
  const kw = normalizedSearch.value
  if (!kw) return extraEditableSections.value
  return extraEditableSections.value.filter((sec) => {
    const items = sections.value?.[sec]?.items || {}
    return Object.entries(items).some(([k, meta]) => {
      const hay = `${k} ${meta?.name_zh || ''} ${meta?.desc_zh || ''} ${meta?.desc || ''}`.toLowerCase()
      return hay.includes(kw)
    })
  })
})

function onSearchFocus() {
  if (normalizedSearch.value) searchOpen.value = true
}

function onDocMouseDown(e: MouseEvent) {
  const box = searchBoxRef.value
  if (box && e.target instanceof Node && !box.contains(e.target)) {
    searchOpen.value = false
  }
}

watch(normalizedSearch, (kw) => {
  if (globalSearchTimer !== null) {
    window.clearTimeout(globalSearchTimer)
    globalSearchTimer = null
  }
  if (!kw) {
    globalSearchSeq += 1
    searchOpen.value = false
    globalFileLoading.value = false
    globalFileHits.value = []
    globalFileTotal.value = 0
    globalFileTruncated.value = false
    return
  }

  searchOpen.value = true

  // 快捷卡片页：若当前卡片 0 命中但其他卡片有命中，自动切到第一张命中卡片
  if (activeTab.value === 'quick' && (cardMatchCounts.value[selectedCardId.value] || 0) === 0) {
    const firstCard = quickCards.value.find((c) => (cardMatchCounts.value[c.id] || 0) > 0)
    if (firstCard) {
      selectedCardId.value = firstCard.id
      focus.value = firstCard.previewFocus || null
    }
  }
  // 运维分组页：自动展开全部命中分组
  if (activeTab.value === 'groups') {
    const nextOpen: string[] = [
      ...visibleGroupCards.value.map((c) => c.id),
      ...visibleExtraEditableSections.value.map((s) => `rt:${s}`)
    ]
    if (nextOpen.length) openGroups.value = nextOpen
  }

  if (!paramsRootAvailable.value) {
    globalFileLoading.value = false
    globalFileHits.value = []
    globalFileTotal.value = 0
    globalFileTruncated.value = false
    return
  }

  const seq = ++globalSearchSeq
  globalFileLoading.value = true
  globalSearchTimer = window.setTimeout(async () => {
    try {
      const res = await searchParamFiles(searchText.value.trim(), 50)
      if (seq !== globalSearchSeq) return
      globalFileHits.value = res.items || []
      globalFileTotal.value = res.total || 0
      globalFileTruncated.value = !!res.truncated
    } catch {
      if (seq !== globalSearchSeq) return
      globalFileHits.value = []
      globalFileTotal.value = 0
      globalFileTruncated.value = false
    } finally {
      if (seq === globalSearchSeq) globalFileLoading.value = false
    }
  }, 220)
})

async function selectQuickHit(hit: GlobalQuickHit) {
  searchOpen.value = false
  activeTab.value = 'quick'
  selectedCardId.value = hit.cardId
  searchText.value = ''
  if (hit.field.source === 'runtime' && hit.field.section) {
    focus.value = { section: hit.field.section, key: hit.field.key }
  } else if (hit.field.file === 'jarvis/sensors/lasers.json' || hit.field.file === 'jarvis/sensors/lidars.json') {
    focus.value = { section: 'laser', key: hit.field.key }
  }
  locatedQuickFieldId.value = ''
  await nextTick()
  locatedQuickFieldId.value = hit.field.id
}

async function selectRuntimeHit(hit: GlobalRuntimeHit) {
  searchOpen.value = false
  activeTab.value = 'advanced'
  await nextTick()
  explorerRef.value?.openRuntimeSection(hit.section, hit.key)
}

async function selectFileHit(hit: ParamFileSearchHit) {
  searchOpen.value = false
  jumpFilePath.value = ''
  activeTab.value = 'advanced'
  await nextTick()
  void explorerRef.value?.openFile(hit.path, {
    keyPath: hit.keyPath || undefined,
    line: hit.line || undefined,
    query: hit.leafKey || searchText.value.trim() || undefined
  })
}

function toggleEdit() {
  editing.value = !editing.value
  if (!editing.value) {
    drafts.value = {}
    fileDrafts.value = {}
  }
}

function selectCard(card: QuickCard) {
  selectedCardId.value = card.id
  locatedQuickFieldId.value = ''
  focus.value = card.previewFocus || null
}

function formatMetric(value: any, unit?: string) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? '开启' : '关闭'
  return unit ? `${value} ${unit}` : String(value)
}

function actionLabel(action: string) {
  const map: Record<string, string> = {
    apply: '修改运行段',
    file_patch: '表单修改文件',
    file_save: 'JSON 保存文件',
    restore: '恢复运行段',
    restore_file: '恢复配置文件',
    restart_service: '重启车端服务'
  }
  return map[action] || action || '操作'
}

function onRuntimeDraft(section: string, changes: Record<string, any>) {
  if (Object.keys(changes).length === 0) delete drafts.value[section]
  else drafts.value[section] = changes
}

function onQuickDraft(payload: { runtime: Record<string, Record<string, any>>; files: Record<string, Record<string, any>> }) {
  drafts.value = payload.runtime
  fileDrafts.value = payload.files
}

async function jumpToFile(path: string) {
  jumpFilePath.value = path
  activeTab.value = 'advanced'
  await nextTick()
  void explorerRef.value?.openFile(path)
}

async function load() {
  const data = await getConsoleParams()
  sections.value = data.sections || {}
  sectionMeta.value = data.sectionMeta || {}
  quickCards.value = data.quickCards || []
  rosLasers.value = data.rosLasers || {}
  robotSubType.value = data.robotSubType || ''
  paramsRootAvailable.value = !!data.paramsRootAvailable
  restartService.value = data.restartService || 'urobot.service'
  if (data.pendingRestart) pendingRestart.value = data.pendingRestart
  if (quickCards.value.length && !quickCards.value.some((c) => c.id === selectedCardId.value)) {
    selectedCardId.value = quickCards.value[0].id
  }
  drafts.value = {}
  fileDrafts.value = {}
}

async function saveRuntime(section: string, changes: Record<string, any>) {
  try {
    const res = await applyConsoleParams({ [section]: changes }, true)
    if (res.pendingRestart) pendingRestart.value = res.pendingRestart
    ElMessage.success(res.restartRequired ? '已保存（重启 urobot.service 后生效）' : '已保存')
    await load()
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function saveQuick(payload: QuickSubmitPayload) {
  savingQuick.value = true
  let anyRestart = false
  try {
    if (Object.keys(payload.runtime).length > 0) {
      const res = await applyConsoleParams(payload.runtime, true)
      if (res.restartRequired) anyRestart = true
      if (res.pendingRestart) pendingRestart.value = res.pendingRestart
    }
    for (const [path, info] of Object.entries(payload.files)) {
      const res = await patchParamFile({
        path,
        patches: info.patches,
        confirm: true,
        expectedSha256: info.expectedSha256
      })
      if (res.restartRequired) anyRestart = true
      if (res.pendingRestart) pendingRestart.value = res.pendingRestart
    }
    ElMessage.success(anyRestart ? '已保存（部分参数需重启 urobot.service 生效）' : '已保存')
    await load()
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  } finally {
    savingQuick.value = false
  }
}

function onFileSaved(payload: { path: string; pendingRestart?: PendingRestartState }) {
  if (payload.pendingRestart) pendingRestart.value = payload.pendingRestart
  void load()
}

function clearPoll() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

const restartProgress = computed(() => {
  if (restartDone.value) return 100
  return Math.min(92, Math.round((restartElapsed.value / 45) * 90) + 5)
})

async function confirmRestart() {
  try {
    await ElMessageBox.confirm(
      `确认执行 sudo systemctl restart ${restartService.value}？重启期间车端导航、定位与控制服务将短暂中断约 35~45 秒，请确保车辆已停稳且周围无作业任务。`,
      '重启车端导航服务',
      {
        type: 'warning',
        confirmButtonText: '确认重启',
        cancelButtonText: '取消'
      }
    )
  } catch {
    return
  }

  restarting.value = true
  try {
    const res = await restartUrobotService(true)
    if (res.pendingRestart) pendingRestart.value = res.pendingRestart
    restartModalOpen.value = true
    restartPolling.value = true
    restartDone.value = false
    restartElapsed.value = 0
    restartStatusText.value = res.message || `已下发重启指令，等待 ${restartService.value} 恢复在线...`

    const startedAt = Date.now()
    clearPoll()
    pollTimer = window.setInterval(async () => {
      restartElapsed.value = Math.floor((Date.now() - startedAt) / 1000)
      if (restartElapsed.value < 5) return
      try {
        const sc = await getSelfCheck()
        if (sc.jarvis?.ok) {
          clearPoll()
          restartPolling.value = false
          restartDone.value = true
          restartStatusText.value = '车端导航服务与 jarvis-g 已恢复在线，配置已生效！'
          await load()
          ElMessage.success('车端导航服务已重启并恢复在线')
        }
      } catch {
        // waiting for reconnect
      }
      if (restartElapsed.value >= 90) {
        clearPoll()
        restartPolling.value = false
        restartStatusText.value = '等待恢复超时，请检查车端状态或稍后手动刷新。'
      }
    }, 2000)
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  } finally {
    restarting.value = false
  }
}

async function loadBackups() {
  backups.value = (await getParamBackups()).backups || []
}

async function restore(item: ParamBackupItem) {
  try {
    await ElMessageBox.confirm(
      `确定使用该快照覆盖车端 ${item.target || '参数'}？覆盖前系统会自动为当前配置创建一份新快照。`,
      '恢复备份',
      {
        type: 'warning',
        confirmButtonText: '确定',
        cancelButtonText: '取消'
      }
    )
    const res = await restoreParamBackup(item.id, true)
    if (res.pendingRestart) pendingRestart.value = res.pendingRestart
    ElMessage.success(res.restartRequired ? '已恢复配置文件（重启 urobot.service 后生效）' : '已恢复')
    await load()
    await loadBackups()
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function rerun() {
  try {
    await resetSetup()
    consoleStore.setupCompleted = false
    await router.push(consoleStore.isKiosk ? '/welcome' : '/setup')
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

watch(backupOpen, (v) => {
  if (v) loadBackups().catch((e) => ElMessage.error(consoleErrorMessage(e)))
})
watch(logOpen, (v) => {
  if (v) getParamLog().then((d) => (logs.value = d.log || [])).catch((e) => ElMessage.error(consoleErrorMessage(e)))
})

onMounted(() => {
  document.addEventListener('mousedown', onDocMouseDown)
  load().catch((e) => ElMessage.error(consoleErrorMessage(e)))
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocMouseDown)
  if (globalSearchTimer !== null) {
    window.clearTimeout(globalSearchTimer)
    globalSearchTimer = null
  }
  clearPoll()
})
</script>

<style scoped>
.params {
  height: 100%;
  box-sizing: border-box;
  overflow: auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.top-bar {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
}
.title-group {
  display: flex;
  align-items: center;
  gap: 8px;
}
.title-group h1 {
  margin: 0;
  font-size: 18px;
}
.model-pill {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 4px;
  background: rgba(56, 189, 248, 0.16);
  color: #38bdf8;
  font-weight: 600;
}
.root-pill {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 4px;
  background: rgba(148, 163, 184, 0.16);
  color: #94a3b8;
}
.root-pill.ok {
  background: rgba(34, 197, 94, 0.16);
  color: #4ade80;
}
.top-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.global-search-box {
  position: relative;
}
.search-input {
  width: 260px;
}
.search-dropdown {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  width: min(560px, 88vw);
  max-height: 520px;
  display: flex;
  flex-direction: column;
  background: var(--hud-surface-2);
  border: 1px solid var(--hud-line-strong);
  border-radius: var(--hud-radius, 8px);
  box-shadow: var(--hud-shadow, 0 14px 36px rgba(0, 0, 0, 0.45));
  z-index: 40;
  overflow: hidden;
}
.sd-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: var(--hud-accent-soft);
  border-bottom: 1px solid var(--hud-line);
  font-size: 12px;
  color: var(--hud-text);
}
.sd-summary {
  font-size: 11px;
  color: var(--hud-muted);
  white-space: nowrap;
}
.sd-body {
  overflow: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sd-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.sd-group-title {
  font-size: 11px;
  font-weight: 700;
  color: #7dd3fc;
  padding: 2px 6px;
}
.sd-item {
  width: 100%;
  text-align: left;
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid rgba(255, 255, 255, 0.06);
  border-radius: 6px;
  padding: 7px 9px;
  color: inherit;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.sd-item:hover {
  background: var(--hud-accent-soft);
  border-color: var(--hud-line-strong);
}
.sd-item-top {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}
.sd-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--hud-text);
  white-space: nowrap;
}
.sd-key {
  font-size: 11px;
  color: var(--hud-info);
  background: var(--hud-surface-inset);
  padding: 1px 5px;
  border-radius: 3px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sd-key.file-key {
  max-width: 68%;
}
.sd-val {
  margin-left: auto;
  font-size: 12px;
  color: var(--hud-accent);
  font-weight: 600;
  white-space: nowrap;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sd-item-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--hud-muted);
  min-width: 0;
}
.sd-desc,
.sd-path {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sd-badge {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  flex-shrink: 0;
}
.sd-badge.card {
  background: var(--hud-accent-soft);
  color: var(--hud-accent);
}
.sd-badge.rt {
  background: rgba(56, 189, 248, 0.16);
  color: #38bdf8;
}
.sd-badge.ros {
  background: rgba(56, 189, 248, 0.16);
  color: #38bdf8;
}
.sd-badge.biz {
  background: rgba(168, 85, 247, 0.18);
  color: #c084fc;
}
.sd-badge.edit {
  background: rgba(34, 197, 94, 0.16);
  color: #4ade80;
}
.sd-badge.ro {
  background: rgba(148, 163, 184, 0.16);
  color: #94a3b8;
}
.sd-badge.legacy {
  background: rgba(245, 158, 11, 0.16);
  color: #fbbf24;
}
.sd-empty {
  padding: 14px 8px;
  text-align: center;
  font-size: 12px;
  color: #8b9a90;
}
.card-top-right {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.card-match-pill {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 10px;
  background: rgba(56, 189, 248, 0.2);
  color: #7dd3fc;
  font-weight: 600;
}
.quick-card.dimmed {
  opacity: 0.45;
}
.cross-hint {
  margin-top: 8px;
  padding: 10px 12px;
  border-radius: 6px;
  background: rgba(56, 189, 248, 0.08);
  border: 1px solid rgba(56, 189, 248, 0.24);
  font-size: 12px;
  color: #cbd5e1;
}
.link-btn {
  background: none;
  border: none;
  padding: 0;
  color: #38bdf8;
  cursor: pointer;
  font-size: 12px;
  text-decoration: underline;
}
.restart-banner {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-radius: 8px;
  background: rgba(245, 158, 11, 0.14);
  border: 1px solid rgba(245, 158, 11, 0.45);
  font-size: 13px;
  color: #fde68a;
}
.banner-text {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.tabs-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.tab-filters {
  display: flex;
  align-items: center;
  gap: 12px;
}
.lock-hint {
  font-size: 12px;
  color: #fbbf24;
}
.layout {
  display: grid;
  grid-template-columns: minmax(380px, 1.25fr) minmax(320px, 0.95fr);
  gap: 16px;
  align-items: start;
}
.left-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.preview {
  position: sticky;
  top: 0;
  height: clamp(380px, calc(100vh - 180px), 620px);
  min-width: 0;
}
@media (max-width: 1080px) {
  .layout {
    grid-template-columns: 1fr;
  }
  .preview {
    position: static;
    height: 380px;
  }
}
@media (max-width: 767px) {
  .params {
    padding: 10px 10px 24px;
    -webkit-overflow-scrolling: touch;
  }
  .global-search-box,
  .search-input {
    width: 100%;
  }
  .search-dropdown {
    left: 0;
    right: 0;
    width: auto;
  }
}
.cards-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 1280px) {
  .cards-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.quick-card {
  min-width: 0;
  text-align: left;
  background: var(--hud-panel);
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius, 8px);
  padding: 10px 12px;
  color: inherit;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: border-color 0.15s, background 0.15s;
}
.quick-card:hover {
  border-color: var(--hud-line-strong);
  background: var(--hud-surface-hover);
}
.quick-card.active {
  border-color: var(--hud-accent);
  background: var(--hud-accent-soft);
  box-shadow: 0 0 0 1px var(--hud-line-strong);
}
.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
}
.card-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--hud-text);
}
.card-id {
  font-size: 10px;
  color: var(--hud-muted);
  background: var(--hud-surface-inset);
  padding: 1px 5px;
  border-radius: 3px;
}
.card-sub {
  margin: 0;
  font-size: 11px;
  color: var(--hud-muted);
  line-height: 1.35;
}
.card-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 2px;
  padding-top: 6px;
  border-top: 1px solid var(--hud-line);
}
.metric {
  display: flex;
  flex-direction: column;
  min-width: 60px;
}
.m-label {
  font-size: 10px;
  color: var(--hud-muted);
}
.m-val {
  font-size: 12px;
  color: var(--hud-accent);
}
.advanced-wrap {
  width: 100%;
}
.restart-progress {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.muted-small {
  margin: 0;
  font-size: 12px;
  color: #94a3b8;
}
.empty-drawer {
  color: #8b9a90;
  text-align: center;
  padding: 32px 0;
  font-size: 13px;
}
.backup-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid var(--hud-line, rgba(182, 255, 59, 0.16));
}
.backup-meta {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.backup-top {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}
.b-tag {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
}
.b-tag.file {
  background: rgba(56, 189, 248, 0.16);
  color: #38bdf8;
}
.b-tag.rt {
  background: rgba(34, 197, 94, 0.16);
  color: #4ade80;
}
.b-time,
.b-sum {
  font-size: 11px;
  color: #94a3b8;
}
.log-card {
  padding: 8px 10px;
  margin-bottom: 8px;
  border-radius: var(--hud-radius-sm, 6px);
  background: var(--hud-surface-inset);
  border: 1px solid var(--hud-line);
}
.log-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
}
.log-act {
  font-weight: 600;
  color: var(--hud-accent);
}
.log-time {
  margin-left: auto;
  font-size: 11px;
  color: var(--hud-muted);
}
.log-pre {
  margin: 6px 0 0;
  white-space: pre-wrap;
  font-size: 11px;
  color: var(--hud-text-2);
}
</style>
