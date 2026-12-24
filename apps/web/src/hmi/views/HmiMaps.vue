<template>
  <div class="maps" data-testid="hmi-maps">
    <!-- 车载屏初始密码锁定门控 -->
    <div v-if="needUnlock" class="lock">
      <HmiPasswordPad
        :message="lockMessage"
        :locked="locked"
        @submit="unlock"
        @cancel="onCancelUnlock"
      />
    </div>

    <!-- 全屏车端地图编辑器 -->
    <MapEditor
      v-else-if="editingDoc"
      mode="vehicle"
      :vehicle-map-name="editingDoc.name"
      :vehicle-map-dimension="editingDoc.dimension || '2d'"
      :name="editingDoc.displayName"
      :is-active-map="editingDoc.isConfigured || editingDoc.isLoaded"
      :map="editingDoc.data"
      :transform="editingDoc.map2dFromLocalization"
      :touch-ui="props.touchUi"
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
          @click="openVehicleTab"
        >
          <HmiIcon v-if="props.kioskMode" name="back" :size="18" />
          <HmiIcon v-else name="map" :size="18" />
          <span>{{ props.kioskMode ? '返回车端地图' : '车端地图管理' }}</span>
        </button>
        <div class="sub-title">
          <strong>新建地图与建图工程</strong>
          <span>2D 发布为车端单文件，3D 发布为 schema 2 运行地图包（统一存放于车端地图目录）</span>
        </div>
        <div class="mode-switch" data-testid="loc-mode-switch">
          <button
            type="button"
            class="mode-btn"
            :class="{ on: localizationMode === '2d' }"
            data-testid="loc-mode-2d"
            :disabled="switchingMode"
            @click="switchLocalizationMode('2d')"
          >
            2D 定位
          </button>
          <button
            type="button"
            class="mode-btn"
            :class="{ on: localizationMode === '3d' }"
            data-testid="loc-mode-3d"
            :disabled="switchingMode"
            @click="switchLocalizationMode('3d')"
          >
            3D 定位
          </button>
        </div>
      </header>
      <div v-if="!props.kioskMode && !session.iAmHolder" class="notice-bar warn" data-testid="remote-site-hint">
        <span>当前未获取现场锁：可查看地图与建图状态；切换定位模式、编辑、切换或发布车端地图前请先点击右上角「现场解锁」。</span>
      </div>
      <div v-else-if="props.kioskMode && !session.iAmHolder" class="notice-bar warn" data-testid="kiosk-mapping-site-hint">
        <span>新建地图、导入或删除建图草稿需要先获取本屏控制权{{ session.siteHolderId ? '（当前由其他终端持有）' : '' }}。</span>
        <button
          type="button"
          class="hmi-btn primary sm-btn"
          data-testid="kiosk-mapping-take-site"
          :disabled="takingSite"
          @click="takeLocalSite"
        >
          {{ takingSite ? '获取中...' : session.siteHolderId ? '收回本屏控制权' : '获取本屏控制权' }}
        </button>
      </div>
      <div v-if="banner.text" class="notice-bar" :class="banner.tone" data-testid="mapping-status-banner">
        <span>{{ banner.text }}</span>
        <button type="button" class="banner-close" @click="banner.text = ''">×</button>
      </div>
      <div class="mapping-body">
        <MappingView :touch-ui="props.touchUi" show-publish @publish="openPublishModal" />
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
          <div class="mode-switch" data-testid="loc-mode-switch">
            <button
              type="button"
              class="mode-btn"
              :class="{ on: localizationMode === '2d' }"
              data-testid="loc-mode-2d"
              :disabled="switchingMode"
              @click="switchLocalizationMode('2d')"
            >
              2D 定位
            </button>
            <button
              type="button"
              class="mode-btn"
              :class="{ on: localizationMode === '3d' }"
              data-testid="loc-mode-3d"
              :disabled="switchingMode"
              @click="switchLocalizationMode('3d')"
            >
              3D 定位
            </button>
          </div>
          <button
            v-if="listResp?.vehicleOnline"
            type="button"
            class="hmi-btn ghost head-btn"
            data-testid="hmi-maps-auto-localize"
            :disabled="loc3dSwitchBusy || !!locSummary.blockAutoLocalizeReason"
            @click="hmi.openAutoLocalize(true)"
          >
            一键自动定位
          </button>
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
            @click="refreshVehicleMaps()"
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

      <!-- 远程客户端未获取现场锁提示 -->
      <div v-if="!props.kioskMode && !session.iAmHolder" class="notice-bar warn" data-testid="remote-site-hint">
        <span>当前未获取现场锁：可查看全部车端地图；切换定位模式、编辑或设为当前地图前请先点击右上角「现场解锁」。</span>
      </div>

      <!-- 定位模式与当前 map.json 不匹配提示条 -->
      <div
        v-if="configuredName && !configuredCompatible"
        class="notice-bar warn"
        data-testid="map-mode-mismatch-banner"
      >
        <span>
          当前为 <strong>{{ localizationMode === '3d' ? '3D' : '2D' }} 定位模式</strong>，但 <strong>map.json（{{ configuredName }}）</strong>与当前模式不匹配，请在下方选择对应的 {{ localizationMode === '3d' ? '3D' : '2D' }} 地图设为当前地图。
        </span>
      </div>

      <!-- 3D 定位状态条：正常简显「定位成功」/加载中简显「定位中」，异常展开具体阶段、说明与一键自动定位 -->
      <div
        v-if="localizationMode === '3d' && listResp?.vehicleOnline"
        class="loc3d-bar"
        data-testid="loc3d-status-bar"
      >
        <div class="loc3d-pills">
          <span class="loc3d-item">
            <span class="loc3d-label">地图安装</span>
            <span class="sync-badge" :class="loc3dInstallBadge.tone" data-testid="loc3d-install-badge">
              {{ loc3dInstallBadge.text }}
            </span>
          </span>
          <span class="loc3d-item">
            <span class="loc3d-label">定位状态</span>
            <span class="sync-badge" :class="locSummary.tone" data-testid="loc3d-tracking-badge">
              {{ locSummary.shortLabel }}
            </span>
          </span>
          <span v-if="loc3dActiveMapLabel" class="loc3d-meta">
            活动地图：<strong class="hmi-mono">{{ loc3dActiveMapLabel }}</strong>
            <template v-if="loc3dState && loc3dState.mapEpoch > 0"> · epoch {{ loc3dState.mapEpoch }}</template>
          </span>
          <button
            v-if="locSummary.showDetail && locSummary.canAutoLocalize"
            type="button"
            class="hmi-btn primary sm-btn"
            data-testid="loc3d-auto-localize-btn"
            :disabled="loc3dSwitchBusy || !!locSummary.blockAutoLocalizeReason"
            @click="hmi.openAutoLocalize(true)"
          >
            一键自动定位
          </button>
        </div>
        <div v-if="locSummary.showDetail" class="loc3d-detail" data-testid="loc3d-anomaly-detail">
          <span class="loc3d-err" :class="locSummary.tone" data-testid="loc3d-last-error">
            {{ locSummary.stageLabel }}：{{ locSummary.reason }}
          </span>
          <span v-if="locSummary.suggestion" class="loc3d-desc">
            {{ locSummary.suggestion }}
          </span>
        </div>
      </div>

      <!-- 索引未保存告警条：运行地图已切换，启动选择未保存 -->
      <div
        v-if="localizationMode === '3d' && loc3dIndexUnsaved"
        class="notice-bar warn"
        data-testid="map-index-unsaved-banner"
      >
        <span>
          运行地图已切换（<strong class="hmi-mono">{{ unsavedIndexTarget }}</strong>），但启动选择未保存，重启后不会自动加载该地图。
        </span>
        <button
          type="button"
          class="hmi-btn primary sm-btn"
          data-testid="retry-save-map-index"
          :disabled="savingIndex"
          @click="handleRetrySaveIndex"
        >
          {{ savingIndex ? '保存中...' : '重试保存启动选择' }}
        </button>
      </div>

      <!-- 配置与车端加载不一致提示条 -->
      <div v-if="listResp?.syncState === 'mismatch' && !loc3dSwitchBusy" class="notice-bar warn" data-testid="map-mismatch-banner">
        <span>
          <strong>map.json（{{ configuredName }}）</strong>与车端当前内存地图（<strong>{{ listResp.loadedName }}</strong>）不一致，建议立即重载刷新缓存。
        </span>
        <button
          type="button"
          class="hmi-btn primary sm-btn"
          :disabled="!!activatingName || loc3dSwitchBusy || !configuredCompatible"
          @click="handleActivate(configuredItemId, true)"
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
          <button type="button" class="hmi-btn ghost" @click="refreshVehicleMaps()">重试读取</button>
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
              invalid: !item.valid,
              incompatible: item.compatible === false
            }"
            data-testid="vehicle-map-card"
            :data-map-name="item.name"
            :data-map-dimension="item.dimension || '2d'"
            @click="onCardTap(item)"
            @dblclick="openVehicleEditor(item)"
          >
            <!-- 缩略图区域 -->
            <div class="thumb-box">
              <img
                v-if="thumbUrls[item.name]"
                :src="thumbUrls[item.name]"
                :alt="cardDisplayName(item)"
                class="thumb-img"
                draggable="false"
              />
              <div v-else class="thumb-placeholder">
                <HmiIcon name="map" :size="30" />
                <span>{{ item.valid ? '缩略图加载中...' : '地图文件异常' }}</span>
              </div>

              <!-- 状态角标 -->
              <div class="badge-stack">
                <span
                  class="card-badge dim"
                  :class="item.dimension === '3d' ? 'dim-3d' : 'dim-2d'"
                  data-testid="map-dimension-tag"
                >
                  {{ item.dimension === '3d' ? '3D' : '2D' }}
                </span>
                <span v-if="item.isConfigured && item.isLoaded" class="card-badge ok">当前使用</span>
                <span v-else-if="item.isConfigured && !listResp?.vehicleOnline" class="card-badge ok">当前配置</span>
                <span v-else-if="item.isConfigured" class="card-badge warn">已配置 · 待重载</span>
                <span v-else-if="item.isLoaded" class="card-badge info">车端运行中</span>
                <span
                  v-if="item.needsLoc3dReload"
                  class="card-badge warn"
                  data-testid="map-needs-3d-reload"
                >
                  变换待重载 3D
                </span>
                <span v-if="item.compatible === false" class="card-badge muted">模式不匹配</span>
                <span v-if="!item.valid" class="card-badge danger">格式异常</span>
              </div>

              <span v-if="item.valid" class="dbl-hint">双击进入编辑</span>
            </div>

            <!-- 地图信息区 -->
            <div class="card-body">
              <div class="card-title-row">
                <strong class="card-name" :title="cardDisplayName(item)">{{ cardDisplayName(item) }}</strong>
                <span class="card-size hmi-num">{{ formatDims(item) }}</span>
              </div>
              <div class="card-meta">
                <span class="hmi-mono">{{ item.mapEntry || item.name }}</span>
                <span>点位 {{ item.pointCount }} · 安全区 {{ item.areaCount }}</span>
              </div>
              <div class="card-meta sub">
                <span>
                  障碍点 {{ formatCount(item.numPoints) }} · 分辨率 {{ item.mapRes }}{{ item.unit }}
                  <template v-if="item.dimension === '3d' && item.pointcloudSizeBytes">
                    · 点云 {{ formatBytes(item.pointcloudSizeBytes) }}
                  </template>
                </span>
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
                    class="hmi-btn card-btn"
                    :class="item.needsLoc3dReload ? 'primary' : 'ghost'"
                    data-testid="map-reload-btn"
                    :disabled="!item.valid || item.compatible === false || activatingName === item.name || loc3dSwitchBusy"
                    @click="handleActivate(item.name, true, { reload3d: !!item.needsLoc3dReload })"
                  >
                    {{
                      activatingName === item.name
                        ? '重载中...'
                        : item.needsLoc3dReload
                          ? '重载 3D 地图'
                          : '重载缓存'
                    }}
                  </button>
                </template>
                <button
                  v-else
                  type="button"
                  class="hmi-btn primary card-btn"
                  data-testid="map-activate-btn"
                  :disabled="!item.valid || item.compatible === false || !!activatingName || loc3dSwitchBusy"
                  @click="confirmAndActivate(item)"
                >
                  {{
                    item.compatible === false
                      ? '模式不匹配'
                      : activatingName === item.name || (loc3dSwitchBusy && loc3dState?.targetMapEntry === (item.mapEntry || item.name))
                        ? '切换中...'
                        : '设为当前地图'
                  }}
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
          将 3D 工程「{{ publishDraft.name }}」以不含 MCAP 的 schema 2 运行地图写入车端地图目录（&lt;asset-id&gt;/）。
        </p>
        <p v-else class="modal-sub">
          将 2D 建图草稿「{{ publishDraft.name }}」导出为 UMCL 正式地图文件并写入车端地图目录。
        </p>
        <p v-if="publishModeMismatch" class="modal-err" data-testid="publish-mode-mismatch">
          当前车端定位模式为 {{ localizationMode === '3d' ? '3D' : '2D' }}，与待发布的 {{ publishDraft.dimension === '3d' ? '3D' : '2D' }} 地图不匹配；请先在顶部切换定位模式后再发布。
        </p>
        <label class="field">
          <span>{{ publishDraft.dimension === '3d' ? '部署资产目录名（字母、数字、._-）' : '目标地图文件名（自动补齐 .json）' }}</span>
          <input
            data-testid="publish-target-name"
            data-hmi-kb="ascii"
            v-model="publishTargetName"
            :placeholder="publishDraft.dimension === '3d' ? '例如 warehouse-3d-v1' : '例如 warehouse-new.json'"
            @input="publishError = ''"
          />
        </label>
        <label class="check-line">
          <input type="checkbox" v-model="publishActivate" />
          <span>{{ publishDraft.dimension === '3d' ? '发布后立即设为当前 3D 地图并更新 map.json' : '发布后立即设为当前地图并刷新车端缓存' }}</span>
        </label>
        <p v-if="publishError" class="modal-err" data-testid="publish-draft-error">{{ publishError }}</p>
        <div class="modal-foot">
          <button type="button" class="hmi-btn ghost" @click="publishDraft = null; publishError = ''">取消</button>
          <button
            type="button"
            class="hmi-btn primary"
            data-testid="publish-draft-confirm"
            :disabled="publishing || publishModeMismatch || !publishTargetName.trim()"
            @click="confirmPublishDraft"
          >
            {{ publishing ? '发布中...' : '确认发布' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 手机/PC 按需密码解锁浮层（不卸载底下的建图/编辑视图） -->
    <div v-if="showUnlockPad && !needUnlock" class="lock" data-testid="remote-unlock-overlay">
      <HmiPasswordPad
        :message="lockMessage"
        :locked="locked"
        @submit="unlock"
        @cancel="onCancelUnlock"
      />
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

    <!-- 非车载屏布局（如 PC/手机 /mapping 页）独立挂载一键自动定位弹窗（避开顶部软件急停栏） -->
    <HmiAutoLocalizeModal v-if="!props.kioskMode" below-header />
  </div>
</template>

<script setup lang="ts">
import { computed, markRaw, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import MappingView from '@/views/MappingView.vue'
import MapEditor from '@/components/mapping/MapEditor.vue'
import HmiPasswordPad from '@/hmi/components/HmiPasswordPad.vue'
import HmiAutoLocalizeModal from '@/hmi/components/HmiAutoLocalizeModal.vue'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import { evaluateLocalizationStatus } from '@/utils/localization'
import { extractMapDirName } from '@/utils/telemetry'
import {
  activateVehicleMap,
  fetchVehicleMapThumbnailBlob,
  getHmiSettings,
  getLocalizationState,
  getVehicleMapDocument,
  listVehicleMaps,
  publish3dMappingDraft,
  publishMappingDraft,
  saveVehicleMapIndex,
  setVehicleMapMode,
  type LocalizationMode,
  type VehicleMapDocument,
  type VehicleMapItem,
  type VehicleMapListResponse
} from '@/hmi/api/hmi'
import { consoleErrorMessage } from '@/api/console'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useMappingStore } from '@/stores/mapping'
import { useRobotStore, type LocalizationStateSnapshot } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'

const props = withDefaults(
  defineProps<{
    initialTab?: 'vehicle' | 'mapping'
    touchUi?: boolean
    kioskMode?: boolean
  }>(),
  {
    initialTab: 'vehicle',
    touchUi: true,
    kioskMode: true
  }
)

const GUIDE_KEY = 'forkai_hmi_map_guide'
const router = useRouter()
const hmi = useHmiStore()
const robot = useRobotStore()
const mappingStore = useMappingStore()
const session = useSessionStore()

const lockMessage = ref('')
const locked = ref(false)
const showUnlockPad = ref(false)
const guide = ref(props.kioskMode && localStorage.getItem(GUIDE_KEY) !== '1')
const needUnlock = computed(() => props.kioskMode && hmi.settings.hasPassword && !hmi.canEdit)

const activeTab = ref<'vehicle' | 'mapping'>(props.initialTab)
const listResp = ref<VehicleMapListResponse | null>(null)
const loadingList = ref(false)
const switchingMode = ref(false)
const takingSite = ref(false)
const selectedName = ref('')
const activatingName = ref('')
const openingEditorName = ref('')
const savingIndex = ref(false)
const editingDoc = ref<VehicleMapDocument | null>(null)
const banner = reactive<{ text: string; tone: 'ok' | 'warn' | 'danger' }>({ text: '', tone: 'ok' })

const polledLocState = ref<LocalizationStateSnapshot | null>(null)
const polledLocReceivedAt = ref(0)
const localUnsavedIndexTarget = ref('')
const pendingSwitchId = ref('')
const pendingSwitchTarget = ref('')
const pendingSwitchStartedAt = ref(0)
let locPollTimer: ReturnType<typeof setTimeout> | null = null
let locPollInFlight = false
let locPollOfflineCount = 0
const LOC3D_MAX_POLL_MS = 135_000
const LOC3D_MAX_OFFLINE_POLLS = 10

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
const configuredItemId = computed(() => {
  const hit = items.value.find((i) => i.isConfigured)
  return hit?.name || configuredName.value
})
const localizationMode = computed<LocalizationMode>(() =>
  listResp.value?.localizationMode === '3d' ? '3d' : '2d'
)
const configuredCompatible = computed(() => listResp.value?.configuredCompatible !== false)
const publishModeMismatch = computed(() => {
  if (!publishDraft.value) return false
  const draftDim: LocalizationMode = publishDraft.value.dimension === '3d' ? '3d' : '2d'
  return draftDim !== localizationMode.value
})
const mapDir = computed(() => listResp.value?.dir || '/usr/local/urobot/params/map')
const draftCount = computed(() => mappingStore.maps?.length || 0)
const loadedNameDisplay = computed(() => {
  if (!listResp.value?.vehicleOnline) return '车端离线'
  return listResp.value.loadedName || robot.mapName || '-'
})

const syncBadge = computed(() => {
  if (loadingList.value && !listResp.value) return { text: '读取中', tone: 'muted' }
  const st = listResp.value?.syncState
  if (st === 'synced') return { text: '已与车端同步', tone: 'ok' }
  if (st === 'mismatch') return { text: '待重载同步', tone: 'warn' }
  if (st === 'config_only') return { text: '离线仅配置', tone: 'muted' }
  if (st === 'partial') return { text: '待同步', tone: 'warn' }
  if (st === 'unknown') return { text: listResp.value?.vehicleOnline ? '未配置地图' : '车端离线', tone: 'muted' }
  return { text: '读取中', tone: 'muted' }
})

const loc3dState = computed<LocalizationStateSnapshot | null>(() => {
  const polled = polledLocState.value
  const live = robot.localizationState
  if (!polled) return live
  if (!live) return polled
  return robot.localizationStateReceivedAt > polledLocReceivedAt.value ? live : polled
})

const loc3dSwitchBusy = computed(() => {
  if (localizationMode.value !== '3d') return false
  const st = loc3dState.value
  return Boolean(pendingSwitchId.value || st?.mapLoading || st?.switchState === 'loading')
})

const loc3dIndexUnsaved = computed(() => {
  if (localUnsavedIndexTarget.value) return true
  const st = loc3dState.value
  return Boolean(st && st.switchState === 'index_save_failed' && !st.indexSaved)
})

const unsavedIndexTarget = computed(() => {
  if (localUnsavedIndexTarget.value) return localUnsavedIndexTarget.value
  const st = loc3dState.value
  return st?.targetMapEntry || listResp.value?.loadedName || robot.mapName || ''
})

const loc3dActiveMapLabel = computed(() => {
  const st = loc3dState.value
  if (!st) return ''
  return (
    extractMapDirName(st.activeMapPath) ||
    extractMapDirName(listResp.value?.loadedName || robot.mapName) ||
    st.activeMapName ||
    ''
  )
})

function cardDisplayName(item: VehicleMapItem): string {
  if (item.dimension === '3d') return item.name || extractMapDirName(item.mapEntry) || item.displayName
  return item.displayName || extractMapDirName(item.name) || item.name
}

const locSummary = computed(() =>
  evaluateLocalizationStatus({
    connected: Boolean(listResp.value?.vehicleOnline ?? robot.connected),
    localizationMode: localizationMode.value,
    localizationState: loc3dState.value,
    lastSuccessAtMs: robot.lastLocStateSuccessAtMs,
    score: robot.score,
    alarm: robot.alarm
  })
)

const loc3dInstallBadge = computed<{ text: string; tone: 'ok' | 'warn' | 'danger' | 'muted' }>(() => {
  const st = loc3dState.value
  if (!st || !st.available) {
    return listResp.value?.vehicleOnline ? { text: '状态未知', tone: 'warn' } : { text: '未连接', tone: 'muted' }
  }
  if (st.mapLoading || st.switchState === 'loading' || pendingSwitchId.value) {
    return { text: '3D 地图加载中...', tone: 'warn' }
  }
  if (st.phaseName === 'ERROR' || st.phase === 100 || st.switchState === 'error') {
    return { text: '定位异常', tone: 'danger' }
  }
  if (st.switchState === 'failed' || st.switchState === 'timeout' || st.lastMapError) {
    return { text: '加载失败', tone: 'danger' }
  }
  if (
    localUnsavedIndexTarget.value ||
    st.switchState === 'index_save_failed' ||
    (st.mapReady && st.switchState === 'succeeded' && !st.indexSaved)
  ) {
    return { text: '已生效 · 启动选择未保存', tone: 'warn' }
  }
  if (st.mapReady) {
    return { text: '地图已生效', tone: 'ok' }
  }
  return { text: '等待地图', tone: 'muted' }
})

function stopLoc3dPolling() {
  if (locPollTimer !== null) {
    clearTimeout(locPollTimer)
    locPollTimer = null
  }
}

function finishPendingSwitch(tone: 'ok' | 'warn' | 'danger', text: string) {
  pendingSwitchId.value = ''
  pendingSwitchTarget.value = ''
  pendingSwitchStartedAt.value = 0
  locPollOfflineCount = 0
  activatingName.value = ''
  stopLoc3dPolling()
  banner.tone = tone
  banner.text = text
}

async function pollLoc3dOnce(refresh = true) {
  if (isUnmounted || locPollInFlight) return
  locPollInFlight = true
  try {
    const resp = await getLocalizationState(refresh)
    if (isUnmounted) return
    if (resp?.state) {
      polledLocState.value = resp.state
      polledLocReceivedAt.value = Date.now()
      robot.recordLocalizationState(resp.state)
    }
    const st = resp?.state
    const trackedId = pendingSwitchId.value

    // 客户端轮询超时兜底：避免车端异常卡死导致按钮永久锁定
    if (trackedId && pendingSwitchStartedAt.value > 0 && Date.now() - pendingSwitchStartedAt.value > LOC3D_MAX_POLL_MS) {
      finishPendingSwitch('danger', '3D 地图切换轮询超时，请刷新核对当前活动地图后再决定是否重试')
      await refreshVehicleMaps()
      return
    }

    // 车端瞬断/离线保护：不把离线空态误当切图结束，连续离线超限后解锁并告警
    if (resp?.vehicleOnline === false) {
      if (trackedId) {
        locPollOfflineCount += 1
        if (locPollOfflineCount >= LOC3D_MAX_OFFLINE_POLLS) {
          finishPendingSwitch('danger', '车端通信断开，请检查车端状态并核对当前活动地图')
          await refreshVehicleMaps()
          return
        }
        stopLoc3dPolling()
        locPollTimer = setTimeout(() => {
          void pollLoc3dOnce(true)
        }, 1000)
      }
      return
    }
    locPollOfflineCount = 0

    const stillLoading = Boolean(st && (st.mapLoading || st.switchState === 'loading'))
    if (trackedId && st) {
      if (!stillLoading) {
        const target = st.targetMapEntry || pendingSwitchTarget.value
        const idMatches = !st.switchId || st.switchId === trackedId
        if (!idMatches) {
          // 远端已被更新的切图覆盖或收敛：退出本次轮询，避免死循环
          finishPendingSwitch(
            st.switchState === 'succeeded' ? 'ok' : 'warn',
            st.switchMessage || '3D 地图切换状态已更新，请核对当前活动地图'
          )
          await refreshVehicleMaps()
          if (st.switchState === 'succeeded' || st.switchState === 'index_save_failed') {
            await robot.refreshMap(target || undefined)
          }
          return
        }

        if (st.switchState === 'succeeded') {
          localUnsavedIndexTarget.value = ''
          finishPendingSwitch(
            'ok',
            st.phaseName === 'TRACKING'
              ? `3D 地图「${target}」已生效并进入定位跟踪`
              : `3D 地图「${target}」已生效，当前待设置初始位姿（${st.phaseName || 'WAITING_INITIAL_POSE'}），请前往重定位`
          )
          await refreshVehicleMaps()
          await robot.refreshMap(target || undefined)
        } else if (st.switchState === 'index_save_failed') {
          localUnsavedIndexTarget.value = target
          finishPendingSwitch('warn', '运行地图已切换，启动选择未保存，请核对后点击「重试保存启动选择」')
          await refreshVehicleMaps()
          await robot.refreshMap(target || undefined)
        } else if (st.switchState === 'error' || st.phaseName === 'ERROR' || st.phase === 100) {
          finishPendingSwitch('danger', st.switchMessage || st.lastMapError || st.detail || '3D 定位节点进入 ERROR 状态，已停止切图')
          await refreshVehicleMaps()
        } else if (st.switchState === 'failed' || st.switchState === 'timeout') {
          finishPendingSwitch('danger', st.switchMessage || st.lastMapError || '3D 地图切换失败或超时，已保留原启动索引')
          await refreshVehicleMaps()
        } else {
          finishPendingSwitch('warn', st.switchMessage || '3D 地图切换已结束，请刷新确认当前活动地图')
          await refreshVehicleMaps()
        }
        return
      }
    }
    if (stillLoading || pendingSwitchId.value) {
      stopLoc3dPolling()
      locPollTimer = setTimeout(() => {
        void pollLoc3dOnce(true)
      }, 500)
    }
  } catch {
    if (!isUnmounted && pendingSwitchId.value) {
      locPollOfflineCount += 1
      if (
        locPollOfflineCount >= LOC3D_MAX_OFFLINE_POLLS ||
        (pendingSwitchStartedAt.value > 0 && Date.now() - pendingSwitchStartedAt.value > LOC3D_MAX_POLL_MS)
      ) {
        finishPendingSwitch('danger', '查询 3D 定位状态连续失败，请检查网络连接并刷新核对当前地图')
        return
      }
      stopLoc3dPolling()
      locPollTimer = setTimeout(() => {
        void pollLoc3dOnce(true)
      }, 1000)
    }
  } finally {
    locPollInFlight = false
  }
}

function startLoc3dPolling(switchId: string, targetName: string) {
  pendingSwitchId.value = switchId || `local_${Date.now()}`
  pendingSwitchTarget.value = targetName
  pendingSwitchStartedAt.value = Date.now()
  locPollOfflineCount = 0
  stopLoc3dPolling()
  locPollTimer = setTimeout(() => {
    void pollLoc3dOnce(true)
  }, 350)
}

async function handleRetrySaveIndex() {
  const target = unsavedIndexTarget.value
  if (!target || savingIndex.value) return
  if (!ensureRemoteWriteReady('保存启动选择')) return
  savingIndex.value = true
  try {
    const res = await saveVehicleMapIndex(target)
    localUnsavedIndexTarget.value = ''
    banner.tone = 'ok'
    banner.text = res.message || '已保存下次启动使用的地图索引'
    ElMessage.success(banner.text)
    await pollLoc3dOnce(true)
    await refreshVehicleMaps()
  } catch (err: any) {
    const msg = err?.response?.data?.message || err?.response?.data?.error || '保存启动选择失败'
    banner.tone = 'danger'
    banner.text = msg
    ElMessage.error(msg)
  } finally {
    savingIndex.value = false
  }
}

function ensureRemoteWriteReady(actionLabel: string): boolean {
  if (!props.kioskMode && !session.iAmHolder) {
    ElMessage.warning(`${actionLabel}需要先点击右上角「现场解锁」`)
    return false
  }
  if (!props.kioskMode && hmi.settings.hasPassword && !hmi.canEdit) {
    showUnlockPad.value = true
    return false
  }
  return true
}

async function takeLocalSite() {
  if (takingSite.value) return
  takingSite.value = true
  try {
    const result = await session.doUnlock({ local: true, force: true })
    if (result === 'held') {
      ElMessage.warning('控制权仍被占用')
      return
    }
    ElMessage.success('已获取本屏控制权')
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  } finally {
    takingSite.value = false
  }
}

function onCancelUnlock() {
  if (props.kioskMode) {
    router.push('/hmi')
  } else {
    showUnlockPad.value = false
  }
}

function openVehicleTab() {
  activeTab.value = 'vehicle'
  void refreshVehicleMaps()
}

function dismiss() {
  localStorage.setItem(GUIDE_KEY, '1')
  guide.value = false
}

async function unlock(password: string) {
  try {
    await hmi.verifyPassword(password)
    lockMessage.value = ''
    locked.value = false
    showUnlockPad.value = false
    void refreshVehicleMaps().then(() => {
      if (localizationMode.value === '3d') void pollLoc3dOnce(false)
    })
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
  const theme = props.kioskMode && hmi.settings.theme === 'light' ? 'light' : 'dark'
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

async function refreshVehicleMaps(options: { loadThumbs?: boolean } = {}) {
  if (needUnlock.value) return
  loadingList.value = true
  try {
    const resp = await listVehicleMaps()
    listResp.value = resp
    if (!selectedName.value && resp.items.length) {
      selectedName.value = configuredItemId.value || resp.items[0].name
    }
    if (options.loadThumbs !== false && activeTab.value === 'vehicle') {
      void loadThumbnails(resp.items)
    }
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

async function switchLocalizationMode(nextMode: LocalizationMode) {
  if (switchingMode.value || nextMode === localizationMode.value) return
  if (!ensureRemoteWriteReady('切换定位模式')) return
  const label = nextMode === '3d' ? '3D 定位' : '2D 定位'
  try {
    await ElMessageBox.confirm(
      `确认将本车定位模式切换为「${label}」？请确保与当前车上安装的激光雷达匹配；切换后若当前地图维度不匹配，需手动激活对应的 ${nextMode.toUpperCase()} 地图。`,
      '切换定位模式',
      {
        type: 'warning',
        confirmButtonText: '确认切换',
        cancelButtonText: '取消'
      }
    )
  } catch {
    return
  }
  switchingMode.value = true
  try {
    const res = await setVehicleMapMode(nextMode)
    banner.tone = res.configuredCompatible === false ? 'warn' : 'ok'
    banner.text = res.message || `已切换为 ${label} 模式`
    if (banner.tone === 'warn') {
      ElMessage.warning(banner.text)
    } else {
      ElMessage.success(banner.text)
    }
    await refreshVehicleMaps()
  } catch (err: any) {
    const msg = err?.response?.data?.message || err?.response?.data?.error || '切换定位模式失败'
    banner.tone = 'danger'
    banner.text = msg
    ElMessage.error(msg)
  } finally {
    switchingMode.value = false
  }
}

async function confirmAndActivate(item: VehicleMapItem) {
  if (item.compatible === false) {
    ElMessage.warning('该地图与当前定位模式不匹配，请先切换定位模式')
    return
  }
  if (!ensureRemoteWriteReady('切换当前地图')) return
  const targetEntry = item.mapEntry || item.name
  const switching = Boolean(configuredName.value && configuredName.value !== targetEntry)
  if (switching) {
    try {
      await ElMessageBox.confirm(
        `将把当前地图从「${configuredName.value}」切换为「${targetEntry}」，并刷新车端地图缓存与全部界面显示。切图后请确认车辆定位。`,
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

async function handleActivate(name: string, isReload: boolean, options: { reload3d?: boolean } = {}) {
  if (!name || activatingName.value || loc3dSwitchBusy.value) return
  if (!ensureRemoteWriteReady(isReload ? '重载地图' : '切换地图')) return
  activatingName.value = name
  let keepActivatingForAsync = false
  try {
    const res = await activateVehicleMap(name, { reload3d: !!options.reload3d })
    if (res.status === 'loading' || res.accepted) {
      keepActivatingForAsync = true
      banner.tone = 'warn'
      banner.text = res.message || `已提交 3D 地图「${name}」加载请求，正在等待定位节点生效...`
      startLoc3dPolling(res.switchId || '', res.targetName || name)
      return
    }
    if (res.status === 'index_save_failed' || res.indexSaved === false) {
      localUnsavedIndexTarget.value = res.name || name
      banner.tone = 'warn'
      banner.text = res.message || '运行地图已切换，启动选择未保存'
      await refreshVehicleMaps()
      if (res.reloaded) {
        await robot.refreshMap(res.name || name)
      }
      return
    }
    localUnsavedIndexTarget.value = ''
    banner.tone = res.reloaded ? 'ok' : 'warn'
    banner.text =
      res.message ||
      (isReload ? `已重载地图「${name}」` : `已切换当前地图为「${name}」`)
    await refreshVehicleMaps()
    if (res.reloaded) {
      await robot.refreshMap(res.name || name)
    }
  } catch (err: any) {
    banner.tone = 'danger'
    banner.text = err?.response?.data?.message || err?.response?.data?.error || '切换地图失败'
  } finally {
    if (!keepActivatingForAsync) {
      activatingName.value = ''
    }
  }
}

async function openVehicleEditor(item: VehicleMapItem) {
  if (!item.valid || openingEditorName.value) return
  if (!ensureRemoteWriteReady('编辑车端地图')) return
  openingEditorName.value = item.name
  try {
    const doc = await getVehicleMapDocument(item.name)
    if (doc?.data && typeof doc.data === 'object') {
      doc.data = markRaw(doc.data)
    }
    editingDoc.value = markRaw(doc)
  } catch (err: any) {
    banner.tone = 'danger'
    banner.text = err?.response?.data?.message || err?.response?.data?.error || '打开地图编辑失败'
  } finally {
    openingEditorName.value = ''
  }
}

async function onVehicleMapSaved(payload: {
  name: string
  reloaded?: boolean
  savedAs?: boolean
  loading3d?: boolean
  switchId?: string
  targetName?: string
  message?: string
}) {
  if (payload.loading3d) {
    activatingName.value = payload.name
    banner.tone = 'warn'
    banner.text = payload.message || `已提交 3D 地图「${payload.name}」重载请求，正在等待定位节点生效...`
    startLoc3dPolling(payload.switchId || '', payload.targetName || payload.name)
  } else if (payload.reloaded) {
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
  if (!ensureRemoteWriteReady('发布到车端地图')) return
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
      cleaned.toLowerCase() !== 'map.json' &&
      cleaned.toLowerCase() !== 'map_mode.json'
    publishTargetName.value = valid ? cleaned : draft.projectId
  } else {
    const safeBase = draft.name.replace(/[\\/]+/g, '_').replace(/\.json$/i, '').trim() || draft.projectId
    publishTargetName.value = `${safeBase}.json`
  }
  publishActivate.value = false
}

async function confirmPublishDraft() {
  if (!publishDraft.value || !publishTargetName.value.trim()) return
  if (!ensureRemoteWriteReady('发布到车端地图')) return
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
      activeTab.value = 'vehicle'
      if (publishActivate.value && res.activation?.succeed === false) {
        banner.tone = 'warn'
        banner.text = `已发布 3D 地图「${res.assetId}」，但设为当前地图失败：${res.reloadMessage || res.activation.message || '车端拒绝'}`
      } else if (publishActivate.value && (res.activation?.status === 'loading' || res.activation?.accepted)) {
        banner.tone = 'warn'
        banner.text = res.activation.message || `已发布 3D 地图「${res.assetId}」，正在等待 3D 定位加载生效...`
        activatingName.value = res.assetId
        startLoc3dPolling(res.activation.switchId || '', res.relativeEntry)
      } else if (publishActivate.value && res.activation?.status === 'index_save_failed') {
        banner.tone = 'warn'
        banner.text = `已发布并切换 3D 地图「${res.assetId}」，但启动选择未保存，请重试保存启动选择`
      } else if (publishActivate.value && res.activation && !res.activation.reloaded) {
        banner.tone = 'warn'
        banner.text = `已发布 3D 地图「${res.assetId}」并写入 map.json（车端离线，上线后生效）`
      } else {
        banner.tone = 'ok'
        banner.text = publishActivate.value
          ? `已发布 3D 地图「${res.assetId}」并设为当前地图`
          : `已发布 3D 运行地图「${res.assetId}」到车端地图目录`
      }
      if (banner.tone === 'warn') {
        ElMessage.warning(banner.text)
      } else {
        ElMessage.success(banner.text)
      }
      await refreshVehicleMaps()
      if (res.activation?.reloaded) {
        await robot.refreshMap(res.relativeEntry)
      }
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
    if (banner.tone === 'warn') {
      ElMessage.warning(banner.text)
    } else {
      ElMessage.success(banner.text)
    }
    await refreshVehicleMaps()
    if (res.activation?.reloaded) {
      await robot.refreshMap(res.name)
    }
  } catch (err: any) {
    const msg = err?.response?.data?.message || err?.response?.data?.error || err?.message || '发布草稿失败'
    publishError.value = msg
  } finally {
    publishing.value = false
  }
}

function formatBytes(n: number): string {
  if (!n) return '0B'
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)}MB`
  if (n >= 1024) return `${(n / 1024).toFixed(0)}KB`
  return `${n}B`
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
    if (!editingDoc.value && !needUnlock.value) {
      void refreshVehicleMaps({ loadThumbs: activeTab.value === 'vehicle' })
    }
  }
)

watch(
  () => localizationMode.value,
  (mode) => {
    if (mode === '3d' && !needUnlock.value) {
      void pollLoc3dOnce(false)
    } else if (mode !== '3d') {
      stopLoc3dPolling()
    }
  }
)

onMounted(() => {
  if (!props.kioskMode) {
    void getHmiSettings()
      .then((s) => {
        hmi.settings = { ...hmi.settings, ...s }
      })
      .catch(() => {})
  }
  if (!needUnlock.value) {
    void refreshVehicleMaps().then(() => {
      if (localizationMode.value === '3d') {
        void pollLoc3dOnce(false)
      }
    })
    void mappingStore.refresh().catch(() => {})
  }
})

onBeforeUnmount(() => {
  isUnmounted = true
  stopLoc3dPolling()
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

.sync-badge.danger {
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
}

.loc3d-bar {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
}

.loc3d-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px;
}

.loc3d-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.loc3d-label {
  font-size: 13px;
  color: var(--hmi-muted);
  font-weight: 600;
}

.loc3d-meta {
  font-size: 13px;
  color: var(--hmi-muted);
}

.loc3d-meta strong {
  color: var(--hmi-text);
}

.loc3d-detail {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
}

.loc3d-err {
  color: var(--hmi-danger);
  font-weight: 600;
}

.loc3d-err.warn {
  color: var(--hmi-warn);
}

.loc3d-desc {
  color: var(--hmi-muted);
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
  z-index: 25;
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

.mode-switch {
  display: inline-flex;
  align-items: center;
  padding: 3px;
  border-radius: 10px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line-strong, var(--hmi-line));
  gap: 4px;
  margin-left: auto;
  flex-shrink: 0;
}

.mode-btn {
  border: 0;
  border-radius: 7px;
  padding: 6px 12px;
  min-height: 34px;
  background: transparent;
  color: var(--hmi-text-2);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}

.mode-btn.on {
  background: var(--hmi-accent);
  color: var(--hmi-accent-text, #ffffff);
}

.mode-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.map-card.incompatible {
  opacity: 0.62;
}

.card-badge.dim-2d {
  background: rgba(14, 165, 233, 0.88);
  color: #ffffff;
}

.card-badge.dim-3d {
  background: rgba(139, 92, 246, 0.92);
  color: #ffffff;
}

.card-badge.muted {
  background: rgba(100, 116, 139, 0.88);
  color: #ffffff;
}

@media (max-width: 960px) {
  .card-grid {
    grid-template-columns: 1fr;
  }
  .lib-head,
  .sub-head {
    flex-wrap: wrap;
    height: auto;
    flex-basis: auto;
    padding: 10px 14px;
    gap: 10px;
  }
  .head-actions {
    flex-wrap: wrap;
    width: 100%;
  }
  .mode-switch {
    margin-left: 0;
  }
}
</style>
