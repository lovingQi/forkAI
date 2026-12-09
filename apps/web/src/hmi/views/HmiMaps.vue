<template>
  <div class="maps" data-testid="hmi-maps">
    <!-- 密码锁定门控 -->
    <div v-if="needUnlock" class="lock">
      <HmiPasswordPad :message="lockMessage" :locked="locked" @submit="unlock" @cancel="router.push('/hmi')" />
    </div>

    <!-- 全屏车端地图编辑器 -->
    <MapEditor
      v-else-if="editingDoc"
      mode="vehicle"
      :vehicle-map-name="editingDoc.name"
      :name="editingDoc.displayName"
      :is-active-map="editingDoc.isConfigured || editingDoc.isLoaded"
      :map="editingDoc.data"
      touch-ui
      @saved="onVehicleMapSaved"
      @back="closeVehicleEditor"
    />

    <!-- 建图与草稿视图 -->
    <div v-else-if="activeTab === 'mapping'" class="mapping-shell">
      <header class="sub-head">
        <button
          type="button"
          class="hmi-btn ghost back-btn"
          data-testid="back-to-vehicle-maps"
          @click="activeTab = 'vehicle'; void refreshVehicleMaps()"
        >
          <HmiIcon name="back" :size="18" />
          <span>返回车端地图</span>
        </button>
        <div class="sub-title">
          <strong>新建地图与建图草稿</strong>
          <span>建图完成后可将 2D 草稿发布到车端正式地图，或将 3D 工程以运行地图发布到车端 projects 目录</span>
        </div>
      </header>
      <div v-if="banner.text" class="notice-bar" :class="banner.tone" data-testid="mapping-status-banner">
        <span>{{ banner.text }}</span>
        <button type="button" class="banner-close" @click="banner.text = ''">×</button>
      </div>
      <div class="mapping-body">
        <MappingView touch-ui show-publish @publish="openPublishModal" />
      </div>
    </div>

    <!-- 主视图：车端正式地图缩略图列表 -->
    <div v-else class="library-shell" data-testid="vehicle-map-library">
      <header class="lib-head">
        <div class="head-left">
          <div class="title-line">
            <HmiIcon name="map" :size="24" class="title-ico" />
            <h2>车端地图</h2>
            <span class="sync-badge" :class="syncBadge.tone" data-testid="map-sync-badge">
              {{ syncBadge.text }}
            </span>
          </div>
          <div class="sub-line">
            <span>当前配置：<strong class="hmi-mono" data-testid="configured-map-name">{{ configuredName || '未配置' }}</strong></span>
            <span class="dot-sep">·</span>
            <span>车端已载：<strong class="hmi-mono" data-testid="loaded-map-name">{{ loadedNameDisplay }}</strong></span>
            <span class="dot-sep">·</span>
            <span class="dir-path hmi-mono" :title="mapDir">{{ mapDir }}</span>
          </div>
        </div>

        <div class="head-actions">
          <button
            type="button"
            class="hmi-btn ghost head-btn"
            data-testid="tab-mapping-drafts"
            @click="activeTab = 'mapping'"
          >
            建图草稿<span v-if="draftCount > 0" class="count-tag">{{ draftCount }}</span>
          </button>
          <button
            type="button"
            class="hmi-btn ghost head-btn"
            data-testid="refresh-vehicle-maps"
            :disabled="loadingList"
            @click="refreshVehicleMaps"
          >
            {{ loadingList ? '刷新中...' : '刷新' }}
          </button>
          <button
            type="button"
            class="hmi-btn primary head-btn"
            data-testid="hmi-maps-new"
            @click="activeTab = 'mapping'"
          >
            ＋ 新建地图
          </button>
        </div>
      </header>

      <!-- 配置与车端加载不一致提示条 -->
      <div v-if="listResp?.syncState === 'mismatch'" class="notice-bar warn" data-testid="map-mismatch-banner">
        <span>
          <strong>map.json（{{ configuredName }}）</strong>与车端当前内存地图（<strong>{{ listResp.loadedName }}</strong>）不一致，建议立即重载刷新缓存。
        </span>
        <button
          type="button"
          class="hmi-btn primary sm-btn"
          :disabled="!!activatingName"
          @click="handleActivate(configuredName, true)"
        >
          按配置重载
        </button>
      </div>

      <!-- 切图 / 重载 / 提示反馈条 -->
      <div v-if="banner.text" class="notice-bar" :class="banner.tone" data-testid="map-status-banner">
        <span>{{ banner.text }}</span>
        <button type="button" class="banner-close" @click="banner.text = ''">×</button>
      </div>

      <!-- 目录缺失或空列表诊断态 -->
      <div v-if="listResp && !listResp.available" class="empty-state hmi-card" data-testid="map-dir-missing">
        <HmiIcon name="alert" :size="40" />
        <h3>未找到车端地图目录</h3>
        <p class="hmi-mono">{{ listResp.dir }}</p>
        <p class="empty-hint">请确认车端路径配置正确，或先在「建图草稿」中进行建图。</p>
        <div class="empty-btns">
          <button type="button" class="hmi-btn ghost" @click="refreshVehicleMaps">重试读取</button>
          <button type="button" class="hmi-btn primary" @click="activeTab = 'mapping'">前往建图</button>
        </div>
      </div>

      <div v-else-if="!loadingList && items.length === 0" class="empty-state hmi-card" data-testid="map-list-empty">
        <HmiIcon name="map" :size="40" />
        <h3>车端目录下暂无地图文件</h3>
        <p class="empty-hint">可点击右上角「＋ 新建地图」开始 2D/3D 建图并发布到车端目录。</p>
        <button type="button" class="hmi-btn primary" @click="activeTab = 'mapping'">＋ 新建地图</button>
      </div>

      <!-- 可上下滚动的车端地图缩略图卡片列表 -->
      <div v-else class="card-scroll" data-testid="vehicle-map-list">
        <div class="card-grid">
          <article
            v-for="item in items"
            :key="item.name"
            class="map-card hmi-card"
            :class="{
              selected: selectedName === item.name,
              active: item.isConfigured || item.isLoaded,
              invalid: !item.valid
            }"
            data-testid="vehicle-map-card"
            :data-map-name="item.name"
            @click="onCardTap(item)"
            @dblclick="openVehicleEditor(item)"
          >
            <!-- 缩略图区域 -->
            <div class="thumb-box">
              <img
                v-if="thumbUrls[item.name]"
                :src="thumbUrls[item.name]"
                :alt="item.displayName"
                class="thumb-img"
                draggable="false"
              />
              <div v-else class="thumb-placeholder">
                <HmiIcon name="map" :size="30" />
                <span>{{ item.valid ? '缩略图加载中...' : '地图文件异常' }}</span>
              </div>

              <!-- 状态角标 -->
              <div class="badge-stack">
                <span v-if="item.isConfigured && item.isLoaded" class="card-badge ok">当前使用</span>
                <span v-else-if="item.isConfigured && !listResp?.vehicleOnline" class="card-badge ok">当前配置</span>
                <span v-else-if="item.isConfigured" class="card-badge warn">已配置 · 待重载</span>
                <span v-else-if="item.isLoaded" class="card-badge info">车端运行中</span>
                <span v-if="!item.valid" class="card-badge danger">格式异常</span>
              </div>

              <span v-if="item.valid" class="dbl-hint">双击进入编辑</span>
            </div>

            <!-- 地图信息区 -->
            <div class="card-body">
              <div class="card-title-row">
                <strong class="card-name" :title="item.displayName">{{ item.displayName }}</strong>
                <span class="card-size hmi-num">{{ formatDims(item) }}</span>
              </div>
              <div class="card-meta">
                <span class="hmi-mono">{{ item.name }}</span>
                <span>点位 {{ item.pointCount }} · 安全区 {{ item.areaCount }}</span>
              </div>
              <div class="card-meta sub">
                <span>障碍点 {{ formatCount(item.numPoints) }} · 分辨率 {{ item.mapRes }}{{ item.unit }}</span>
                <span>{{ formatTime(item.updatedAt) }}</span>
              </div>

              <!-- 底部大号触控按钮栏（正式地图不提供删除，防现场误删） -->
              <div class="card-actions" @click.stop @dblclick.stop>
                <template v-if="item.isConfigured && (item.isLoaded || !listResp?.vehicleOnline)">
                  <span class="active-tag">
                    <HmiIcon name="check" :size="15" />
                    <span>{{ item.isLoaded ? '当前生效' : '已配置' }}</span>
                  </span>
                  <button
                    v-if="listResp?.vehicleOnline"
                    type="button"
                    class="hmi-btn ghost card-btn"
                    data-testid="map-reload-btn"
                    :disabled="!item.valid || activatingName === item.name"
                    @click="handleActivate(item.name, true)"
                  >
                    {{ activatingName === item.name ? '重载中...' : '重载缓存' }}
                  </button>
                </template>
                <button
                  v-else
                  type="button"
                  class="hmi-btn primary card-btn"
                  data-testid="map-activate-btn"
                  :disabled="!item.valid || !!activatingName"
                  @click="confirmAndActivate(item)"
                >
                  {{ activatingName === item.name ? '切换中...' : '设为当前地图' }}
                </button>

                <button
                  type="button"
                  class="hmi-btn ghost card-btn"
                  data-testid="map-edit-btn"
                  :disabled="!item.valid || openingEditorName === item.name"
                  @click="openVehicleEditor(item)"
                >
                  <HmiIcon name="edit" :size="16" />
                  <span>{{ openingEditorName === item.name ? '打开中...' : '编辑' }}</span>
                </button>
              </div>
            </div>
          </article>
        </div>
      </div>
    </div>

    <!-- 建图草稿一键发布到车端地图弹窗（2D UMCL / 3D 运行地图） -->
    <div v-if="publishDraft" class="modal-mask" @click.self="publishDraft = null">
      <div class="modal-card hmi-card" data-testid="publish-draft-modal">
        <h3>{{ publishDraft.dimension === '3d' ? '发布 3D 运行地图到车端' : '发布草稿到车端正式地图' }}</h3>
        <p v-if="publishDraft.dimension === '3d'" class="modal-sub">
          将 3D 工程「{{ publishDraft.name }}」以不含 MCAP 的 schema 2 运行地图写入车端 projects 目录（不改动定位开关）。
        </p>
        <p v-else class="modal-sub">
          将 2D 建图草稿「{{ publishDraft.name }}」导出为 UMCL 正式地图文件并写入车端目录。
        </p>
        <label class="field">
          <span>{{ publishDraft.dimension === '3d' ? '部署资产目录名（字母、数字、._-）' : '目标地图文件名（自动补齐 .json）' }}</span>
          <input
            data-testid="publish-target-name"
            v-model="publishTargetName"
            :placeholder="publishDraft.dimension === '3d' ? '例如 warehouse-3d-v1' : '例如 warehouse-new.json'"
            @input="publishError = ''"
          />
        </label>
        <label class="check-line">
          <input type="checkbox" v-model="publishActivate" />
          <span>{{ publishDraft.dimension === '3d' ? '发布后原子更新 projects/map.json 选择索引' : '发布后立即设为当前地图并刷新车端缓存' }}</span>
        </label>
        <p v-if="publishError" class="modal-err" data-testid="publish-draft-error">{{ publishError }}</p>
        <div class="modal-foot">
          <button type="button" class="hmi-btn ghost" @click="publishDraft = null; publishError = ''">取消</button>
          <button
            type="button"
            class="hmi-btn primary"
            data-testid="publish-draft-confirm"
            :disabled="publishing || !publishTargetName.trim()"
            @click="confirmPublishDraft"
          >
            {{ publishing ? '发布中...' : '确认发布' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 首次触屏引导 -->
    <div v-if="guide && !needUnlock" class="guide">
      <div class="guide-card hmi-card">
        <span class="guide-ico"><HmiIcon name="map" :size="36" /></span>
        <h3>车端地图与触屏编辑</h3>
        <div class="tips">
          <span><strong>上下滑动</strong> 浏览车端全部地图缩略图并切换当前地图</span>
          <span><strong>双击卡片</strong> 直接进入地图编辑器（支持车位打点与可视化连线）</span>
          <span><strong>双指手势</strong> 在编辑器内自由缩放与平移</span>
        </div>
        <button type="button" class="hmi-btn primary guide-btn" @click="dismiss">我知道了</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import MappingView from '@/views/MappingView.vue'
import MapEditor from '@/components/mapping/MapEditor.vue'
import HmiPasswordPad from '@/hmi/components/HmiPasswordPad.vue'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import {
  activateVehicleMap,
  fetchVehicleMapThumbnailBlob,
  getVehicleMapDocument,
  listVehicleMaps,
  publish3dMappingDraft,
  publishMappingDraft,
  type VehicleMapDocument,
  type VehicleMapItem,
  type VehicleMapListResponse
} from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useMappingStore } from '@/stores/mapping'
import { useRobotStore } from '@/stores/robot'

const GUIDE_KEY = 'forkai_hmi_map_guide'
const router = useRouter()
const hmi = useHmiStore()
const robot = useRobotStore()
const mappingStore = useMappingStore()

const lockMessage = ref('')
const locked = ref(false)
const guide = ref(localStorage.getItem(GUIDE_KEY) !== '1')
const needUnlock = computed(() => hmi.settings.hasPassword && !hmi.canEdit)

const activeTab = ref<'vehicle' | 'mapping'>('vehicle')
const listResp = ref<VehicleMapListResponse | null>(null)
const loadingList = ref(false)
const selectedName = ref('')
const activatingName = ref('')
const openingEditorName = ref('')
const editingDoc = ref<VehicleMapDocument | null>(null)
const banner = reactive<{ text: string; tone: 'ok' | 'warn' | 'danger' }>({ text: '', tone: 'ok' })

const publishDraft = ref<{ projectId: string; name: string; dimension?: string } | null>(null)
const publishTargetName = ref('')
const publishActivate = ref(false)
const publishing = ref(false)
const publishError = ref('')

// 缩略图 Blob URL 缓存（带签名防过期，带代次防并发竞态，卸载时统一 revoke）
const thumbUrls = reactive<Record<string, string>>({})
const thumbSigs = new Map<string, string>()
let thumbLoadGen = 0
let isUnmounted = false

// 触屏双击识别
let lastTapName = ''
let lastTapAt = 0

const items = computed(() => listResp.value?.items || [])
const configuredName = computed(() => listResp.value?.configuredName || '')
const mapDir = computed(() => listResp.value?.dir || '/usr/local/urobot/params/map')
const draftCount = computed(() => mappingStore.maps?.length || 0)
const loadedNameDisplay = computed(() => {
  if (!listResp.value?.vehicleOnline) return '车端离线'
  return listResp.value.loadedName || robot.mapName || '-'
})

const syncBadge = computed(() => {
  const st = listResp.value?.syncState
  if (st === 'synced') return { text: '已与车端同步', tone: 'ok' }
  if (st === 'mismatch') return { text: '待重载同步', tone: 'warn' }
  if (st === 'config_only') return { text: '离线仅配置', tone: 'muted' }
  return { text: '读取中', tone: 'muted' }
})

function dismiss() {
  localStorage.setItem(GUIDE_KEY, '1')
  guide.value = false
}

async function unlock(password: string) {
  try {
    await hmi.verifyPassword(password)
    lockMessage.value = ''
    locked.value = false
    void refreshVehicleMaps()
    void mappingStore.refresh().catch(() => {})
  } catch (e: any) {
    if (e?.response?.data?.error === 'locked') {
      locked.value = true
      lockMessage.value = '密码错误次数过多，请稍后再试'
      return
    }
    lockMessage.value = '密码不正确'
  }
}

function revokeThumb(name: string) {
  const prev = thumbUrls[name]
  if (prev) {
    URL.revokeObjectURL(prev)
    delete thumbUrls[name]
  }
  thumbSigs.delete(name)
}

function revokeAllThumbs() {
  for (const name of Object.keys(thumbUrls)) {
    revokeThumb(name)
  }
}

async function loadThumbnails(mapItems: VehicleMapItem[]) {
  const gen = ++thumbLoadGen
  const theme = hmi.settings.theme === 'light' ? 'light' : 'dark'
  const alive = new Set(mapItems.map((i) => i.name))
  for (const existing of Object.keys(thumbUrls)) {
    if (!alive.has(existing)) revokeThumb(existing)
  }
  await Promise.all(
    mapItems.map(async (item) => {
      if (!item.valid) {
        revokeThumb(item.name)
        return
      }
      const ver = `${item.updatedAt}_${item.sizeBytes}`
      const sig = `${ver}:${theme}`
      if (thumbSigs.get(item.name) === sig && thumbUrls[item.name]) return
      try {
        const blob = await fetchVehicleMapThumbnailBlob(item.name, theme, ver)
        const nextUrl = URL.createObjectURL(blob)
        if (isUnmounted || gen !== thumbLoadGen) {
          URL.revokeObjectURL(nextUrl)
          return
        }
        revokeThumb(item.name)
        thumbUrls[item.name] = nextUrl
        thumbSigs.set(item.name, sig)
      } catch {
        /* 缩略图加载失败时保留占位 */
      }
    })
  )
}

async function refreshVehicleMaps() {
  if (needUnlock.value) return
  loadingList.value = true
  try {
    const resp = await listVehicleMaps()
    listResp.value = resp
    if (!selectedName.value && resp.items.length) {
      selectedName.value = resp.configuredName || resp.items[0].name
    }
    void loadThumbnails(resp.items)
  } catch (err: any) {
    banner.tone = 'danger'
    banner.text = err?.response?.data?.message || err?.response?.data?.error || '读取车端地图列表失败'
  } finally {
    loadingList.value = false
  }
}

function onCardTap(item: VehicleMapItem) {
  selectedName.value = item.name
  const now = Date.now()
  if (lastTapName === item.name && now - lastTapAt <= 360) {
    lastTapName = ''
    lastTapAt = 0
    void openVehicleEditor(item)
    return
  }
  lastTapName = item.name
  lastTapAt = now
}

async function confirmAndActivate(item: VehicleMapItem) {
  const switching = Boolean(configuredName.value && configuredName.value !== item.name)
  if (switching) {
    try {
      await ElMessageBox.confirm(
        `将把当前地图从「${configuredName.value}」切换为「${item.name}」，并刷新车端地图缓存与全部界面显示。切图后请确认车辆定位。`,
        '切换当前地图',
        {
          type: 'warning',
          confirmButtonText: '确认切换',
          cancelButtonText: '取消'
        }
      )
    } catch {
      return
    }
  }
  await handleActivate(item.name, false)
}

async function handleActivate(name: string, isReload: boolean) {
  if (!name || activatingName.value) return
  activatingName.value = name
  try {
    const res = await activateVehicleMap(name)
    banner.tone = res.reloaded ? 'ok' : 'warn'
    banner.text =
      res.message ||
      (isReload ? `已重载地图「${name}」` : `已切换当前地图为「${name}」`)
    await refreshVehicleMaps()
    if (res.reloaded) {
      await robot.refreshMap(name)
    }
  } catch (err: any) {
    banner.tone = 'danger'
    banner.text = err?.response?.data?.message || err?.response?.data?.error || '切换地图失败'
  } finally {
    activatingName.value = ''
  }
}

async function openVehicleEditor(item: VehicleMapItem) {
  if (!item.valid || openingEditorName.value) return
  openingEditorName.value = item.name
  try {
    editingDoc.value = await getVehicleMapDocument(item.name)
  } catch (err: any) {
    banner.tone = 'danger'
    banner.text = err?.response?.data?.message || err?.response?.data?.error || '打开地图编辑失败'
  } finally {
    openingEditorName.value = ''
  }
}

async function onVehicleMapSaved(payload: { name: string; reloaded?: boolean; savedAs?: boolean }) {
  if (payload.reloaded) {
    banner.tone = 'ok'
    banner.text = `地图「${payload.name}」已保存并刷新车端缓存`
  }
  await refreshVehicleMaps()
}

function closeVehicleEditor() {
  editingDoc.value = null
  void refreshVehicleMaps()
}

function openPublishModal(draft: { projectId: string; name: string; dimension?: string }) {
  publishDraft.value = draft
  publishError.value = ''
  if (draft.dimension === '3d') {
    const cleaned = draft.name
      .replace(/[^A-Za-z0-9._-]+/g, '-')
      .replace(/\.{2,}/g, '-')
      .replace(/^[^A-Za-z0-9]+/, '')
      .replace(/-+$/g, '')
      .slice(0, 64)
    const valid =
      /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(cleaned) &&
      !cleaned.includes('..') &&
      cleaned.toLowerCase() !== 'map.json'
    publishTargetName.value = valid ? cleaned : draft.projectId
  } else {
    const safeBase = draft.name.replace(/[\\/]+/g, '_').replace(/\.json$/i, '').trim() || draft.projectId
    publishTargetName.value = `${safeBase}.json`
  }
  publishActivate.value = false
}

async function confirmPublishDraft() {
  if (!publishDraft.value || !publishTargetName.value.trim()) return
  publishing.value = true
  publishError.value = ''
  try {
    if (publishDraft.value.dimension === '3d') {
      const res = await publish3dMappingDraft({
        draftId: publishDraft.value.projectId,
        assetId: publishTargetName.value.trim(),
        overwrite: false,
        activate: publishActivate.value
      })
      publishDraft.value = null
      banner.tone = 'ok'
      banner.text = res.activated
        ? `已发布 3D 运行地图「${res.assetId}」并更新选择索引 ${res.relativeEntry}`
        : `已发布 3D 运行地图「${res.assetId}」到车端 projects 目录`
      ElMessage.success(banner.text)
      return
    }
    const res = await publishMappingDraft({
      draftId: publishDraft.value.projectId,
      targetName: publishTargetName.value.trim(),
      overwrite: false,
      activate: publishActivate.value
    })
    publishDraft.value = null
    activeTab.value = 'vehicle'
    if (publishActivate.value && res.activation?.succeed === false) {
      banner.tone = 'warn'
      banner.text = `已发布「${res.name}」，但设为当前地图失败：${res.reloadMessage || res.activation.message || '车端拒绝'}`
    } else if (publishActivate.value && !res.activation?.reloaded) {
      banner.tone = 'warn'
      banner.text = `已发布「${res.name}」并写入 map.json（车端离线，上线后生效）`
    } else {
      banner.tone = 'ok'
      banner.text = publishActivate.value
        ? `已发布「${res.name}」并设为当前地图`
        : `已发布「${res.name}」到车端地图目录`
    }
    await refreshVehicleMaps()
    if (res.activation?.reloaded) {
      await robot.refreshMap(res.name)
    }
  } catch (err: any) {
    const msg = err?.response?.data?.message || err?.response?.data?.error || '发布草稿失败'
    publishError.value = msg
    banner.tone = 'danger'
    banner.text = msg
  } finally {
    publishing.value = false
  }
}

function formatDims(item: VehicleMapItem): string {
  if (!item.widthM || !item.heightM) return '-'
  return `${item.widthM}m × ${item.heightM}m`
}

function formatCount(n: number): string {
  if (n >= 10000) return `${(n / 10000).toFixed(1)}万`
  return String(n || 0)
}

function formatTime(ms: number): string {
  if (!ms) return '-'
  const d = new Date(ms)
  const pad = (v: number) => String(v).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

watch(
  () => hmi.settings.theme,
  () => {
    if (listResp.value?.items?.length) {
      void loadThumbnails(listResp.value.items)
    }
  }
)

watch(
  () => [robot.mapVersion, robot.mapListVersion],
  () => {
    if (!editingDoc.value && activeTab.value === 'vehicle' && !needUnlock.value) {
      void refreshVehicleMaps()
    }
  }
)

onMounted(() => {
  if (!needUnlock.value) {
    void refreshVehicleMaps()
    void mappingStore.refresh().catch(() => {})
  }
})

onBeforeUnmount(() => {
  isUnmounted = true
  thumbLoadGen += 1
  revokeAllThumbs()
})
</script>

<style scoped>
.maps {
  height: 100%;
  min-height: 0;
  position: relative;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.library-shell,
.mapping-shell {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 16px 20px;
  gap: 14px;
  overflow: hidden;
}

.mapping-shell {
  padding: 0;
  gap: 0;
}

.sub-head {
  flex: 0 0 60px;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 18px;
  background: var(--hmi-surface-1);
  border-bottom: 1px solid var(--hmi-line);
}

.back-btn {
  min-height: 42px;
  padding: 0 14px;
  gap: 6px;
}

.sub-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.sub-title strong {
  font-size: 17px;
  font-weight: 800;
}

.sub-title span {
  font-size: 13px;
  color: var(--hmi-muted);
}

.mapping-body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.lib-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.head-left {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.title-line {
  display: flex;
  align-items: center;
  gap: 10px;
}

.title-ico {
  color: var(--hmi-accent);
}

.title-line h2 {
  margin: 0;
  font-size: 24px;
  font-weight: 800;
}

.sync-badge {
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
}

.sync-badge.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.sync-badge.warn {
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

.sync-badge.muted {
  background: var(--hmi-surface-1);
  color: var(--hmi-muted);
  border: 1px solid var(--hmi-line);
}

.sub-line {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--hmi-muted);
  flex-wrap: wrap;
}

.sub-line strong {
  color: var(--hmi-text);
}

.dot-sep {
  opacity: 0.5;
}

.dir-path {
  max-width: 280px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.head-btn {
  min-height: 46px;
  padding: 0 16px;
  font-size: 15px;
}

.count-tag {
  margin-left: 6px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 12px;
  font-weight: 800;
}

.notice-bar {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 11px 16px;
  border-radius: 12px;
  font-size: 14px;
  font-weight: 600;
}

.notice-bar.ok {
  background: var(--hmi-ok-soft);
  border: 1px solid rgba(5, 150, 105, 0.3);
  color: var(--hmi-ok);
}

.notice-bar.warn {
  background: var(--hmi-warn-soft);
  border: 1px solid rgba(217, 119, 6, 0.35);
  color: var(--hmi-warn);
}

.notice-bar.danger {
  background: var(--hmi-danger-soft);
  border: 1px solid rgba(220, 38, 38, 0.35);
  color: var(--hmi-danger);
}

.sm-btn {
  min-height: 38px;
  padding: 0 14px;
  font-size: 14px;
}

.banner-close {
  border: none;
  background: transparent;
  color: inherit;
  font-size: 20px;
  cursor: pointer;
}

.card-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  -webkit-overflow-scrolling: touch;
  padding-right: 4px;
}

.card-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  padding-bottom: 16px;
}

.map-card {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 2px solid var(--hmi-line);
  transition: border-color 0.16s ease, transform 0.12s ease;
  cursor: pointer;
}

.map-card.selected {
  border-color: var(--hmi-accent);
}

.map-card.active {
  border-color: var(--hmi-ok);
}

.map-card.invalid {
  opacity: 0.72;
}

.thumb-box {
  position: relative;
  width: 100%;
  aspect-ratio: 420 / 230;
  background: var(--hmi-surface-inset);
  overflow: hidden;
  border-bottom: 1px solid var(--hmi-line);
}

.thumb-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.thumb-placeholder {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--hmi-muted);
  font-size: 14px;
}

.badge-stack {
  position: absolute;
  top: 10px;
  left: 10px;
  display: flex;
  gap: 6px;
}

.card-badge {
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 800;
  backdrop-filter: blur(6px);
}

.card-badge.ok {
  background: rgba(5, 150, 105, 0.92);
  color: #ffffff;
}

.card-badge.warn {
  background: rgba(217, 119, 6, 0.92);
  color: #ffffff;
}

.card-badge.info {
  background: rgba(29, 78, 216, 0.9);
  color: #ffffff;
}

.card-badge.danger {
  background: rgba(220, 38, 38, 0.92);
  color: #ffffff;
}

.dbl-hint {
  position: absolute;
  right: 10px;
  bottom: 8px;
  padding: 3px 9px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.72);
  color: #e2e8f0;
  font-size: 12px;
  font-weight: 600;
}

.card-body {
  padding: 14px 16px 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.card-title-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.card-name {
  font-size: 19px;
  font-weight: 800;
  color: var(--hmi-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.card-size {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-accent);
  white-space: nowrap;
}

.card-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
  color: var(--hmi-text-2);
}

.card-meta.sub {
  font-size: 12px;
  color: var(--hmi-muted);
}

.card-actions {
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 10px;
}

.card-btn {
  min-height: 44px;
  padding: 0 14px;
  font-size: 14px;
  gap: 6px;
}

.card-actions > .card-btn:first-child {
  flex: 1;
}

.active-tag {
  flex: 1;
  min-height: 44px;
  padding: 0 12px;
  border-radius: 12px;
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 800;
}

.empty-state {
  margin: auto;
  width: min(520px, 92%);
  padding: 32px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 12px;
  color: var(--hmi-muted);
}

.empty-state h3 {
  margin: 0;
  font-size: 20px;
  color: var(--hmi-text);
}

.empty-hint {
  margin: 0;
  font-size: 14px;
}

.empty-btns {
  display: flex;
  gap: 12px;
  margin-top: 6px;
}

.modal-mask {
  position: absolute;
  inset: 0;
  background: rgba(6, 10, 19, 0.72);
  display: grid;
  place-items: center;
  z-index: 20;
  padding: 20px;
}

.modal-card {
  width: min(500px, 94%);
  padding: 24px 26px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.modal-card h3 {
  margin: 0;
  font-size: 20px;
  font-weight: 800;
}

.modal-sub {
  margin: 0;
  font-size: 14px;
  color: var(--hmi-muted);
  line-height: 1.5;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-text-2);
}

.field input {
  height: 44px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid var(--hmi-line-strong);
  background: var(--hmi-surface-1);
  color: var(--hmi-text);
  font-size: 15px;
}

.check-line {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 15px;
  font-weight: 700;
}

.check-line input {
  width: 20px;
  height: 20px;
}

.modal-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.modal-err {
  margin: 0;
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(239, 68, 68, 0.14);
  border: 1px solid rgba(239, 68, 68, 0.45);
  color: #f87171;
  font-size: 14px;
  line-height: 1.4;
}

.lock,
.guide {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: var(--hmi-canvas);
  z-index: 15;
}

.guide {
  background: rgba(6, 10, 19, 0.78);
}

.guide-card {
  width: min(540px, 92%);
  padding: 28px 32px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 18px;
  text-align: center;
}

.guide-ico {
  width: 72px;
  height: 72px;
  border-radius: 22px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  display: grid;
  place-items: center;
}

.guide-card h3 {
  margin: 0;
  font-size: 24px;
  font-weight: 800;
}

.tips {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.tips span {
  padding: 12px 16px;
  border-radius: 14px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  font-size: 17px;
  color: var(--hmi-text-2);
}

.tips strong {
  color: var(--hmi-accent);
  margin-right: 8px;
}

.guide-btn {
  min-width: 200px;
}

@media (max-width: 960px) {
  .card-grid {
    grid-template-columns: 1fr;
  }
}
</style>
