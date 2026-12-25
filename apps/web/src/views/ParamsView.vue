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
        <el-input
          v-if="activeTab !== 'advanced'"
          v-model="searchText"
          size="small"
          clearable
          placeholder="搜索中文名 / 参数 key..."
          class="search-input"
        />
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
            :class="{ active: selectedCardId === card.id }"
            :data-card-id="card.id"
            @click="selectCard(card)"
          >
            <div class="card-top">
              <span class="card-title">{{ card.title }}</span>
              <code class="card-id">{{ card.id }}</code>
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
            @draft="onQuickDraft"
            @submit="saveQuick"
            @focus="(f) => (focus = f)"
            @open-file="jumpToFile"
          />
        </div>
      </div>

      <VehicleParamView
        class="preview"
        :sections="sections"
        :drafts="drafts"
        :file-drafts="fileDrafts"
        :ros-lasers="rosLasers"
        :focus="focus"
      />
    </div>

    <!-- 视图 2：现场实施/运维常用参数分组 + 右侧 3D 预览 -->
    <div v-else-if="activeTab === 'groups'" class="layout">
      <div class="left-col">
        <el-collapse v-model="openGroups" class="list">
          <el-collapse-item
            v-for="card in quickCards"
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
            v-for="name in extraEditableSections"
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
      </div>

      <VehicleParamView
        class="preview"
        :sections="sections"
        :drafts="drafts"
        :file-drafts="fileDrafts"
        :ros-lasers="rosLasers"
        :focus="focus"
      />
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
      width="460px"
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
    <el-drawer v-model="backupOpen" title="备份与恢复" size="480px">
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
    <el-drawer v-model="logOpen" title="修改记录" size="520px">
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
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ParamEditor from '@/components/ParamEditor.vue'
import QuickFieldEditor, { type QuickSubmitPayload } from '@/components/QuickFieldEditor.vue'
import ParamFileExplorer from '@/components/ParamFileExplorer.vue'
import VehicleParamView from '@/components/vehicle/VehicleParamView.vue'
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
  type ParamBackupItem,
  type ParamSection,
  type ParamSectionMeta,
  type PendingRestartState,
  type QuickCard,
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

function toggleEdit() {
  editing.value = !editing.value
  if (!editing.value) {
    drafts.value = {}
    fileDrafts.value = {}
  }
}

function selectCard(card: QuickCard) {
  selectedCardId.value = card.id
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

function jumpToFile(path: string) {
  jumpFilePath.value = path
  activeTab.value = 'advanced'
  explorerRef.value?.openFile(path)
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
  load().catch((e) => ElMessage.error(consoleErrorMessage(e)))
})

onBeforeUnmount(() => {
  clearPoll()
})
</script>

<style scoped>
.params {
  height: 100%;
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
.search-input {
  width: 210px;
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
  grid-template-columns: minmax(420px, 1.25fr) minmax(340px, 0.95fr);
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
  height: 580px;
}
@media (max-width: 1020px) {
  .layout {
    grid-template-columns: 1fr;
  }
  .preview {
    position: static;
    height: 360px;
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
  text-align: left;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 8px;
  padding: 10px 12px;
  color: inherit;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: border-color 0.15s, background 0.15s;
}
.quick-card:hover {
  border-color: rgba(182, 255, 59, 0.35);
  background: rgba(255, 255, 255, 0.05);
}
.quick-card.active {
  border-color: #b6ff3b;
  background: rgba(182, 255, 59, 0.09);
  box-shadow: 0 0 0 1px rgba(182, 255, 59, 0.25);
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
  color: #f8fafc;
}
.card-id {
  font-size: 10px;
  color: #94a3b8;
  background: rgba(255, 255, 255, 0.06);
  padding: 1px 5px;
  border-radius: 3px;
}
.card-sub {
  margin: 0;
  font-size: 11px;
  color: var(--hud-muted, #8b9a90);
  line-height: 1.35;
}
.card-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 2px;
  padding-top: 6px;
  border-top: 1px solid rgba(255, 255, 255, 0.06);
}
.metric {
  display: flex;
  flex-direction: column;
  min-width: 60px;
}
.m-label {
  font-size: 10px;
  color: #94a3b8;
}
.m-val {
  font-size: 12px;
  color: #b6ff3b;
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
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.08);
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
  color: #b6ff3b;
}
.log-time {
  margin-left: auto;
  font-size: 11px;
  color: #94a3b8;
}
.log-pre {
  margin: 6px 0 0;
  white-space: pre-wrap;
  font-size: 11px;
  color: #cbd5e1;
}
</style>
