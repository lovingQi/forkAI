<template>
  <div class="history-page" data-testid="web-history-page">
    <!-- 顶栏：标题 + 视图切换 + 导出与清理 -->
    <header class="page-head">
      <div class="head-left">
        <div class="title-block">
          <span class="kicker">TASK HISTORY</span>
          <h1>任务记录</h1>
        </div>
        <div class="view-tabs" role="tablist" aria-label="任务记录模式">
          <button
            type="button"
            role="tab"
            data-testid="web-history-tab-list"
            :aria-selected="activeView === 'list'"
            class="vtab"
            :class="{ active: activeView === 'list' }"
            @click="activeView = 'list'"
          >
            明细与排查
            <span class="badge">{{ total }}</span>
          </button>
          <button
            type="button"
            role="tab"
            data-testid="web-history-tab-stats"
            :aria-selected="activeView === 'stats'"
            class="vtab"
            :class="{ active: activeView === 'stats' }"
            @click="openStatsView"
          >
            统计看板
          </button>
        </div>
      </div>

      <div class="head-actions">
        <el-button size="small" :loading="loadingList || loadingStats" @click="refreshAll">刷新</el-button>
        <el-dropdown trigger="click" @command="onExport">
          <el-button size="small" data-testid="web-history-export-btn">导出</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="csv">导出 CSV（表格）</el-dropdown-item>
              <el-dropdown-item command="json">导出 JSON（含 Trace 快照）</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-button size="small" type="danger" plain data-testid="web-history-cleanup-btn" @click="openCleanupDialog">
          清理记录
        </el-button>
      </div>
    </header>

    <!-- ===== 视图 1：明细与排查 ===== -->
    <template v-if="activeView === 'list'">
      <section class="filter-bar">
        <el-input
          v-model="q"
          size="small"
          clearable
          placeholder="搜索任务名 / 故障码 / 步骤..."
          class="f-search"
          @keyup.enter="applyFilters"
          @clear="applyFilters"
        />
        <el-select v-model="statusFilter" size="small" clearable placeholder="全部状态" class="f-sel" @change="applyFilters">
          <el-option label="完成" value="succeeded" />
          <el-option label="失败" value="failed" />
          <el-option label="已取消" value="cancelled" />
        </el-select>
        <el-select v-model="categoryFilter" size="small" clearable placeholder="全部分类" class="f-sel" @change="applyFilters">
          <el-option v-for="c in CATEGORY_OPTIONS" :key="c.value" :label="c.label" :value="c.value" />
        </el-select>
        <el-select v-model="sourceFilter" size="small" clearable placeholder="全部来源" class="f-sel" @change="applyFilters">
          <el-option v-for="s in SOURCE_OPTIONS" :key="s.value" :label="s.label" :value="s.value" />
        </el-select>
        <el-select v-model="mapFilter" size="small" clearable placeholder="全部地图" class="f-sel" @change="applyFilters">
          <el-option v-for="m in availableMaps" :key="m" :label="m" :value="m" />
        </el-select>
        <div class="date-inputs">
          <input v-model="fromDate" type="date" class="date-inp" aria-label="起始日期" @change="applyFilters" />
          <span class="dash">~</span>
          <input v-model="toDate" type="date" class="date-inp" aria-label="截止日期" @change="applyFilters" />
        </div>
        <span v-if="hourFilter != null" class="hour-chip">
          时段 {{ String(hourFilter).padStart(2, '0') }}:00
          <button type="button" @click="clearHour">×</button>
        </span>
        <el-button size="small" @click="applyFilters">查询</el-button>
        <el-button v-if="hasAnyFilter" size="small" text @click="resetFilters">重置</el-button>
      </section>

      <div class="split" data-testid="web-history-list-view">
        <!-- 左侧任务列表 -->
        <aside class="list-col">
          <div class="col-head">
            <span>匹配记录 {{ total }} 条</span>
            <span v-if="retainDaysHint" class="muted">按天归档 · 保留 {{ retainDaysHint }} 天</span>
          </div>

          <div v-if="items.length" class="record-list">
            <article
              v-for="item in items"
              :key="item.runId"
              class="rec-item"
              :class="[`st-${tone(item.status)}`, { selected: selectedId === item.runId }]"
              @click="selectRun(item.runId)"
            >
              <div class="rec-top">
                <i class="st-dot" :class="tone(item.status)" />
                <strong class="rec-name">{{ item.flowName || item.flowId }}</strong>
                <span class="st-tag" :class="tone(item.status)">{{ statusText(item.status) }}</span>
              </div>

              <div class="rec-tags">
                <span class="mini-tag cat" :style="{ '--tc': CATEGORY_COLORS[item.category] || '#64748b' }">
                  {{ item.categoryLabel }}
                </span>
                <span class="mini-tag">{{ item.sourceLabel }}</span>
                <span v-if="item.clientIp" class="mini-tag mono">{{ item.clientIp }}</span>
                <span v-if="item.mapName" class="mini-tag">{{ item.mapName }}</span>
                <span v-if="item.loop?.isLoop" class="mini-tag loop">
                  ↻ {{ item.loop.completedRounds }}{{ item.loop.maxIterations ? `/${item.loop.maxIterations}` : '' }}轮
                </span>
              </div>

              <div class="rec-foot">
                <span>{{ formatDateTime(item.startedTs) }}</span>
                <span>{{ formatShortDur(item.durMs) }}</span>
                <span v-if="item.stepSummary?.total">{{ item.stepSummary.succeeded }}/{{ item.stepSummary.total }}步</span>
                <span v-if="item.palletSnapshot" class="snap-tag">检测图</span>
                <span v-if="item.traceCount > 0" class="trace-tag">TRACE {{ item.traceCount }}</span>
              </div>

              <div v-if="item.status === 'failed' && item.failure?.code" class="rec-err">
                [{{ item.failure.code }}] {{ item.failure.title }}
              </div>
              <div v-else-if="item.status === 'cancelled' && item.cancelReasonText" class="rec-cancel">
                取消原因：{{ item.cancelReasonText }}
              </div>
            </article>

            <div v-if="hasMore" class="more-wrap">
              <el-button size="small" :loading="loadingMore" @click="loadMore">
                加载更多（{{ items.length }}/{{ total }}）
              </el-button>
            </div>
          </div>

          <div v-else class="col-empty">
            暂无符合条件的任务记录
          </div>
        </aside>

        <!-- 右侧详情工作区 -->
        <section class="detail-col" data-testid="web-history-detail">
          <div v-if="loadingDetail" class="col-empty">正在加载任务详情...</div>
          <div v-else-if="!detail" class="col-empty">从左侧选择一条任务记录查看步骤耗时、故障归因与关联 Trace 日志快照</div>
          <div v-else class="detail-scroll">
            <div class="d-head">
              <div class="d-title-wrap">
                <div class="d-title-row">
                  <h2>{{ detail.flowName }}</h2>
                  <span class="st-tag lg" :class="tone(detail.status)">{{ statusText(detail.status) }}</span>
                </div>
                <div class="d-sub">
                  <span>runId: {{ detail.runId }}</span>
                  <span v-if="detail.traceId">traceId: #{{ detail.traceId }}</span>
                  <span>flowId: {{ detail.flowId || '-' }}</span>
                </div>
              </div>
              <div class="d-actions">
                <el-button v-if="canOpenFlow(detail)" size="small" @click="openInFlowEditor(detail)">
                  查看流程
                </el-button>
                <el-button size="small" type="danger" plain data-testid="web-history-delete-one" @click="confirmDeleteOne(detail)">
                  删除
                </el-button>
              </div>
            </div>

            <!-- 元数据格 -->
            <div class="meta-grid">
              <div class="mg-cell">
                <span class="mg-k">业务分类</span>
                <span class="mg-v">{{ detail.categoryLabel }}</span>
              </div>
              <div class="mg-cell">
                <span class="mg-k">触发来源</span>
                <span class="mg-v">
                  {{ detail.sourceLabel }}
                  <span v-if="detail.clientIp" class="mono">（{{ detail.clientIp }}）</span>
                </span>
              </div>
              <div v-if="detail.stopClientIp" class="mg-cell">
                <span class="mg-k">停止来源 IP</span>
                <span class="mg-v mono">{{ detail.stopClientIp }}</span>
              </div>
              <div class="mg-cell">
                <span class="mg-k">起止时间</span>
                <span class="mg-v mono">{{ formatDateTime(detail.startedTs) }} → {{ formatTimeOnly(detail.endedTs) }}</span>
              </div>
              <div class="mg-cell">
                <span class="mg-k">总耗时</span>
                <span class="mg-v mono">{{ formatDurationMs(detail.durMs) }}</span>
              </div>
              <div class="mg-cell">
                <span class="mg-k">所在地图</span>
                <span class="mg-v">{{ detail.mapName || '未记录' }}</span>
              </div>
              <div class="mg-cell">
                <span class="mg-k">电量变化</span>
                <span class="mg-v mono">{{ batteryDelta(detail) }}</span>
              </div>
              <div v-if="detail.loop?.isLoop" class="mg-cell">
                <span class="mg-k">循环轮次</span>
                <span class="mg-v mono">
                  已完成 {{ detail.loop.completedRounds }} 轮{{ detail.loop.maxIterations ? ` / 上限 ${detail.loop.maxIterations} 轮` : '（无限循环）' }}
                </span>
              </div>
              <div v-if="detail.status === 'cancelled'" class="mg-cell">
                <span class="mg-k">取消原因</span>
                <span class="mg-v warn">{{ detail.cancelReasonText || '已取消' }}</span>
              </div>
              <div v-if="detail.routeName" class="mg-cell">
                <span class="mg-k">外部路线</span>
                <span class="mg-v mono">{{ detail.routeName }}<template v-if="detail.routeId"> #{{ detail.routeId }}</template></span>
              </div>
            </div>

            <!-- 失败诊断区 -->
            <div v-if="detail.failure && detail.failure.code" class="d-card danger-card">
              <div class="card-h">
                <span>失败归因与排查</span>
                <span class="err-code">{{ detail.failure.code }}</span>
              </div>
              <div class="fail-title">{{ detail.failure.title }}</div>
              <div class="fail-meta">
                <span>分类：{{ detail.failure.category || '任务执行' }}</span>
                <span>来源：{{ sourceLabel(detail.failure.source) }}</span>
                <span v-if="detail.failure.nodeLabel">失败步骤：{{ detail.failure.nodeLabel }}</span>
                <span v-if="detail.failure.ts">车端时间：{{ detail.failure.ts }}</span>
              </div>
              <p v-if="detail.failure.detail && detail.failure.detail !== detail.failure.title" class="fail-raw">
                原始载荷：{{ detail.failure.detail }}
              </p>
              <div v-if="detail.failure.suggestion" class="fail-guide">
                排查建议：{{ detail.failure.suggestion }}
              </div>
            </div>

            <!-- 栈板识别过程与末帧第一视角快照 -->
            <div v-if="detail.palletSnapshot || detail.palletDiag" class="d-card" data-testid="web-history-pallet-snapshot">
              <div class="card-h snap-head">
                <div class="snap-head-l">
                  <span>栈板识别过程与末帧第一视角快照</span>
                  <span
                    v-if="detail.palletSnapshot"
                    class="snap-kind-badge"
                    :class="detail.palletSnapshot.imageKind === 'live_rgb' ? 'raw' : 'yolo'"
                  >
                    {{ detail.palletSnapshot.imageKind === 'live_rgb' ? '相机原图（未检出红框）' : 'YOLO检测图' }}
                  </span>
                </div>
                <div class="snap-head-r">
                  <button
                    v-if="detail.palletSnapshot && snapshotGuides"
                    type="button"
                    class="snap-guide-btn"
                    :class="{ on: showSnapshotGuides }"
                    @click="showSnapshotGuides = !showSnapshotGuides"
                  >
                    引导线
                  </button>
                  <span v-if="detail.palletSnapshot" class="muted mono">
                    {{ formatDateTime(detail.palletSnapshot.capturedAt) }}
                    · {{ detail.palletSnapshot.width }}×{{ detail.palletSnapshot.height }}
                  </span>
                </div>
              </div>

              <!-- 识别小阶段轨迹 -->
              <div v-if="detail.palletDiag" class="pallet-diag-summary" data-testid="web-history-pallet-diag">
                <div v-if="detail.palletDiag.stageHistory?.length" class="stage-trail">
                  <template v-for="(st, idx) in detail.palletDiag.stageHistory" :key="`${st.stage}-${st.ts}-${idx}`">
                    <span v-if="idx > 0" class="stage-arrow">→</span>
                    <span
                      class="stage-pill"
                      :class="{
                        fail: st.stage === 'Failed' || st.stage === 'Stopped',
                        ok: st.stage === 'Succeed',
                        stuck:
                          detail.status === 'failed' &&
                          st.stage === detail.palletDiag.lastActiveStage &&
                          st.stage !== 'Failed'
                      }"
                    >
                      {{ palletStageName(st.stage) }}
                    </span>
                  </template>
                </div>
                <div class="diag-metrics mono">
                  <span v-if="detail.palletDiag.lastActiveStage">
                    终止前阶段：<b>{{ palletStageName(detail.palletDiag.lastActiveStage) }}</b>
                  </span>
                  <span>
                    攒帧：<b>{{ detail.palletDiag.sampleCount ?? 0 }}/{{ detail.palletDiag.needFrames ?? 10 }}</b>
                    <template v-if="detail.palletDiag.filtered">（KF融合）</template>
                  </span>
                  <span v-if="detail.palletDiag.rawLocal">
                    局部观测：X {{ Math.round(detail.palletDiag.rawLocal.x) }} · Y {{ Math.round(detail.palletDiag.rawLocal.y) }} mm · θ {{ detail.palletDiag.rawLocal.th.toFixed(1) }}°
                  </span>
                  <span v-else class="warn-txt">未收到有效栈板位姿帧</span>
                  <span v-if="detail.palletDiag.alignment">
                    中轴偏差：横偏 {{ signedNum(detail.palletDiag.alignment.lateralMm, 0) }} mm · 航偏 {{ signedNum(detail.palletDiag.alignment.headingDeg, 1) }}° · 距前沿 {{ Math.round(detail.palletDiag.alignment.longitudinalMm) }} mm
                  </span>
                  <span v-if="detail.palletDiag.timeSync" data-testid="web-history-pallet-time-sync">
                    时间同步：末帧 <b :class="timeSyncSeverity(detail.palletDiag.timeSync)">{{ formatSignedMs(detail.palletDiag.timeSync.poseDiffMs) }}</b>
                    · 峰值 {{ detail.palletDiag.timeSync.maxAbsPoseDiffMs }} ms
                    · 相机延迟 {{ detail.palletDiag.timeSync.camAgeMs }} ms
                    <template v-if="detail.palletDiag.timeSync.syncRejectCount > 0">
                      · <b class="bad">超限拒帧 {{ detail.palletDiag.timeSync.syncRejectCount }}</b>
                    </template>
                  </span>
                </div>
              </div>

              <div v-if="detail.palletSnapshot" class="snap-box">
                <div v-if="snapshotLoading" class="snap-placeholder">正在加载检测图快照...</div>
                <div v-else-if="snapshotError" class="snap-placeholder warn">{{ snapshotError }}</div>
                <button
                  v-else-if="snapshotUrl"
                  type="button"
                  class="snap-thumb-btn"
                  data-testid="web-history-pallet-snapshot-open"
                  title="点击放大查看"
                  @click="snapshotModalOpen = true"
                >
                  <div class="snap-media">
                    <img
                      :src="snapshotUrl"
                      alt="栈板识别末帧第一视角快照"
                      class="snap-thumb"
                      data-testid="web-history-pallet-snapshot-img"
                    />
                    <svg
                      v-if="showSnapshotGuides && snapshotGuides"
                      class="snap-guides-svg"
                      :viewBox="`0 0 ${snapshotGuides.width} ${snapshotGuides.height}`"
                      preserveAspectRatio="none"
                      aria-hidden="true"
                    >
                      <line :x1="snapshotGuides.centerLine.p1.x" :y1="snapshotGuides.centerLine.p1.y" :x2="snapshotGuides.centerLine.p2.x" :y2="snapshotGuides.centerLine.p2.y" class="sg-axis" />
                      <line :x1="snapshotGuides.leftForkLine.p1.x" :y1="snapshotGuides.leftForkLine.p1.y" :x2="snapshotGuides.leftForkLine.p2.x" :y2="snapshotGuides.leftForkLine.p2.y" class="sg-fork" />
                      <line :x1="snapshotGuides.rightForkLine.p1.x" :y1="snapshotGuides.rightForkLine.p1.y" :x2="snapshotGuides.rightForkLine.p2.x" :y2="snapshotGuides.rightForkLine.p2.y" class="sg-fork" />
                      <g v-for="tk in snapshotGuides.distanceTicks" :key="tk.distMm">
                        <line :x1="tk.p1.x" :y1="tk.p1.y" :x2="tk.p2.x" :y2="tk.p2.y" class="sg-tick" />
                        <text :x="tk.p2.x + 6" :y="tk.p2.y + 4" class="sg-tick-lbl">{{ tk.label }}</text>
                      </g>
                      <circle v-if="snapshotGuides.vanishingPoint" :cx="snapshotGuides.vanishingPoint.x" :cy="snapshotGuides.vanishingPoint.y" r="6" class="sg-vp" />
                    </svg>
                  </div>
                  <span class="snap-hint">点击放大查看原图</span>
                </button>
              </div>
            </div>

            <!-- 步骤执行明细 -->
            <div class="d-card">
              <div class="card-h">
                <span>步骤执行明细与耗时占比</span>
                <span class="muted">
                  {{ detail.stepSummary.succeeded }}/{{ detail.stepSummary.total }} 完成
                </span>
              </div>
              <StepTimelineBar :steps="detail.steps" />
            </div>

            <!-- 关联 Trace 关键日志快照 -->
            <div class="d-card" data-testid="web-history-trace-panel">
              <div class="card-h trace-h">
                <div class="trace-h-left">
                  <span>关联 TRACE 日志快照</span>
                  <span class="muted">{{ filteredTrace.length }} / {{ (detail.traceSnapshot || []).length }} 条（重启持久保留）</span>
                </div>
                <div class="trace-h-right">
                  <div class="cat-flts">
                    <button
                      v-for="c in CATS"
                      :key="c.id"
                      type="button"
                      class="cat-flt"
                      :class="{ off: !traceCatOn[c.id] }"
                      :style="{ color: traceCatOn[c.id] ? c.color : 'var(--hud-skip)' }"
                      @click="traceCatOn[c.id] = !traceCatOn[c.id]"
                    >
                      {{ c.id }}
                    </button>
                  </div>
                  <el-button
                    v-if="(detail.traceSnapshot || []).length"
                    size="small"
                    text
                    @click="copyTrace(detail)"
                  >
                    复制日志
                  </el-button>
                </div>
              </div>

              <div v-if="filteredTrace.length" class="trace-rows">
                <div v-for="(e, idx) in filteredTrace" :key="`${e.ts}-${idx}`" class="t-row" :class="e.status">
                  <span class="t-ts">{{ formatTraceTs(e.ts) }}</span>
                  <span class="t-cat" :style="{ color: catMeta(e.cat).color }">[{{ e.cat }}]</span>
                  <span class="t-zh">{{ catMeta(e.cat).zh }}</span>
                  <span class="t-msg">{{ e.msg }}</span>
                  <span class="t-ms">{{ e.durMs != null ? `${e.durMs}ms` : '' }}</span>
                </div>
              </div>
              <div v-else class="trace-empty">
                {{ (detail.traceSnapshot || []).length ? '当前日志类别筛选下无条目' : '该条记录未包含 Trace 日志快照（可能为历史迁移数据）' }}
              </div>
            </div>
          </div>
        </section>
      </div>
    </template>

    <!-- ===== 视图 2：统计看板 ===== -->
    <div v-else class="stats-view" data-testid="web-history-stats-view">
      <section class="stats-bar">
        <div class="range-group">
          <button
            v-for="r in rangeOptions"
            :key="r.value"
            type="button"
            class="rbtn"
            :class="{ active: statsRange === r.value }"
            @click="switchRange(r.value)"
          >
            {{ r.label }}
          </button>
        </div>

        <div class="period-ctrl">
          <el-button size="small" @click="stepPeriod(-1)">‹ 上一{{ rangeUnit }}</el-button>
          <span class="p-lbl">{{ stats?.period.label || statsAnchor }}</span>
          <el-button size="small" :disabled="isLatestPeriod" @click="stepPeriod(1)">下一{{ rangeUnit }} ›</el-button>
          <el-button v-if="!isLatestPeriod" size="small" text @click="jumpToday">回到今{{ rangeUnit }}</el-button>
        </div>

        <div class="stats-flts">
          <el-select v-model="statsSourceFilter" size="small" clearable placeholder="全部来源" class="f-sel" @change="fetchStats">
            <el-option v-for="s in SOURCE_OPTIONS" :key="s.value" :label="s.label" :value="s.value" />
          </el-select>
          <el-select v-model="statsMapFilter" size="small" clearable placeholder="全部地图" class="f-sel" @change="fetchStats">
            <el-option v-for="m in statsMaps" :key="m" :label="m" :value="m" />
          </el-select>
        </div>
      </section>

      <div v-if="stats" class="stats-body">
        <!-- 5 项 KPI 卡 -->
        <div class="kpi-row">
          <div class="kpi-card ring-card">
            <SuccessRateRing :rate="stats.kpi.successRate" :total="stats.kpi.total" :size="96" :stroke="9" subtitle="成功率" />
            <div class="ring-stats">
              <div><i class="st-dot ok" />完成 <b>{{ stats.kpi.succeeded }}</b></div>
              <div><i class="st-dot muted" />取消 <b>{{ stats.kpi.cancelled }}</b></div>
              <div><i class="st-dot danger" />失败 <b>{{ stats.kpi.failed }}</b></div>
            </div>
          </div>

          <div class="kpi-card">
            <span class="k-lbl">总任务数</span>
            <strong class="k-val">{{ stats.kpi.total }}</strong>
            <span class="k-sub">
              较上{{ rangeUnit }}
              <b :class="stats.kpi.delta.total >= 0 ? 'ok' : 'muted'">
                {{ stats.kpi.delta.total >= 0 ? `+${stats.kpi.delta.total}` : stats.kpi.delta.total }}
              </b>
              （上期 {{ stats.kpi.delta.prevTotal }}）
            </span>
          </div>

          <div class="kpi-card">
            <span class="k-lbl">累计 / 平均耗时</span>
            <strong class="k-val">{{ formatDurationMs(stats.kpi.totalDurMs) }}</strong>
            <span class="k-sub">平均每次 {{ formatDurationMs(stats.kpi.avgDurMs) }}</span>
          </div>

          <button type="button" class="kpi-card clickable" :class="{ alert: stats.kpi.failed > 0 }" @click="drillStatus('failed')">
            <span class="k-lbl">失败次数</span>
            <strong class="k-val" :class="stats.kpi.failed > 0 ? 'danger' : 'ok'">{{ stats.kpi.failed }}</strong>
            <span class="k-sub">{{ stats.kpi.failed > 0 ? '点击查看全部失败记录 →' : '当前周期无失败' }}</span>
          </button>

          <div class="kpi-card">
            <span class="k-lbl">循环轮次 / 耗电估算</span>
            <strong class="k-val">{{ stats.kpi.loopRounds }} 轮</strong>
            <span class="k-sub">累计净耗电约 {{ stats.kpi.batteryUsedPct }}%</span>
          </div>
        </div>

        <!-- 周期趋势图 / 月历热力图 -->
        <section class="s-card">
          <div class="card-h">
            <span>{{ trendTitle }}</span>
            <div class="trend-tools">
              <div v-if="statsRange === 'month'" class="mini-seg">
                <button type="button" :class="{ active: monthMode === 'bar' }" @click="monthMode = 'bar'">柱状图</button>
                <button type="button" :class="{ active: monthMode === 'heatmap' }" @click="monthMode = 'heatmap'">热力日历</button>
              </div>
              <span class="muted">归档保留 {{ stats.retainDays }} 天 · 点击下钻明细</span>
            </div>
          </div>
          <MonthHeatmap
            v-if="statsRange === 'month' && monthMode === 'heatmap'"
            :buckets="stats.buckets"
            @select="drillBucket"
          />
          <TrendStackedChart
            v-else
            :buckets="stats.buckets"
            :show-rate-line="statsRange === 'week'"
            :height="210"
            @select="drillBucket"
          />
        </section>

        <!-- 分类统计 + 来源与高频流程 -->
        <div class="grid-2">
          <section class="s-card">
            <div class="card-h">
              <span>按任务分类统计</span>
              <span class="muted">点击分类下钻明细</span>
            </div>
            <CategoryDonutChart :items="stats.byCategory" :size="136" :stroke="16" @select="drillCategory" />
            <div v-if="stats.bySource.length" class="sub-block">
              <div class="sub-h">触发来源占比</div>
              <SourceRatioBar :items="stats.bySource" @select="drillSource" />
            </div>
          </section>

          <section class="s-card">
            <div class="card-h">
              <span>高频任务 Top 5</span>
              <span class="muted">点击按任务名筛选</span>
            </div>
            <div v-if="stats.topFlows.length" class="flow-table">
              <button
                v-for="fl in stats.topFlows"
                :key="fl.flowName"
                type="button"
                class="ft-row"
                @click="drillKeyword(fl.flowName)"
              >
                <div class="ft-main">
                  <strong class="ft-name">{{ fl.flowName }}</strong>
                  <span class="mini-tag cat" :style="{ '--tc': CATEGORY_COLORS[fl.category] || '#64748b' }">{{ fl.categoryLabel }}</span>
                </div>
                <div class="ft-nums">
                  <span><b>{{ fl.total }}</b> 次</span>
                  <span :class="fl.successRate >= 90 ? 'ok' : fl.successRate >= 70 ? 'warn' : 'danger'">成 {{ fl.successRate }}%</span>
                  <span class="muted">均 {{ formatShortDur(fl.avgDurMs) }}</span>
                </div>
              </button>
            </div>
            <div v-else class="trace-empty">当前周期暂无任务执行记录</div>
          </section>
        </div>

        <!-- 失败归因 Top 5 -->
        <section class="s-card">
          <div class="card-h">
            <span>失败归因 Top 5</span>
            <span class="muted">点击故障码查看对应失败任务</span>
          </div>
          <div v-if="stats.topFailures.length" class="fail-rank">
            <button
              v-for="f in stats.topFailures"
              :key="f.code"
              type="button"
              class="fr-row"
              @click="drillFailure(f.code)"
            >
              <div class="fr-head">
                <span class="err-code">{{ f.code }}</span>
                <strong class="fr-title">{{ f.title }}</strong>
                <span class="mini-tag">{{ f.category }}</span>
                <span class="fr-cnt">{{ f.count }} 次（{{ f.ratio }}%）</span>
              </div>
              <div class="fr-bar">
                <div class="fr-fill" :style="{ width: `${Math.max(6, f.ratio)}%` }" />
              </div>
            </button>
          </div>
          <div v-else class="trace-empty ok-empty">本周期无失败任务记录</div>
        </section>
      </div>
    </div>

    <!-- 清理记录弹窗 -->
    <el-dialog
      v-model="cleanupVisible"
      title="清理任务记录"
      width="440px"
      class="auth-dialog"
      data-testid="web-history-cleanup-dialog"
    >
      <div class="clean-body">
        <p class="clean-warn">清理操作将永久删除磁盘中对应的按天归档文件，不可恢复。</p>
        <el-radio-group v-model="cleanupMode" class="clean-radios">
          <el-radio value="before_date">清理指定日期之前的历史记录</el-radio>
          <el-radio value="day">清理指定某一天的全部记录</el-radio>
          <el-radio value="all">清空全部任务记录</el-radio>
        </el-radio-group>

        <div v-if="cleanupMode !== 'all'" class="clean-field">
          <label>{{ cleanupMode === 'before_date' ? '删除早于此日期的记录：' : '删除此日期的记录：' }}</label>
          <input v-model="cleanupDate" type="date" class="date-inp full" />
        </div>

        <el-checkbox v-else v-model="cleanupConfirmAll">
          我确认永久清空所有任务记录与归档文件
        </el-checkbox>
      </div>

      <template #footer>
        <el-button @click="cleanupVisible = false">取消</el-button>
        <el-button
          type="danger"
          :loading="cleaning"
          :disabled="cleanupMode === 'all' && !cleanupConfirmAll"
          data-testid="web-history-cleanup-submit"
          @click="submitCleanup"
        >
          确认清理
        </el-button>
      </template>
    </el-dialog>

    <!-- 栈板检测快照放大预览弹窗 -->
    <el-dialog
      v-model="snapshotModalOpen"
      title="栈板识别末帧检测快照"
      width="min(860px, 94vw)"
      class="auth-dialog"
      data-testid="web-history-pallet-snapshot-dialog"
    >
      <div v-if="detail?.palletSnapshot" class="snap-modal-meta mono">
        <span>拍摄时间：{{ formatDateTime(detail.palletSnapshot.capturedAt) }}</span>
        <span>来源：{{ detail.palletSnapshot.imageKind === 'live_rgb' ? '相机原图（未检出红框）' : 'YOLO检测图' }}</span>
        <span>分辨率：{{ detail.palletSnapshot.width }}×{{ detail.palletSnapshot.height }}</span>
        <span v-if="detail.palletSnapshot.sourceFile">源文件：{{ detail.palletSnapshot.sourceFile }}</span>
      </div>
      <div v-if="snapshotUrl" class="snap-media">
        <img :src="snapshotUrl" alt="栈板识别末帧第一视角快照原图" class="snap-modal-img" />
        <svg
          v-if="showSnapshotGuides && snapshotGuides"
          class="snap-guides-svg"
          :viewBox="`0 0 ${snapshotGuides.width} ${snapshotGuides.height}`"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <line :x1="snapshotGuides.centerLine.p1.x" :y1="snapshotGuides.centerLine.p1.y" :x2="snapshotGuides.centerLine.p2.x" :y2="snapshotGuides.centerLine.p2.y" class="sg-axis" />
          <line :x1="snapshotGuides.leftForkLine.p1.x" :y1="snapshotGuides.leftForkLine.p1.y" :x2="snapshotGuides.leftForkLine.p2.x" :y2="snapshotGuides.leftForkLine.p2.y" class="sg-fork" />
          <line :x1="snapshotGuides.rightForkLine.p1.x" :y1="snapshotGuides.rightForkLine.p1.y" :x2="snapshotGuides.rightForkLine.p2.x" :y2="snapshotGuides.rightForkLine.p2.y" class="sg-fork" />
          <g v-for="tk in snapshotGuides.distanceTicks" :key="tk.distMm">
            <line :x1="tk.p1.x" :y1="tk.p1.y" :x2="tk.p2.x" :y2="tk.p2.y" class="sg-tick" />
            <text :x="tk.p2.x + 6" :y="tk.p2.y + 4" class="sg-tick-lbl">{{ tk.label }}</text>
          </g>
          <circle v-if="snapshotGuides.vanishingPoint" :cx="snapshotGuides.vanishingPoint.x" :cy="snapshotGuides.vanishingPoint.y" r="6" class="sg-vp" />
        </svg>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  CATEGORY_COLORS,
  CATEGORY_OPTIONS,
  SOURCE_OPTIONS,
  cleanupHistory,
  deleteHistoryRun,
  exportHistoryFile,
  fetchHistoryPalletSnapshotBlob,
  formatDurationMs,
  formatShortDur,
  getHistoryDetail,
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
import { CATS, catMeta, type TraceCat } from '@/api/trace'
import CategoryDonutChart from '@/components/history/CategoryDonutChart.vue'
import MonthHeatmap from '@/components/history/MonthHeatmap.vue'
import SourceRatioBar from '@/components/history/SourceRatioBar.vue'
import StepTimelineBar from '@/components/history/StepTimelineBar.vue'
import SuccessRateRing from '@/components/history/SuccessRateRing.vue'
import TrendStackedChart from '@/components/history/TrendStackedChart.vue'
import { useTraceStore } from '@/stores/trace'
import { sourceLabel } from '@/utils/faults'
import { buildFpvForkGuides, formatPalletStage, formatSignedMs, timeSyncSeverity } from '@/utils/pallet'

const router = useRouter()
const trace = useTraceStore()

const activeView = ref<'list' | 'stats'>('list')

// 列表与筛选状态
const items = ref<HistoryRecord[]>([])
const total = ref(0)
const hasMore = ref(false)
const availableMaps = ref<string[]>([])
const loadingList = ref(false)
const loadingMore = ref(false)

const q = ref('')
const statusFilter = ref('')
const categoryFilter = ref('')
const sourceFilter = ref('')
const mapFilter = ref('')
const fromDate = ref('')
const toDate = ref('')
const hourFilter = ref<number | null>(null)

// 右侧详情
const selectedId = ref<string | null>(null)
const detail = ref<HistoryRecord | null>(null)
const loadingDetail = ref(false)
const snapshotUrl = ref('')
const snapshotLoading = ref(false)
const snapshotError = ref('')
const snapshotModalOpen = ref(false)
const showSnapshotGuides = ref(true)
let snapshotSeq = 0

const snapshotGuides = computed(() => buildFpvForkGuides(detail.value?.palletSnapshot?.calibration))

function palletStageName(stage?: string) {
  if (!stage) return '未知'
  return formatPalletStage(stage, true)
}

function signedNum(v: number, digits: number) {
  const s = v.toFixed(digits)
  return v > 0 ? `+${s}` : s
}

function clearSnapshot() {
  snapshotSeq += 1
  if (snapshotUrl.value) {
    URL.revokeObjectURL(snapshotUrl.value)
    snapshotUrl.value = ''
  }
  snapshotLoading.value = false
  snapshotError.value = ''
  snapshotModalOpen.value = false
}

async function loadSnapshotFor(rec: HistoryRecord | null) {
  clearSnapshot()
  if (!rec?.palletSnapshot) return
  const seq = ++snapshotSeq
  snapshotLoading.value = true
  try {
    const blob = await fetchHistoryPalletSnapshotBlob(rec.runId)
    if (seq !== snapshotSeq) return
    snapshotUrl.value = URL.createObjectURL(blob)
  } catch {
    if (seq !== snapshotSeq) return
    snapshotError.value = '快照文件不存在或加载失败'
  } finally {
    if (seq === snapshotSeq) snapshotLoading.value = false
  }
}

watch(
  () => detail.value?.runId,
  () => {
    void loadSnapshotFor(detail.value)
  }
)

onBeforeUnmount(() => {
  clearSnapshot()
})

const traceCatOn = reactive<Record<string, boolean>>({})
for (const c of CATS) traceCatOn[c.id] = true

// 统计状态
const statsRange = ref<HistoryRange>('day')
const statsAnchor = ref(todayIso())
const statsSourceFilter = ref('')
const statsMapFilter = ref('')
const monthMode = ref<'bar' | 'heatmap'>('bar')
const stats = ref<HistoryStatsResult | null>(null)
const loadingStats = ref(false)
const retainDaysHint = ref<number>(90)

// 清理弹窗
const cleanupVisible = ref(false)
const cleanupMode = ref<'before_date' | 'day' | 'all'>('before_date')
const cleanupDate = ref(todayIso())
const cleanupConfirmAll = ref(false)
const cleaning = ref(false)

const rangeOptions: Array<{ value: HistoryRange; label: string }> = [
  { value: 'day', label: '按日' },
  { value: 'week', label: '按周' },
  { value: 'month', label: '按月' }
]

const rangeUnit = computed(() => (statsRange.value === 'day' ? '天' : statsRange.value === 'week' ? '周' : '月'))
const trendTitle = computed(() => {
  if (statsRange.value === 'day') return '24 小时任务分布'
  if (statsRange.value === 'week') return '本周每日任务趋势与成功率'
  return monthMode.value === 'heatmap' ? '本月作业热力日历' : '本月每日任务趋势'
})
const isLatestPeriod = computed(() => {
  const today = todayIso()
  if (!stats.value) return statsAnchor.value >= today
  return stats.value.period.endDate >= today
})
const statsMaps = computed(() => {
  const set = new Set([...availableMaps.value, ...(stats.value?.maps || [])])
  return Array.from(set).sort()
})
const hasAnyFilter = computed(() =>
  Boolean(q.value || statusFilter.value || categoryFilter.value || sourceFilter.value || mapFilter.value || fromDate.value || toDate.value || hourFilter.value != null)
)
const filteredTrace = computed(() => {
  const arr = detail.value?.traceSnapshot || []
  return arr.filter((e) => traceCatOn[e.cat as TraceCat] !== false)
})

function tone(status: string) {
  if (status === 'succeeded') return 'ok'
  if (status === 'failed') return 'danger'
  return 'muted'
}
function statusText(status: string) {
  if (status === 'succeeded') return '完成'
  if (status === 'failed') return '失败'
  if (status === 'cancelled') return '已取消'
  return status || '-'
}
function formatDateTime(ts?: number) {
  if (!ts) return '-'
  const d = new Date(ts)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}
function formatTimeOnly(ts?: number) {
  if (!ts) return '-'
  const d = new Date(ts)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}
function formatTraceTs(ts?: number) {
  if (!ts) return '--:--:--'
  const d = new Date(ts)
  const p = (n: number, w = 2) => String(n).padStart(w, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(Math.floor(d.getMilliseconds() / 100), 1)}`
}
function batteryDelta(rec: HistoryRecord) {
  const s = rec.batteryStart
  const e = rec.batteryEnd
  if (s == null && e == null) return '未记录'
  if (s != null && e != null) return `${Math.round(s)}% → ${Math.round(e)}%`
  return `${Math.round((s ?? e) as number)}%`
}
function canOpenFlow(rec: HistoryRecord) {
  const fid = rec.flowId || ''
  if (!fid || fid === 'hmi-adhoc') return false
  if (fid.startsWith('route:') || fid.startsWith('external:') || fid.startsWith('voice_')) return false
  return true
}
function openInFlowEditor(rec: HistoryRecord) {
  void router.push({ path: '/flow', query: { flowId: rec.flowId } })
}

function currentQueryParams() {
  return {
    q: q.value.trim(),
    status: statusFilter.value,
    category: categoryFilter.value,
    source: sourceFilter.value,
    mapName: mapFilter.value,
    fromDate: fromDate.value,
    toDate: toDate.value,
    hour: hourFilter.value
  }
}

async function fetchList(reset = true) {
  const offset = reset ? 0 : items.value.length
  if (reset) loadingList.value = true
  else loadingMore.value = true
  try {
    const res = await queryHistory({
      limit: 50,
      offset,
      ...currentQueryParams()
    })
    if (reset) {
      items.value = res.items
    } else {
      items.value = [...items.value, ...res.items]
    }
    total.value = res.total
    hasMore.value = res.hasMore
    availableMaps.value = res.maps
    if (reset) {
      if (selectedId.value && items.value.some((x) => x.runId === selectedId.value)) {
        await selectRun(selectedId.value)
      } else if (items.value.length) {
        await selectRun(items.value[0].runId)
      } else {
        selectedId.value = null
        detail.value = null
      }
    }
  } finally {
    loadingList.value = false
    loadingMore.value = false
  }
}

async function selectRun(runId: string) {
  selectedId.value = runId
  loadingDetail.value = true
  try {
    detail.value = await getHistoryDetail(runId)
  } catch {
    detail.value = items.value.find((x) => x.runId === runId) || null
  } finally {
    loadingDetail.value = false
  }
}

async function fetchStats() {
  loadingStats.value = true
  try {
    const res = await getHistoryStats({
      range: statsRange.value,
      anchor: statsAnchor.value,
      source: statsSourceFilter.value,
      mapName: statsMapFilter.value
    })
    stats.value = res
    retainDaysHint.value = res.retainDays
  } finally {
    loadingStats.value = false
  }
}

function applyFilters() {
  void fetchList(true)
}
function clearHour() {
  hourFilter.value = null
  void fetchList(true)
}
function resetFilters() {
  q.value = ''
  statusFilter.value = ''
  categoryFilter.value = ''
  sourceFilter.value = ''
  mapFilter.value = ''
  fromDate.value = ''
  toDate.value = ''
  hourFilter.value = null
  void fetchList(true)
}
function loadMore() {
  if (!hasMore.value || loadingMore.value) return
  void fetchList(false)
}
function openStatsView() {
  activeView.value = 'stats'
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

function drillStatus(st: string) {
  resetFilters()
  if (stats.value) {
    fromDate.value = stats.value.period.startDate
    toDate.value = stats.value.period.endDate
  }
  statusFilter.value = st
  activeView.value = 'list'
  void fetchList(true)
}
function drillBucket(bucket: HistoryBucket) {
  resetFilters()
  fromDate.value = bucket.date
  toDate.value = bucket.date
  hourFilter.value = bucket.hour
  activeView.value = 'list'
  void fetchList(true)
}
function drillCategory(cat: HistoryCategoryStat) {
  resetFilters()
  if (stats.value) {
    fromDate.value = stats.value.period.startDate
    toDate.value = stats.value.period.endDate
  }
  categoryFilter.value = cat.key
  activeView.value = 'list'
  void fetchList(true)
}
function drillSource(src: HistorySourceStat) {
  resetFilters()
  if (stats.value) {
    fromDate.value = stats.value.period.startDate
    toDate.value = stats.value.period.endDate
  }
  sourceFilter.value = src.key
  activeView.value = 'list'
  void fetchList(true)
}
function drillFailure(code: string) {
  resetFilters()
  if (stats.value) {
    fromDate.value = stats.value.period.startDate
    toDate.value = stats.value.period.endDate
  }
  statusFilter.value = 'failed'
  q.value = code
  activeView.value = 'list'
  void fetchList(true)
}
function drillKeyword(name: string) {
  resetFilters()
  if (stats.value) {
    fromDate.value = stats.value.period.startDate
    toDate.value = stats.value.period.endDate
  }
  q.value = name
  activeView.value = 'list'
  void fetchList(true)
}

async function copyTrace(rec: HistoryRecord) {
  const lines = filteredTrace.value.map(
    (e) => `${formatTraceTs(e.ts)} [${e.cat}] ${e.msg}${e.durMs != null ? ` (${e.durMs}ms)` : ''}`
  )
  const text = `# ${rec.flowName} (${rec.runId})\n` + lines.join('\n')
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('Trace 日志已复制到剪贴板')
  } catch {
    ElMessage.warning('剪贴板不可用，请手动复制')
  }
}

async function onExport(fmt: 'csv' | 'json') {
  try {
    const blob = await exportHistoryFile(fmt, currentQueryParams())
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `forkai-history-${todayIso()}.${fmt}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    ElMessage.success(`已导出 ${fmt.toUpperCase()} 文件`)
  } catch {
    ElMessage.error('导出失败')
  }
}

async function confirmDeleteOne(rec: HistoryRecord) {
  try {
    await ElMessageBox.confirm(`确认删除任务记录「${rec.flowName}」（${rec.runId}）？`, '删除记录', {
      type: 'warning',
      confirmButtonText: '确认删除',
      cancelButtonText: '取消'
    })
  } catch {
    return
  }
  try {
    await deleteHistoryRun(rec.runId)
    ElMessage.success('已删除该条记录')
    await refreshAll()
  } catch {
    ElMessage.error('删除失败')
  }
}

function openCleanupDialog() {
  cleanupMode.value = 'before_date'
  cleanupDate.value = todayIso()
  cleanupConfirmAll.value = false
  cleanupVisible.value = true
}

async function submitCleanup() {
  cleaning.value = true
  try {
    const res = await cleanupHistory({
      mode: cleanupMode.value,
      date: cleanupMode.value === 'all' ? undefined : cleanupDate.value,
      confirm: cleanupMode.value === 'all' ? cleanupConfirmAll.value : undefined
    })
    cleanupVisible.value = false
    ElMessage.success(`清理完成：删除 ${res.deletedRecords} 条记录（${res.deletedDays} 个日期归档）`)
    await refreshAll()
  } catch {
    ElMessage.error('清理失败，请检查参数')
  } finally {
    cleaning.value = false
  }
}

async function refreshAll() {
  await Promise.all([fetchList(true), fetchStats()])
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
.history-page {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 16px;
  box-sizing: border-box;
  overflow: hidden;
  color: var(--hud-text);
}

.page-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--hud-line);
}
.head-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px;
}
.title-block {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.kicker {
  font-family: var(--hud-mono);
  font-size: 11px;
  letter-spacing: 0.12em;
  color: var(--hud-accent);
}
.title-block h1 {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
}

.view-tabs {
  display: inline-flex;
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius-sm, 6px);
  background: var(--hud-surface-inset);
  padding: 2px;
  gap: 2px;
}
.vtab {
  border: 1px solid transparent;
  border-radius: var(--hud-radius-sm, 4px);
  background: transparent;
  color: var(--hud-muted);
  padding: 5px 14px;
  font-size: 13px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  transition: background-color 140ms ease, color 140ms ease;
}
.vtab:hover:not(.active) {
  background: var(--hud-surface-hover);
  color: var(--hud-text);
}
.vtab.active {
  color: var(--hud-accent);
  border-color: var(--hud-line-strong);
  background: var(--hud-accent-soft);
  font-weight: 700;
}
.vtab .badge {
  font-family: var(--hud-mono);
  font-size: 11px;
  padding: 0 5px;
  border: 1px solid var(--hud-line);
}

.head-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.filter-bar {
  flex: none;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--hud-line);
  background: var(--hud-panel);
}
.f-search { width: 220px; }
.f-sel { width: 118px; }
.date-inputs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.date-inp {
  height: 24px;
  padding: 0 6px;
  font-size: 12px;
  font-family: var(--hud-mono);
  color: var(--hud-text);
  background: var(--hud-bg-2);
  border: 1px solid var(--hud-line);
  border-radius: 3px;
  color-scheme: dark;
}
.date-inp.full {
  width: 100%;
  height: 32px;
  box-sizing: border-box;
}
.dash { color: var(--hud-muted); }
.hour-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  font-size: 12px;
  font-family: var(--hud-mono);
  color: var(--hud-accent);
  border: 1px solid var(--hud-line-strong);
  border-radius: var(--hud-radius-sm, 4px);
  background: var(--hud-accent-soft);
}
.hour-chip button {
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
}

.split {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 390px 1fr;
  gap: 12px;
  overflow: hidden;
}

.list-col,
.detail-col {
  min-height: 0;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--hud-line);
  background: var(--hud-panel);
  overflow: hidden;
}
.col-head {
  flex: none;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 12px;
  border-bottom: 1px solid var(--hud-line);
  font-size: 12px;
}
.record-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rec-item {
  padding: 10px 12px;
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius-sm, 6px);
  background: var(--hud-surface-inset);
  display: flex;
  flex-direction: column;
  gap: 6px;
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}
.rec-item:hover { border-color: var(--hud-line-strong); background: var(--hud-surface-hover); }
.rec-item.selected {
  border-color: var(--hud-accent);
  background: var(--hud-accent-soft);
}
.rec-top {
  display: flex;
  align-items: center;
  gap: 7px;
}
.st-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
  display: inline-block;
}
.st-dot.ok { background: var(--hud-done); }
.st-dot.danger { background: var(--hud-danger); }
.st-dot.muted { background: var(--hud-muted); }

.rec-name {
  flex: 1;
  min-width: 0;
  font-size: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.st-tag {
  font-size: 11px;
  font-family: var(--hud-mono);
  padding: 1px 6px;
  border: 1px solid var(--hud-line);
  flex-shrink: 0;
}
.st-tag.lg { font-size: 12px; padding: 2px 9px; }
.st-tag.ok { color: var(--hud-done); border-color: rgba(126, 231, 135, 0.45); }
.st-tag.danger { color: var(--hud-danger); border-color: rgba(255, 77, 79, 0.5); }
.st-tag.muted { color: var(--hud-muted); }

.rec-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.mini-tag {
  font-size: 11px;
  padding: 1px 6px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.09);
  color: var(--hud-muted);
}
.mini-tag.cat {
  color: var(--tc);
  border-color: color-mix(in srgb, var(--tc) 40%, transparent);
}
.mini-tag.loop { color: var(--hud-accent); }

.rec-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-family: var(--hud-mono);
  font-size: 11px;
  color: var(--hud-muted);
}
.trace-tag {
  margin-left: auto;
  color: var(--hud-info);
}
.rec-err {
  font-size: 12px;
  color: var(--hud-danger);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rec-cancel {
  font-size: 12px;
  color: var(--hud-warn);
}
.more-wrap {
  display: flex;
  justify-content: center;
  padding: 4px 0 8px;
}

.col-empty {
  flex: 1;
  display: grid;
  place-items: center;
  padding: 24px;
  text-align: center;
  color: var(--hud-muted);
  font-size: 13px;
}

.detail-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.d-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}
.d-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.d-title-row h2 {
  margin: 0;
  font-size: 20px;
}
.d-sub {
  margin-top: 4px;
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-family: var(--hud-mono);
  font-size: 11px;
  color: var(--hud-muted);
}
.d-actions {
  display: inline-flex;
  gap: 8px;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
  gap: 8px;
}
.mg-cell {
  padding: 8px 10px;
  border: 1px solid var(--hud-line);
  background: rgba(0, 0, 0, 0.22);
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.mg-k { font-size: 11px; color: var(--hud-muted); }
.mg-v { font-size: 13px; font-weight: 600; }
.mg-v.mono { font-family: var(--hud-mono); }
.mg-v.warn { color: var(--hud-warn); }

.d-card,
.s-card {
  padding: 12px 14px;
  border: 1px solid var(--hud-line);
  background: rgba(0, 0, 0, 0.24);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.danger-card {
  border-color: rgba(255, 77, 79, 0.55);
  background: rgba(255, 77, 79, 0.06);
}
.card-h {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
  font-weight: 700;
}
.err-code {
  font-family: var(--hud-mono);
  font-size: 12px;
  padding: 1px 7px;
  border: 1px solid var(--hud-danger);
  color: var(--hud-danger);
}
.fail-title { font-size: 15px; font-weight: 700; color: var(--hud-danger); }
.fail-meta { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--hud-muted); }
.fail-raw { margin: 0; font-size: 12px; color: var(--hud-text); word-break: break-word; }
.fail-guide {
  padding: 8px 10px;
  border-left: 3px solid var(--hud-warn);
  background: rgba(255, 197, 61, 0.08);
  font-size: 13px;
}

.trace-h { flex-wrap: wrap; }
.trace-h-left,
.trace-h-right {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.cat-flts { display: inline-flex; flex-wrap: wrap; gap: 4px; }
.cat-flt {
  border: 0;
  background: transparent;
  font-family: var(--hud-mono);
  font-size: 10px;
  cursor: pointer;
  padding: 0 3px;
}
.cat-flt.off { opacity: 0.4; text-decoration: line-through; }

.trace-rows {
  max-height: 280px;
  overflow: auto;
  font-family: var(--hud-mono);
  font-size: 12px;
  border-top: 1px solid var(--hud-line);
  padding-top: 6px;
}
.t-row {
  display: grid;
  grid-template-columns: 76px 60px 34px 1fr auto;
  gap: 6px;
  padding: 2px 0;
  align-items: baseline;
}
.t-row.fail .t-msg { color: var(--hud-danger); }
.t-row.warn .t-msg { color: var(--hud-warn); }
.t-ts, .t-zh, .t-ms { color: var(--hud-muted); }
.t-cat { font-weight: 700; }
.t-msg { word-break: break-word; }
.trace-empty { font-size: 12px; color: var(--hud-muted); padding: 8px 0; }
.ok-empty { color: var(--hud-done); }

/* ===== 统计看板 ===== */
.stats-view {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow: hidden;
}
.stats-bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 8px 12px;
  border: 1px solid var(--hud-line);
  background: var(--hud-panel);
}
.range-group,
.mini-seg {
  display: inline-flex;
  border: 1px solid var(--hud-line);
  padding: 2px;
  gap: 2px;
}
.rbtn,
.mini-seg button {
  border: 1px solid transparent;
  background: transparent;
  color: var(--hud-muted);
  padding: 4px 12px;
  font-size: 12px;
  cursor: pointer;
}
.rbtn.active,
.mini-seg button.active {
  color: var(--hud-accent);
  border-color: var(--hud-line-strong);
  background: var(--hud-accent-soft);
  font-weight: 700;
}
.period-ctrl,
.stats-flts,
.trend-tools {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.p-lbl {
  font-family: var(--hud-mono);
  font-size: 14px;
  font-weight: 700;
  min-width: 112px;
  text-align: center;
}

.stats-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-right: 2px;
}

.kpi-row {
  display: grid;
  grid-template-columns: 1.35fr repeat(4, 1fr);
  gap: 10px;
}
.kpi-card {
  padding: 12px 14px;
  border: 1px solid var(--hud-line);
  background: var(--hud-panel);
  color: var(--hud-text);
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 5px;
  text-align: left;
}
.kpi-card.ring-card {
  flex-direction: row;
  align-items: center;
  gap: 14px;
}
.kpi-card.clickable { cursor: pointer; }
.kpi-card.clickable:hover { border-color: var(--hud-line-strong); }
.kpi-card.alert { border-color: rgba(255, 77, 79, 0.6); }
.ring-stats {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--hud-muted);
}
.ring-stats > div { display: flex; align-items: center; gap: 6px; }
.ring-stats b { color: var(--hud-text); font-family: var(--hud-mono); }
.k-lbl { font-size: 12px; color: var(--hud-muted); }
.k-val { font-size: 24px; font-weight: 800; font-family: var(--hud-mono); }
.k-sub { font-size: 11px; color: var(--hud-muted); }

.ok { color: var(--hud-done); }
.warn { color: var(--hud-warn); }
.danger { color: var(--hud-danger); }
.muted { color: var(--hud-muted); }

.grid-2 {
  display: grid;
  grid-template-columns: 1.15fr 1fr;
  gap: 12px;
}
.sub-block {
  padding-top: 10px;
  border-top: 1px solid var(--hud-line);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sub-h { font-size: 12px; color: var(--hud-muted); font-weight: 600; }

.flow-table,
.fail-rank {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ft-row,
.fr-row {
  padding: 9px 11px;
  border: 1px solid var(--hud-line);
  background: rgba(0, 0, 0, 0.25);
  color: var(--hud-text);
  display: flex;
  flex-direction: column;
  gap: 6px;
  cursor: pointer;
  text-align: left;
}
.ft-row:hover,
.fr-row:hover { border-color: var(--hud-line-strong); }
.ft-main,
.ft-nums,
.fr-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.ft-name,
.fr-title {
  flex: 1;
  min-width: 0;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ft-nums {
  font-size: 12px;
  font-family: var(--hud-mono);
  gap: 14px;
}
.fr-cnt {
  font-family: var(--hud-mono);
  font-size: 12px;
  color: var(--hud-danger);
}
.fr-bar {
  height: 5px;
  background: rgba(255, 255, 255, 0.07);
  overflow: hidden;
}
.fr-fill {
  height: 100%;
  background: var(--hud-danger);
}

.clean-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.clean-warn {
  margin: 0;
  font-size: 12px;
  color: var(--hud-warn);
}
.clean-radios {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
}
.clean-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  color: var(--hud-muted);
}

.snap-tag {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  border: 1px solid rgba(34, 211, 238, 0.45);
  background: rgba(34, 211, 238, 0.14);
  color: #67e8f9;
}
.snap-box {
  display: flex;
  align-items: center;
  justify-content: center;
}
.snap-placeholder {
  width: 100%;
  padding: 20px;
  text-align: center;
  font-size: 12px;
  color: var(--hud-muted);
  background: rgba(0, 0, 0, 0.25);
  border-radius: 4px;
}
.snap-placeholder.warn {
  color: var(--hud-warn);
}
.snap-thumb-btn {
  position: relative;
  border: 1px solid rgba(34, 211, 238, 0.35);
  border-radius: 6px;
  padding: 0;
  background: #040706;
  overflow: hidden;
  cursor: zoom-in;
  max-width: 480px;
  width: 100%;
  display: block;
}
.snap-thumb {
  width: 100%;
  height: auto;
  display: block;
}
.snap-hint {
  position: absolute;
  right: 8px;
  bottom: 8px;
  padding: 2px 8px;
  font-size: 11px;
  border-radius: 4px;
  background: rgba(4, 8, 6, 0.78);
  border: 1px solid rgba(148, 163, 184, 0.35);
  color: #e2e8f0;
}
.snap-modal-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: var(--hud-muted);
  margin-bottom: 10px;
}
.snap-modal-img {
  width: 100%;
  height: auto;
  border-radius: 6px;
  border: 1px solid rgba(148, 163, 184, 0.25);
  display: block;
}
.snap-head {
  flex-wrap: wrap;
  gap: 8px;
}
.snap-head-l,
.snap-head-r {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.snap-kind-badge {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 3px;
}
.snap-kind-badge.yolo {
  background: rgba(34, 211, 238, 0.14);
  border: 1px solid rgba(34, 211, 238, 0.45);
  color: #67e8f9;
}
.snap-kind-badge.raw {
  background: rgba(245, 158, 11, 0.16);
  border: 1px solid rgba(245, 158, 11, 0.55);
  color: #fbbf24;
}
.snap-guide-btn {
  border: 1px solid rgba(148, 163, 184, 0.35);
  background: rgba(15, 23, 42, 0.7);
  color: #cbd5e1;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 4px;
  cursor: pointer;
}
.snap-guide-btn.on {
  border-color: rgba(34, 211, 238, 0.7);
  background: rgba(34, 211, 238, 0.2);
  color: #67e8f9;
}
.pallet-diag-summary {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
  padding: 8px 10px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.26);
  border: 1px solid rgba(148, 163, 184, 0.18);
}
.stage-trail {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  font-size: 11px;
}
.stage-arrow {
  color: var(--hud-muted);
}
.stage-pill {
  padding: 2px 7px;
  border-radius: 3px;
  background: rgba(148, 163, 184, 0.14);
  border: 1px solid rgba(148, 163, 184, 0.3);
  color: #e2e8f0;
}
.stage-pill.ok {
  background: rgba(34, 197, 94, 0.15);
  border-color: rgba(34, 197, 94, 0.5);
  color: #4ade80;
}
.stage-pill.stuck {
  background: rgba(245, 158, 11, 0.18);
  border-color: rgba(245, 158, 11, 0.55);
  color: #fbbf24;
  font-weight: 700;
}
.stage-pill.fail {
  background: rgba(239, 68, 68, 0.18);
  border-color: rgba(239, 68, 68, 0.55);
  color: #f87171;
  font-weight: 700;
}
.diag-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  font-size: 11px;
  color: var(--hud-muted);
}
.diag-metrics b {
  color: #e2e8f0;
}
.diag-metrics .warn-txt {
  color: #fbbf24;
}
.diag-metrics b.ok {
  color: #4ade80;
}
.diag-metrics b.warn {
  color: #fbbf24;
}
.diag-metrics b.bad {
  color: #f87171;
}
.snap-media {
  position: relative;
  width: 100%;
  display: block;
}
.snap-guides-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
.sg-axis {
  stroke: rgba(34, 211, 238, 0.78);
  stroke-width: 1.8;
}
.sg-fork {
  stroke: rgba(250, 204, 21, 0.88);
  stroke-width: 2.1;
}
.sg-tick {
  stroke: rgba(74, 222, 128, 0.72);
  stroke-width: 1.3;
  stroke-dasharray: 5 3;
}
.sg-tick-lbl {
  fill: #4ade80;
  font-size: 13px;
  font-family: Consolas, monospace;
  font-weight: 700;
  paint-order: stroke;
  stroke: rgba(4, 8, 6, 0.88);
  stroke-width: 3px;
}
.sg-vp {
  fill: none;
  stroke: rgba(34, 211, 238, 0.92);
  stroke-width: 1.8;
}

@media (max-width: 1120px) {
  .kpi-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .grid-2 { grid-template-columns: 1fr; }
}
@media (max-width: 900px) {
  .split {
    grid-template-columns: 1fr;
    grid-template-rows: minmax(220px, 44%) 1fr;
  }
}
@media (max-width: 767px) {
  .history-page {
    overflow-y: auto;
  }
  .split {
    flex: none;
    grid-template-columns: 1fr;
    grid-template-rows: auto auto;
    overflow: visible;
  }
  .list-col {
    max-height: 320px;
  }
  .detail-col {
    overflow: visible;
    min-height: 320px;
  }
  .filter-bar > * {
    flex: 1 1 130px;
  }
}
</style>
