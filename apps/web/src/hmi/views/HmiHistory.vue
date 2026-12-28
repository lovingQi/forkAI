<template>
  <div class="page" data-testid="hmi-history-page">
    <!-- 顶部切换：执行记录 | 运行统计 + 今日速览 -->
    <div class="top-bar">
      <div class="tabs" role="tablist" aria-label="任务记录视图">
        <button
          type="button"
          role="tab"
          data-testid="hmi-history-tab-list"
          :aria-selected="activeTab === 'list'"
          class="tab-btn"
          :class="{ active: activeTab === 'list' }"
          @click="activeTab = 'list'"
        >
          <HmiIcon name="list" :size="18" />
          <span>执行记录</span>
          <span v-if="totalCount > 0" class="tab-cnt hmi-num">{{ totalCount }}</span>
        </button>
        <button
          type="button"
          role="tab"
          data-testid="hmi-history-tab-stats"
          :aria-selected="activeTab === 'stats'"
          class="tab-btn"
          :class="{ active: activeTab === 'stats' }"
          @click="openStatsTab"
        >
          <HmiIcon name="diag" :size="18" />
          <span>运行统计</span>
        </button>
      </div>

      <button
        v-if="todayKpi"
        type="button"
        class="today-banner hmi-num"
        @click="openStatsTab"
      >
        <span class="tb-k">今日</span>
        <strong>{{ todayKpi.total }}</strong>
        <span class="tb-sep">·</span>
        <span class="tb-ok">完成 {{ todayKpi.succeeded }}</span>
        <span v-if="todayKpi.failed > 0" class="tb-fail">失败 {{ todayKpi.failed }}</span>
        <span v-if="todayKpi.cancelled > 0" class="tb-cancel">取消 {{ todayKpi.cancelled }}</span>
        <HmiIcon name="chevron-right" :size="16" class="tb-arrow" />
      </button>
    </div>

    <!-- ===== Tab 1：执行记录 ===== -->
    <template v-if="activeTab === 'list'">
      <div class="filters">
        <div class="flt-group" role="group" aria-label="状态筛选">
          <button
            v-for="opt in statusFilters"
            :key="opt.value"
            type="button"
            class="pill-btn"
            :class="{ active: statusFilter === opt.value, [`tone-${opt.tone}`]: opt.tone }"
            @click="setStatusFilter(opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>

        <div class="flt-group" role="group" aria-label="来源筛选">
          <button
            v-for="opt in sourceFilters"
            :key="opt.value"
            type="button"
            class="pill-btn subtle"
            :class="{ active: sourceFilter === opt.value }"
            @click="setSourceFilter(opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>

        <div v-if="hasExtraFilter" class="extra-chips">
          <button v-if="categoryFilter" type="button" class="active-chip" @click="clearCategory">
            分类：{{ categoryLabelOf(categoryFilter) }} ×
          </button>
          <button v-if="dateFilter" type="button" class="active-chip" @click="clearDate">
            日期：{{ dateFilter }}<template v-if="hourFilter != null"> {{ String(hourFilter).padStart(2, '0') }}时</template> ×
          </button>
          <button v-if="keywordFilter" type="button" class="active-chip" @click="clearKeyword">
            关键词：{{ keywordFilter }} ×
          </button>
          <button type="button" class="clear-all-btn" @click="resetAllFilters">重置筛选</button>
        </div>
      </div>

      <div v-if="groupedItems.length" class="list">
        <section v-for="group in groupedItems" :key="group.date" class="day-group">
          <div class="day-header">
            <span class="day-title">{{ group.title }}</span>
            <span class="day-cnt hmi-num">{{ group.items.length }} 条</span>
          </div>

          <article
            v-for="item in group.items"
            :key="item.runId"
            class="card expandable"
            :class="[`st-${tone(item.status)}`, { expanded: expandedId === item.runId }]"
            @click="toggleExpand(item.runId)"
          >
            <div class="row">
              <div class="main">
                <div class="top">
                  <h2>{{ item.flowName || item.flowId }}</h2>
                  <span
                    class="cat-chip"
                    :style="{ '--cat-c': CATEGORY_COLORS[item.category] || '#64748b' }"
                  >
                    {{ item.categoryLabel || '复合流程' }}
                  </span>
                  <span class="src-chip" :class="item.source">
                    {{ item.sourceLabel || sourceChip(item.source) }}
                  </span>
                </div>

                <div class="sub hmi-num">
                  <span><HmiIcon name="clock" :size="15" /> {{ timeOf(item.startedTs) }}</span>
                  <span class="dur-pill">耗时 {{ formatDurationMs(item.durMs) }}</span>
                  <span v-if="item.stepSummary?.total > 0" class="meta-pill">
                    {{ item.stepSummary.succeeded }}/{{ item.stepSummary.total }} 步
                  </span>
                  <span v-if="item.loop?.isLoop" class="meta-pill loop">
                    ↻ {{ item.loop.completedRounds }}{{ item.loop.maxIterations ? `/${item.loop.maxIterations}` : '' }} 轮
                  </span>
                  <span v-if="item.mapName" class="meta-pill map">
                    {{ item.mapName }}
                  </span>
                  <span v-if="item.status === 'cancelled' && item.cancelReasonText" class="cancel-tag">
                    {{ item.cancelReasonText }}
                  </span>
                </div>

                <div
                  v-if="item.status === 'failed' && hasFailureInfo(item)"
                  data-testid="hmi-history-fail-reason"
                  class="fail-brief"
                >
                  <span class="fail-code hmi-mono">{{ failureOf(item).code }}</span>
                  <span class="fail-title">{{ failureOf(item).title }}</span>
                  <span v-if="failureOf(item).nodeLabel" class="fail-step">· 步骤：{{ failureOf(item).nodeLabel }}</span>
                </div>
              </div>

              <div class="row-right">
                <span class="status-pill" :class="tone(item.status)">
                  {{ resultText(item.status) }}
                </span>
                <span class="expand-hint">{{ expandedId === item.runId ? '收起 ▴' : '详情 ▾' }}</span>
              </div>
            </div>

            <!-- 全状态展开详情区（只读，不放动车与删除按钮） -->
            <div v-if="expandedId === item.runId" data-testid="hmi-history-detail" class="detail-box" @click.stop>
              <div class="ctx-grid hmi-num">
                <div class="ctx-item">
                  <span class="ctx-k">起止时间</span>
                  <span class="ctx-v">{{ fullTime(item.startedTs) }} – {{ timeOf(item.endedTs) }}</span>
                </div>
                <div class="ctx-item">
                  <span class="ctx-k">所在地图</span>
                  <span class="ctx-v">{{ item.mapName || '未记录' }}</span>
                </div>
                <div class="ctx-item">
                  <span class="ctx-k">电量变化</span>
                  <span class="ctx-v">{{ batteryDeltaText(item) }}</span>
                </div>
                <div v-if="item.routeName" class="ctx-item">
                  <span class="ctx-k">外部路线</span>
                  <span class="ctx-v">{{ item.routeName }}<template v-if="item.routeId"> #{{ item.routeId }}</template></span>
                </div>
                <div v-if="item.status === 'cancelled' && item.cancelReasonText" class="ctx-item">
                  <span class="ctx-k">取消原因</span>
                  <span class="ctx-v">{{ item.cancelReasonText }}</span>
                </div>
              </div>

              <div v-if="item.palletSnapshot || item.palletDiag" class="hmi-snap-section" data-testid="hmi-history-pallet-snapshot">
                <div class="sec-label">
                  栈板识别过程与末帧第一视角快照
                  <template v-if="item.palletSnapshot">
                    · {{ fullDateTime(item.palletSnapshot.capturedAt) }}
                    （{{ item.palletSnapshot.imageKind === 'live_rgb' ? '相机原图·未检出红框' : 'YOLO检测图' }}）
                  </template>
                </div>
                <div v-if="item.palletDiag?.stageHistory?.length" class="hmi-stage-trail">
                  <template v-for="(st, idx) in item.palletDiag.stageHistory" :key="`${st.stage}-${st.ts}-${idx}`">
                    <span v-if="idx > 0" class="hmi-stage-arrow">→</span>
                    <span class="hmi-stage-pill" :class="{ fail: st.stage === 'Failed' || st.stage === 'Stopped', ok: st.stage === 'Succeed' }">
                      {{ palletStageName(st.stage) }}
                    </span>
                  </template>
                </div>
                <div v-if="item.palletDiag?.timeSync" class="hmi-time-sync" data-testid="hmi-history-pallet-time-sync">
                  时间同步：末帧 <b :class="timeSyncSeverity(item.palletDiag.timeSync)">{{ formatSignedMs(item.palletDiag.timeSync.poseDiffMs) }}</b>
                  · 峰值 {{ item.palletDiag.timeSync.maxAbsPoseDiffMs }} ms
                  · 延迟 {{ item.palletDiag.timeSync.camAgeMs }} ms
                  <template v-if="item.palletDiag.timeSync.syncRejectCount > 0">
                    · <b class="bad">超限拒帧 {{ item.palletDiag.timeSync.syncRejectCount }}</b>
                  </template>
                </div>
                <template v-if="item.palletSnapshot">
                  <div v-if="hmiSnapshotLoadingId === item.runId" class="hmi-snap-msg">正在加载检测图快照...</div>
                  <div v-else-if="hmiSnapshotErrId === item.runId" class="hmi-snap-msg warn">检测图快照加载失败</div>
                  <button
                    v-else-if="hmiSnapshotUrls[item.runId]"
                    type="button"
                    class="hmi-snap-btn"
                    @click="zoomSnapshotRunId = item.runId"
                  >
                    <img :src="hmiSnapshotUrls[item.runId]" alt="栈板识别末帧第一视角快照" class="hmi-snap-img" />
                    <span class="hmi-snap-hint">点击放大</span>
                  </button>
                </template>
              </div>

              <div v-if="item.steps && item.steps.length" class="steps-section">
                <div class="sec-label">步骤执行明细</div>
                <StepTimelineBar :steps="item.steps" large />
              </div>

              <div
                v-if="hasFailureInfo(item)"
                data-testid="hmi-history-fail-detail"
                class="fail-detail"
              >
                <div class="fd-meta">
                  <span>分类：<b>{{ failureOf(item).category }}</b></span>
                  <span>来源：<b>{{ sourceLabel(failureOf(item).source) }}</b></span>
                  <span v-if="failureOf(item).nodeLabel">失败步骤：<b>{{ failureOf(item).nodeLabel }}</b></span>
                </div>
                <p v-if="failureOf(item).detail && failureOf(item).detail !== failureOf(item).title" class="fd-raw">
                  原始说明：{{ failureOf(item).detail }}
                </p>
                <div class="fd-guide">
                  <HmiIcon name="diag" :size="17" />
                  <span>排查建议：{{ failureOf(item).suggestion }}</span>
                </div>
              </div>
            </div>
          </article>
        </section>

        <div v-if="hasMore" class="load-more-wrap">
          <button type="button" class="load-more-btn" :disabled="loadingMore" @click="loadMore">
            {{ loadingMore ? '加载中...' : `加载更多（已显示 ${items.length}/${totalCount}）` }}
          </button>
        </div>
      </div>

      <div v-else class="empty hmi-panel">
        <HmiIcon name="history" :size="48" class="empty-ico" />
        <p>{{ hasAnyFilter ? '当前筛选条件下没有任务记录' : '还没有任务执行记录' }}</p>
        <button v-if="hasAnyFilter" type="button" class="reset-empty-btn" @click="resetAllFilters">
          查看全部记录
        </button>
      </div>
    </template>

    <!-- ===== Tab 2：运行统计 ===== -->
    <div v-else data-testid="hmi-history-stats" class="stats-view">
      <div class="period-bar">
        <div class="range-seg">
          <button
            v-for="r in rangeOptions"
            :key="r.value"
            type="button"
            class="range-btn"
            :class="{ active: statsRange === r.value }"
            @click="switchRange(r.value)"
          >
            {{ r.label }}
          </button>
        </div>

        <div class="period-nav hmi-num">
          <button type="button" class="nav-btn" @click="stepPeriod(-1)">‹ 上一{{ rangeUnit }}</button>
          <span class="period-label">{{ stats?.period.label || statsAnchor }}</span>
          <button type="button" class="nav-btn" :disabled="isLatestPeriod" @click="stepPeriod(1)">下一{{ rangeUnit }} ›</button>
          <button v-if="!isLatestPeriod" type="button" class="nav-btn today" @click="jumpToday">回到今{{ rangeUnit }}</button>
        </div>
      </div>

      <div v-if="stats" class="stats-scroll">
        <!-- 核心 KPI 卡片 -->
        <div class="kpi-grid">
          <div class="kpi-card ring-card">
            <SuccessRateRing :rate="stats.kpi.successRate" :total="stats.kpi.total" :size="108" :stroke="10" subtitle="任务成功率" />
            <div class="ring-meta hmi-num">
              <div class="rm-row"><span class="rm-dot ok" />完成 <b>{{ stats.kpi.succeeded }}</b></div>
              <div class="rm-row"><span class="rm-dot muted" />取消 <b>{{ stats.kpi.cancelled }}</b></div>
              <div class="rm-row"><span class="rm-dot danger" />失败 <b>{{ stats.kpi.failed }}</b></div>
            </div>
          </div>

          <div class="kpi-card">
            <span class="kpi-k">总任务数</span>
            <strong class="kpi-v hmi-num">{{ stats.kpi.total }}</strong>
            <span class="kpi-sub hmi-num">
              较上{{ rangeUnit }}
              <b :class="deltaTone(stats.kpi.delta.total)">
                {{ stats.kpi.delta.total >= 0 ? `+${stats.kpi.delta.total}` : stats.kpi.delta.total }}
              </b>
            </span>
          </div>

          <div class="kpi-card">
            <span class="kpi-k">累计作业时长</span>
            <strong class="kpi-v hmi-num">{{ formatDurationMs(stats.kpi.totalDurMs) }}</strong>
            <span class="kpi-sub hmi-num">平均每次 {{ formatDurationMs(stats.kpi.avgDurMs) }}</span>
          </div>

          <button type="button" class="kpi-card clickable" :class="{ alert: stats.kpi.failed > 0 }" @click="drillStatus('failed')">
            <span class="kpi-k">异常失败</span>
            <strong class="kpi-v hmi-num" :class="stats.kpi.failed > 0 ? 'danger' : 'ok'">
              {{ stats.kpi.failed }}
            </strong>
            <span class="kpi-sub">{{ stats.kpi.failed > 0 ? '点击查看失败记录 ›' : '本周期无失败任务' }}</span>
          </button>
        </div>

        <!-- 趋势堆叠柱状图 -->
        <section class="panel-card">
          <div class="panel-head">
            <h3>{{ trendTitle }}</h3>
            <span class="panel-sub">保留最近 {{ stats.retainDays }} 天记录 · 点击柱子查看明细</span>
          </div>
          <TrendStackedChart
            :buckets="stats.buckets"
            :show-rate-line="statsRange === 'week'"
            :height="205"
            @select="drillBucket"
          />
        </section>

        <!-- 分类统计 + 来源分布 + 高频异常 -->
        <div class="two-col">
          <section class="panel-card">
            <div class="panel-head">
              <h3>按任务分类统计</h3>
              <span class="panel-sub">点击分类查看明细</span>
            </div>
            <CategoryDonutChart :items="stats.byCategory" :size="136" :stroke="16" @select="drillCategory" />
            <div v-if="stats.bySource.length" class="src-block">
              <div class="sec-label">触发来源占比</div>
              <SourceRatioBar :items="stats.bySource" @select="drillSource" />
            </div>
          </section>

          <section class="panel-card">
            <div class="panel-head">
              <h3>高频异常提示</h3>
              <span class="panel-sub">本周期 Top 异常</span>
            </div>
            <div v-if="stats.topFailures.length" class="top-fail-list">
              <button
                v-for="f in stats.topFailures.slice(0, 4)"
                :key="f.code"
                type="button"
                class="tf-row"
                @click="drillFailure(f.code)"
              >
                <div class="tf-head">
                  <span class="fail-code hmi-mono">{{ f.code }}</span>
                  <span class="tf-title">{{ f.title }}</span>
                  <strong class="tf-cnt hmi-num">{{ f.count }} 次</strong>
                </div>
                <div class="tf-bar">
                  <div class="tf-fill" :style="{ width: `${Math.max(8, f.ratio)}%` }" />
                </div>
              </button>
            </div>
            <div v-else class="zero-fail">
              <HmiIcon name="shield-ok" :size="28" class="zero-ico" />
              <span>本周期零故障运行</span>
            </div>
          </section>
        </div>
      </div>
    </div>

    <!-- 车载屏只读快照放大层（z-index=54 < 急停横幅 60） -->
    <div v-if="zoomSnapshotRunId && hmiSnapshotUrls[zoomSnapshotRunId]" class="hmi-snap-modal" @click="zoomSnapshotRunId = null">
      <div class="hmi-snap-modal-card" @click.stop>
        <div class="hmi-snap-modal-head">
          <span>栈板识别末帧检测快照</span>
          <button type="button" class="hmi-snap-close" @click="zoomSnapshotRunId = null">关闭</button>
        </div>
        <img :src="hmiSnapshotUrls[zoomSnapshotRunId]" alt="栈板识别末帧检测快照" class="hmi-snap-modal-img" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import {
  CATEGORY_COLORS,
  CATEGORY_OPTIONS,
  fetchHistoryPalletSnapshotBlob,
  formatDurationMs,
  getHistoryStats,
  queryHistory,
  shiftAnchor,
  todayIso,
  type HistoryBucket,
  type HistoryCategoryStat,
  type HistoryRange,
  type HistoryRecord,
  type HistorySourceStat,
  type HistoryStatsResult
} from '@/api/history'
import CategoryDonutChart from '@/components/history/CategoryDonutChart.vue'
import SourceRatioBar from '@/components/history/SourceRatioBar.vue'
import StepTimelineBar from '@/components/history/StepTimelineBar.vue'
import SuccessRateRing from '@/components/history/SuccessRateRing.vue'
import TrendStackedChart from '@/components/history/TrendStackedChart.vue'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import { useTraceStore } from '@/stores/trace'
import { sourceLabel } from '@/utils/faults'
import { formatPalletStage, formatSignedMs, timeSyncSeverity } from '@/utils/pallet'

const trace = useTraceStore()

const activeTab = ref<'list' | 'stats'>('list')
const items = ref<HistoryRecord[]>([])
const totalCount = ref(0)
const hasMore = ref(false)
const loadingMore = ref(false)
const expandedId = ref<string | null>(null)
const hmiSnapshotUrls = reactive<Record<string, string>>({})
const hmiSnapshotLoadingId = ref<string | null>(null)
const hmiSnapshotErrId = ref<string | null>(null)
const zoomSnapshotRunId = ref<string | null>(null)

// 筛选条件
const statusFilter = ref('')
const sourceFilter = ref('')
const categoryFilter = ref('')
const dateFilter = ref('')
const hourFilter = ref<number | null>(null)
const keywordFilter = ref('')

// 今日速览 & 统计看板
const todayKpi = ref<HistoryStatsResult['kpi'] | null>(null)
const statsRange = ref<HistoryRange>('day')
const statsAnchor = ref(todayIso())
const stats = ref<HistoryStatsResult | null>(null)

const statusFilters = [
  { value: '', label: '全部', tone: '' },
  { value: 'succeeded', label: '完成', tone: 'ok' },
  { value: 'failed', label: '失败', tone: 'danger' },
  { value: 'cancelled', label: '已取消', tone: 'muted' }
]

const sourceFilters = [
  { value: '', label: '全部来源' },
  { value: 'hmi', label: '车载屏' },
  { value: 'voice', label: '语音' },
  { value: 'backend', label: '后台' },
  { value: 'external', label: '外部调度' }
]

const rangeOptions: Array<{ value: HistoryRange; label: string }> = [
  { value: 'day', label: '按日' },
  { value: 'week', label: '按周' },
  { value: 'month', label: '按月' }
]

const rangeUnit = computed(() => (statsRange.value === 'day' ? '天' : statsRange.value === 'week' ? '周' : '月'))
const trendTitle = computed(() => {
  if (statsRange.value === 'day') return '24 小时任务趋势'
  if (statsRange.value === 'week') return '本周每日任务趋势与成功率'
  return '本月每日任务趋势'
})
const isLatestPeriod = computed(() => {
  const today = todayIso()
  if (!stats.value) return statsAnchor.value >= today
  return stats.value.period.endDate >= today
})

const hasExtraFilter = computed(() => Boolean(categoryFilter.value || dateFilter.value || keywordFilter.value))
const hasAnyFilter = computed(() => Boolean(statusFilter.value || sourceFilter.value || hasExtraFilter.value))

const groupedItems = computed(() => {
  const today = todayIso()
  const yestDate = new Date()
  yestDate.setDate(yestDate.getDate() - 1)
  const p = (n: number) => String(n).padStart(2, '0')
  const yesterday = `${yestDate.getFullYear()}-${p(yestDate.getMonth() + 1)}-${p(yestDate.getDate())}`

  const map = new Map<string, HistoryRecord[]>()
  for (const it of items.value) {
    const d = it.date || today
    const arr = map.get(d) || []
    arr.push(it)
    map.set(d, arr)
  }
  return Array.from(map.entries()).map(([date, list]) => {
    let title = date
    if (date === today) title = '今天'
    else if (date === yesterday) title = '昨天'
    else {
      const parts = date.split('-')
      if (parts.length === 3) title = `${Number(parts[1])}月${Number(parts[2])}日`
    }
    return { date, title, items: list }
  })
})

function categoryLabelOf(cat: string) {
  return CATEGORY_OPTIONS.find((x) => x.value === cat)?.label || cat
}

function sourceChip(src?: string) {
  if (src === 'hmi') return '车载屏'
  if (src === 'voice') return '语音'
  if (src === 'external') return '外部调度'
  return '后台'
}

function hasFailureInfo(item: HistoryRecord) {
  return Boolean(item.failure && typeof item.failure === 'object' && item.failure.code)
}

function failureOf(item: HistoryRecord) {
  const f = item.failure || {}
  return {
    code: String(f.code || ''),
    title: String(f.title || f.code || '执行失败'),
    category: String(f.category || '任务执行'),
    source: String(f.source || 'forkai'),
    detail: String(f.detail || ''),
    suggestion: String(f.suggestion || '请检查车体与任务配置后重试'),
    nodeLabel: String(f.nodeLabel || item.failedNodeId || '')
  }
}

async function ensureHmiSnapshot(item: HistoryRecord | undefined) {
  if (!item?.palletSnapshot) return
  if (hmiSnapshotUrls[item.runId]) return
  hmiSnapshotLoadingId.value = item.runId
  hmiSnapshotErrId.value = null
  try {
    const blob = await fetchHistoryPalletSnapshotBlob(item.runId)
    hmiSnapshotUrls[item.runId] = URL.createObjectURL(blob)
  } catch {
    hmiSnapshotErrId.value = item.runId
  } finally {
    if (hmiSnapshotLoadingId.value === item.runId) hmiSnapshotLoadingId.value = null
  }
}

function toggleExpand(runId: string) {
  const next = expandedId.value === runId ? null : runId
  expandedId.value = next
  if (next) {
    const target = items.value.find((x) => x.runId === next)
    void ensureHmiSnapshot(target)
  }
}

onBeforeUnmount(() => {
  for (const url of Object.values(hmiSnapshotUrls)) {
    if (url) URL.revokeObjectURL(url)
  }
})

function tone(status: string) {
  if (status === 'succeeded') return 'ok'
  if (status === 'failed') return 'danger'
  return 'muted'
}

function resultText(status: string) {
  if (status === 'succeeded') return '完成'
  if (status === 'failed') return '失败'
  if (status === 'cancelled') return '已取消'
  return status || '-'
}

function timeOf(ts?: number) {
  if (!ts) return '-'
  const d = new Date(ts)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function fullTime(ts?: number) {
  if (!ts) return '-'
  const d = new Date(ts)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}/${d.getDate()} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function fullDateTime(ts?: number) {
  if (!ts) return '-'
  const d = new Date(ts)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function palletStageName(stage?: string) {
  if (!stage) return '未知'
  return formatPalletStage(stage, true)
}

function batteryDeltaText(item: HistoryRecord) {
  const s = item.batteryStart
  const e = item.batteryEnd
  if (s == null && e == null) return '未记录'
  if (s != null && e != null) return `${Math.round(s)}% → ${Math.round(e)}%`
  return `${Math.round((s ?? e) as number)}%`
}

function deltaTone(v: number) {
  if (v > 0) return 'ok'
  if (v < 0) return 'muted'
  return 'muted'
}

async function fetchList(reset = true) {
  const offset = reset ? 0 : items.value.length
  if (!reset) loadingMore.value = true
  try {
    const res = await queryHistory({
      limit: 50,
      offset,
      status: statusFilter.value,
      source: sourceFilter.value,
      category: categoryFilter.value,
      fromDate: dateFilter.value,
      toDate: dateFilter.value,
      hour: hourFilter.value,
      q: keywordFilter.value
    })
    if (reset) {
      items.value = res.items
    } else {
      items.value = [...items.value, ...res.items]
    }
    totalCount.value = res.total
    hasMore.value = res.hasMore
  } finally {
    loadingMore.value = false
  }
}

async function fetchTodaySummary() {
  try {
    const res = await getHistoryStats({ range: 'day', anchor: todayIso() })
    todayKpi.value = res.kpi
  } catch {
    // 忽略统计加载异常，不阻塞记录列表
  }
}

async function fetchStats() {
  stats.value = await getHistoryStats({
    range: statsRange.value,
    anchor: statsAnchor.value
  })
}

function openStatsTab() {
  activeTab.value = 'stats'
  void fetchStats()
}

function switchRange(r: HistoryRange) {
  statsRange.value = r
  statsAnchor.value = todayIso()
  void fetchStats()
}

function stepPeriod(delta: number) {
  statsAnchor.value = shiftAnchor(statsRange.value, statsAnchor.value, delta)
  void fetchStats()
}

function jumpToday() {
  statsAnchor.value = todayIso()
  void fetchStats()
}

function setStatusFilter(val: string) {
  statusFilter.value = val
  void fetchList(true)
}

function setSourceFilter(val: string) {
  sourceFilter.value = val
  void fetchList(true)
}

function clearCategory() {
  categoryFilter.value = ''
  void fetchList(true)
}

function clearDate() {
  dateFilter.value = ''
  hourFilter.value = null
  void fetchList(true)
}

function clearKeyword() {
  keywordFilter.value = ''
  void fetchList(true)
}

function resetAllFilters() {
  statusFilter.value = ''
  sourceFilter.value = ''
  categoryFilter.value = ''
  dateFilter.value = ''
  hourFilter.value = null
  keywordFilter.value = ''
  void fetchList(true)
}

function drillStatus(st: string) {
  resetAllFilters()
  statusFilter.value = st
  activeTab.value = 'list'
  void fetchList(true)
}

function drillBucket(bucket: HistoryBucket) {
  resetAllFilters()
  dateFilter.value = bucket.date
  hourFilter.value = bucket.hour
  activeTab.value = 'list'
  void fetchList(true)
}

function drillCategory(cat: HistoryCategoryStat) {
  resetAllFilters()
  categoryFilter.value = cat.key
  activeTab.value = 'list'
  void fetchList(true)
}

function drillSource(src: HistorySourceStat) {
  resetAllFilters()
  sourceFilter.value = src.key
  activeTab.value = 'list'
  void fetchList(true)
}

function drillFailure(code: string) {
  resetAllFilters()
  statusFilter.value = 'failed'
  keywordFilter.value = code
  activeTab.value = 'list'
  void fetchList(true)
}

function loadMore() {
  if (!hasMore.value || loadingMore.value) return
  void fetchList(false)
}

async function refreshAll() {
  await Promise.all([fetchList(true), fetchTodaySummary()])
  if (activeTab.value === 'stats') {
    await fetchStats()
  }
}

onMounted(() => {
  void refreshAll()
})

watch(
  () => trace.mission?.endedTs,
  (ended, prev) => {
    if (ended && ended !== prev) {
      void refreshAll()
    }
  }
)
</script>

<style scoped>
.page {
  height: 100%;
  padding: 14px 18px 18px;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
}

.top-bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.tabs {
  display: inline-flex;
  padding: 4px;
  border-radius: 16px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  gap: 4px;
}

.tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 9px 18px;
  border-radius: 12px;
  border: 0;
  background: transparent;
  color: var(--hmi-muted);
  font-size: 16px;
  font-weight: 700;
  cursor: pointer;
}

.tab-btn.active {
  background: var(--hmi-surface-2);
  color: var(--hmi-accent);
  box-shadow: var(--hmi-shadow);
}

.tab-cnt {
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 13px;
  font-weight: 800;
}

.today-banner {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 9px 14px;
  border-radius: 14px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text);
  font-size: 15px;
  cursor: pointer;
}
.tb-k { color: var(--hmi-muted); font-weight: 600; }
.tb-sep { color: var(--hmi-line-strong); }
.tb-ok { color: var(--hmi-ok); font-weight: 700; }
.tb-fail { color: var(--hmi-danger); font-weight: 700; }
.tb-cancel { color: var(--hmi-muted); font-weight: 600; }
.tb-arrow { color: var(--hmi-muted); }

.filters {
  flex: none;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.flt-group {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 6px;
}

.pill-btn {
  padding: 8px 15px;
  border-radius: 999px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text-2);
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
}
.pill-btn.subtle {
  background: var(--hmi-surface-1);
  color: var(--hmi-muted);
}
.pill-btn.active {
  background: var(--hmi-accent);
  border-color: var(--hmi-accent);
  color: var(--hmi-accent-text);
}
.pill-btn.tone-ok.active { background: var(--hmi-ok); border-color: var(--hmi-ok); color: #fff; }
.pill-btn.tone-danger.active { background: var(--hmi-danger); border-color: var(--hmi-danger); color: #fff; }

.extra-chips {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.active-chip {
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--hmi-accent-border);
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}
.clear-all-btn {
  padding: 6px 10px;
  border: 0;
  background: transparent;
  color: var(--hmi-muted);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}

.list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-right: 2px;
}

.day-group {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.day-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 2px 6px;
}
.day-title {
  font-size: 15px;
  font-weight: 800;
  color: var(--hmi-text-2);
}
.day-cnt {
  font-size: 13px;
  color: var(--hmi-muted);
  font-weight: 600;
}

.card {
  position: relative;
  overflow: hidden;
  flex-shrink: 0;
  padding: 16px 20px 16px 24px;
  border-radius: 18px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  display: flex;
  flex-direction: column;
  gap: 12px;
  cursor: pointer;
}

.card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 6px;
  background: var(--hmi-muted);
}
.card.st-ok::before { background: var(--hmi-ok); }
.card.st-danger::before { background: var(--hmi-danger); }

.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.card h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 800;
  color: var(--hmi-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

.cat-chip {
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 700;
  color: var(--cat-c);
  background: color-mix(in srgb, var(--cat-c) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--cat-c) 30%, transparent);
  flex-shrink: 0;
}

.src-chip {
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
  font-size: 13px;
  font-weight: 700;
  flex-shrink: 0;
}
.src-chip.external { background: var(--hmi-accent-soft); color: var(--hmi-accent); }
.src-chip.voice { background: var(--hmi-ok-soft); color: var(--hmi-ok); }

.sub {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  font-size: 15px;
  color: var(--hmi-muted);
}
.sub span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.dur-pill,
.meta-pill {
  padding: 2px 9px;
  border-radius: 8px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
  font-weight: 600;
  font-size: 14px;
}
.meta-pill.loop { color: var(--hmi-accent); }
.cancel-tag {
  padding: 2px 9px;
  border-radius: 8px;
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
  font-size: 13px;
  font-weight: 700;
}

.row-right {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
  flex-shrink: 0;
}

.status-pill {
  padding: 7px 16px;
  border-radius: 999px;
  font-size: 16px;
  font-weight: 800;
}
.status-pill.ok { background: var(--hmi-ok-soft); color: var(--hmi-ok); }
.status-pill.danger { background: var(--hmi-danger-soft); color: var(--hmi-danger); }
.status-pill.muted { background: var(--hmi-surface-inset); color: var(--hmi-muted); }

.expand-hint {
  font-size: 13px;
  font-weight: 700;
  color: var(--hmi-accent);
}

.fail-brief {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 15px;
  color: var(--hmi-danger);
  font-weight: 700;
}
.fail-code {
  padding: 2px 9px;
  border-radius: 7px;
  background: var(--hmi-danger-soft);
  border: 1px solid var(--hmi-danger);
  font-size: 13px;
  font-weight: 800;
}
.fail-step {
  color: var(--hmi-text-2);
  font-weight: 600;
}

.detail-box {
  padding-top: 12px;
  border-top: 1px solid var(--hmi-line);
  display: flex;
  flex-direction: column;
  gap: 12px;
  cursor: default;
}

.ctx-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 22px;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
}
.ctx-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.ctx-k {
  font-size: 12px;
  color: var(--hmi-muted);
}
.ctx-v {
  font-size: 15px;
  font-weight: 700;
  color: var(--hmi-text);
}

.steps-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sec-label {
  font-size: 13px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.fail-detail {
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.fd-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  font-size: 14px;
  color: var(--hmi-muted);
}
.fd-meta b { color: var(--hmi-text); font-weight: 700; }
.fd-raw {
  margin: 0;
  font-size: 15px;
  color: var(--hmi-text-2);
  line-height: 1.45;
  word-break: break-word;
}
.fd-guide {
  padding: 10px 13px;
  border-radius: 12px;
  background: var(--hmi-warn-soft);
  border: 1px solid var(--hmi-warn);
  color: var(--hmi-text);
  font-size: 15px;
  font-weight: 700;
  line-height: 1.45;
  display: flex;
  align-items: flex-start;
  gap: 8px;
}
.fd-guide :deep(.hmi-icon) {
  color: var(--hmi-warn);
  margin-top: 2px;
}

.load-more-wrap {
  display: flex;
  justify-content: center;
  padding: 6px 0 10px;
}
.load-more-btn,
.reset-empty-btn {
  padding: 10px 22px;
  border-radius: 12px;
  border: 1px solid var(--hmi-accent-border);
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
}

.empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  color: var(--hmi-muted);
}
.empty-ico { opacity: 0.5; }
.empty p { margin: 0; font-size: 20px; font-weight: 600; }

/* ===== 运行统计 Tab ===== */
.stats-view {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.period-bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}
.range-seg {
  display: inline-flex;
  padding: 4px;
  border-radius: 14px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  gap: 4px;
}
.range-btn {
  padding: 8px 18px;
  border-radius: 10px;
  border: 0;
  background: transparent;
  color: var(--hmi-muted);
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
}
.range-btn.active {
  background: var(--hmi-accent);
  color: var(--hmi-accent-text);
}

.period-nav {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.nav-btn {
  padding: 8px 14px;
  border-radius: 10px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}
.nav-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.nav-btn.today {
  border-color: var(--hmi-accent-border);
  color: var(--hmi-accent);
}
.period-label {
  min-width: 126px;
  text-align: center;
  font-size: 16px;
  font-weight: 800;
  color: var(--hmi-text);
}

.stats-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-right: 2px;
}

.kpi-grid {
  display: grid;
  grid-template-columns: 1.4fr 1fr 1fr 1fr;
  gap: 12px;
}
.kpi-card {
  padding: 14px 16px;
  border-radius: 18px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 6px;
  text-align: left;
  color: var(--hmi-text);
}
.kpi-card.ring-card {
  flex-direction: row;
  align-items: center;
  gap: 16px;
}
.kpi-card.clickable {
  cursor: pointer;
}
.kpi-card.alert {
  border-color: var(--hmi-danger);
}
.ring-meta {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 14px;
  color: var(--hmi-muted);
}
.rm-row {
  display: flex;
  align-items: center;
  gap: 6px;
}
.rm-row b { color: var(--hmi-text); }
.rm-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.rm-dot.ok { background: var(--hmi-ok); }
.rm-dot.muted { background: var(--hmi-muted); }
.rm-dot.danger { background: var(--hmi-danger); }

.kpi-k { font-size: 14px; color: var(--hmi-muted); font-weight: 600; }
.kpi-v { font-size: 28px; font-weight: 800; line-height: 1.1; }
.kpi-v.danger { color: var(--hmi-danger); }
.kpi-v.ok { color: var(--hmi-ok); }
.kpi-sub { font-size: 13px; color: var(--hmi-muted); }
.kpi-sub b.ok { color: var(--hmi-ok); }

.panel-card {
  padding: 16px 18px;
  border-radius: 18px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.panel-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}
.panel-head h3 {
  margin: 0;
  font-size: 17px;
  font-weight: 800;
  color: var(--hmi-text);
}
.panel-sub {
  font-size: 13px;
  color: var(--hmi-muted);
}

.two-col {
  display: grid;
  grid-template-columns: 1.25fr 1fr;
  gap: 12px;
}
.src-block {
  padding-top: 10px;
  border-top: 1px solid var(--hmi-line);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.top-fail-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.tf-row {
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-1);
  color: var(--hmi-text);
  display: flex;
  flex-direction: column;
  gap: 8px;
  cursor: pointer;
  text-align: left;
}
.tf-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.tf-title {
  flex: 1;
  min-width: 0;
  font-size: 14px;
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tf-cnt {
  font-size: 14px;
  color: var(--hmi-danger);
}
.tf-bar {
  height: 6px;
  border-radius: 999px;
  background: var(--hmi-surface-inset);
  overflow: hidden;
}
.tf-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--hmi-danger);
}
.zero-fail {
  flex: 1;
  min-height: 120px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--hmi-ok);
  font-size: 16px;
  font-weight: 700;
}

.hmi-snap-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.hmi-stage-trail {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}
.hmi-stage-arrow {
  color: var(--hmi-muted);
}
.hmi-stage-pill {
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
}
.hmi-stage-pill.ok {
  border-color: var(--hmi-ok);
  color: var(--hmi-ok);
}
.hmi-stage-pill.fail {
  border-color: var(--hmi-danger);
  color: var(--hmi-danger);
  font-weight: 700;
}
.hmi-time-sync {
  font-size: 13px;
  color: var(--hmi-muted);
  font-family: Consolas, 'SFMono-Regular', monospace;
}
.hmi-time-sync b.ok {
  color: var(--hmi-ok);
}
.hmi-time-sync b.warn {
  color: #fbbf24;
}
.hmi-time-sync b.bad {
  color: var(--hmi-danger);
}
.hmi-snap-msg {
  padding: 12px;
  border-radius: 10px;
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
  font-size: 14px;
}
.hmi-snap-msg.warn {
  color: var(--hmi-warn);
}
.hmi-snap-btn {
  position: relative;
  border: 1px solid var(--hmi-line);
  border-radius: 12px;
  padding: 0;
  overflow: hidden;
  background: #040706;
  max-width: 440px;
  width: 100%;
  cursor: pointer;
  display: block;
}
.hmi-snap-img {
  width: 100%;
  height: auto;
  display: block;
}
.hmi-snap-hint {
  position: absolute;
  right: 10px;
  bottom: 10px;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(4, 8, 6, 0.78);
  color: #fff;
  font-size: 12px;
}
.hmi-snap-modal {
  position: fixed;
  inset: 0;
  z-index: 54;
  background: rgba(0, 0, 0, 0.72);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.hmi-snap-modal-card {
  width: min(820px, 92vw);
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  border-radius: 16px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.hmi-snap-modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 17px;
  font-weight: 700;
}
.hmi-snap-close {
  border: 1px solid var(--hmi-line);
  border-radius: 10px;
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  padding: 6px 14px;
  font-size: 15px;
  cursor: pointer;
}
.hmi-snap-modal-img {
  width: 100%;
  height: auto;
  border-radius: 10px;
  display: block;
}

@media (max-width: 960px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .two-col { grid-template-columns: 1fr; }
}
</style>
