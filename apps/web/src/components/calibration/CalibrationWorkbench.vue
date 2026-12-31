<template>
  <div
    class="cal-workbench"
    :class="[mode === 'hmi' ? 'mode-hmi' : 'mode-web', `theme-${stageTheme}`]"
    data-testid="calibration-workbench"
  >
    <!-- 顶部精简状态栏 -->
    <header class="cal-header">
      <div class="head-left">
        <button
          v-if="mode === 'hmi'"
          type="button"
          class="hmi-back-btn"
          :disabled="isRunning"
          data-testid="cal-hmi-back"
          @click="router.push('/hmi/settings')"
        >
          ‹ 更多设置
        </button>
        <h1>{{ mode === 'hmi' ? '自动标定' : '3D 自动标定' }}</h1>
        <span class="pill mono">{{ robotSubType }}</span>
        <span class="pill mono">{{ locMode === '3d' ? '3D 定位' : '2D 定位' }}</span>
        <span class="pill" :class="blocker ? 'danger' : 'ok'" data-testid="cal-readiness-pill">
          {{ blocker ? '需处理前置条件' : '车况就绪' }}
        </span>
      </div>

      <div class="head-right">
        <button
          v-if="mode === 'web'"
          type="button"
          class="ghost-btn"
          data-testid="cal-history-btn"
          @click="openHistory"
        >
          标定记录
        </button>
        <button
          type="button"
          class="ghost-btn"
          :disabled="loading"
          @click="refreshStatus"
        >
          {{ loading ? '刷新中...' : '刷新' }}
        </button>
      </div>
    </header>

    <!-- 待重启生效横幅 -->
    <div v-if="restartRequired && !isRunning" class="restart-bar" data-testid="cal-restart-banner">
      <span>激光外参（2D/3D）已写入车端配置，需重启 <code>urobot.service</code> 后在定位与 URDF 中生效。</span>
      <button
        type="button"
        class="warn-btn"
        :disabled="restarting || (!isLocal && !session.iAmHolder)"
        data-testid="cal-restart-btn"
        @click="confirmRestart"
      >
        {{ restarting ? '重启中...' : '立即重启导航服务' }}
      </button>
    </div>

    <!-- 主舞台：左 3D 真车视口 + 底部步骤条 | 右 精简控制/监控/验收栏 -->
    <div class="cal-main">
      <!-- 左侧舞台区：调试屏用 3D 真车，车载屏用轻量 2D 矢量示意（零 WebGL 防卡顿） -->
      <section class="stage-col">
        <div class="stage-wrap">
          <CalibrationVehicle2D
            v-if="mode === 'hmi'"
            :step-id="focusedStepId"
            :step-title="focusedStep?.name || focusedStepId"
            :step-summary="focusedStep?.summary || ''"
            :running="isRunning"
            :run-index-text="runIndexText"
            :sub-phase="vehicleCal?.sub_phase || ''"
            :progress-pct="Number(vehicleCal?.progress_pct || 0)"
            :countdown-sec="Number(vehicleCal?.countdown_sec || 0)"
            :fork-cycle="forkCycleCurrent"
            :theme="stageTheme"
            :callout-lines="activeCalloutLines"
            :voice-text="liveVoiceText"
            :bottom-left-text="stageBottomLeft"
            :bottom-right-text="stageBottomRight"
            :pose="robot.pose"
            :steer-angle-deg="robot.steerAngle"
            :vel-mmps="robot.vel[0]"
            :fork-height-mm="robot.forkInfo?.fork_height ?? null"
            :fork-cur-dis-mm="robot.forkInfo?.fork_cur_dis ?? null"
          />
          <CalibrationVehicle3D
            v-else
            :step-id="focusedStepId"
            :step-title="focusedStep?.name || focusedStepId"
            :step-summary="focusedStep?.summary || ''"
            :running="isRunning"
            :run-index-text="runIndexText"
            :sub-phase="vehicleCal?.sub_phase || ''"
            :progress-pct="Number(vehicleCal?.progress_pct || 0)"
            :countdown-sec="Number(vehicleCal?.countdown_sec || 0)"
            :fork-cycle="forkCycleCurrent"
            :theme="stageTheme"
            :callout-lines="activeCalloutLines"
            :voice-text="liveVoiceText"
            :bottom-left-text="stageBottomLeft"
            :bottom-right-text="stageBottomRight"
            :pose="robot.pose"
            :steer-angle-deg="robot.steerAngle"
            :vel-mmps="robot.vel[0]"
            :fork-height-mm="robot.forkInfo?.fork_height ?? null"
            :fork-cur-dis-mm="robot.forkInfo?.fork_cur_dis ?? null"
          />
        </div>

        <!-- 底部横向步骤时间轴（点击任意步骤即切 3D 机位、高亮部件并看真车数值） -->
        <div class="step-ribbon" data-testid="cal-step-ribbon">
          <button
            v-for="(step, idx) in catalog"
            :key="step.id"
            type="button"
            class="ribbon-item"
            :class="{
              focused: focusedStepId === step.id,
              planned: selectedIds.includes(step.id) && !isStepSkipped(step),
              done: sessionState?.stepStates?.[step.id] === 'done',
              running: sessionState?.stepStates?.[step.id] === 'running',
              failed: sessionState?.stepStates?.[step.id] === 'failed',
              skipped: isStepSkipped(step)
            }"
            :disabled="isStepSkipped(step)"
            :data-testid="`cal-ribbon-${step.id}`"
            @click="onRibbonClick(step)"
          >
            <span class="r-idx">{{ stepBadge(step, idx) }}</span>
            <span>{{ step.short }}</span>
          </button>
        </div>
      </section>

      <!-- 右侧精简面板 -->
      <aside class="side-col">
        <!-- 状态 A：待机配置态 -->
        <template v-if="viewPhase === 'idle'">
          <div class="side-scroll">
            <div class="section-block">
              <div class="section-title">快捷标定方案</div>
              <div class="preset-grid">
                <button
                  v-for="p in presets"
                  :key="p.id"
                  type="button"
                  class="preset-btn"
                  :class="{ on: presetId === p.id }"
                  :data-testid="`cal-preset-${p.id}`"
                  @click="pickPreset(p.id)"
                >
                  <span class="p-label">{{ p.label }}</span>
                  <span v-if="p.tag" class="p-tag">{{ p.tag }}</span>
                </button>
              </div>
            </div>

            <!-- 当前聚焦步骤详情 + 一键单选此步 / 纳入开关 -->
            <div v-if="focusedStep" class="detail-card" data-testid="cal-focused-card">
              <div class="detail-head">
                <strong>{{ focusedStep.name }}</strong>
                <div v-if="!isStepSkipped(focusedStep)" class="detail-actions">
                  <button
                    type="button"
                    class="solo-btn"
                    :class="{ active: isOnlyFocusedSelected }"
                    data-testid="cal-only-this-step"
                    @click="selectOnlyStep(focusedStep.id)"
                  >
                    {{ isOnlyFocusedSelected ? '✓ 已单选此步' : '仅标此步' }}
                  </button>
                  <label class="check-pill">
                    <input
                      type="checkbox"
                      :checked="selectedIds.includes(focusedStep.id)"
                      :data-testid="`cal-include-${focusedStep.id}`"
                      @change="toggleStep(focusedStep.id)"
                    />
                    <span>纳入</span>
                  </label>
                </div>
              </div>
              <div class="detail-rows">
                <div>
                  <span class="k">当前车端值</span>
                  <span class="v mono">{{ focusedCurrentSummary }}</span>
                </div>
                <div>
                  <span class="k">所需净空</span>
                  <span class="v">{{ focusedStep.space }}</span>
                </div>
                <div>
                  <span class="k">生效方式</span>
                  <span class="v" :class="focusedStep.effect === 'restart_urobot' ? 'warn' : 'ok'">
                    {{ focusedStep.effect === 'restart_urobot' ? '写回后需重启导航服务' : '标完实时生效' }}
                  </span>
                </div>
              </div>
            </div>

            <!-- 单步 / 多步快速选择清单 -->
            <div class="section-block">
              <div class="section-head">
                <span class="section-title">自定义步骤（点选勾选 / 点右侧「仅标」单选）</span>
                <button
                  v-if="execSteps.length > 0"
                  type="button"
                  class="link-btn"
                  data-testid="cal-clear-steps"
                  @click="clearSelectedSteps"
                >
                  清空
                </button>
              </div>
              <div class="step-picker-grid" data-testid="cal-step-picker">
                <div
                  v-for="step in selectableCatalog"
                  :key="step.id"
                  class="picker-chip"
                  :class="{
                    selected: selectedIds.includes(step.id),
                    focused: focusedStepId === step.id
                  }"
                >
                  <button
                    type="button"
                    class="picker-main"
                    :data-testid="`cal-pick-${step.id}`"
                    @click="onPickChipClick(step.id)"
                  >
                    <span class="picker-check">{{ selectedIds.includes(step.id) ? '✓' : '' }}</span>
                    <span>{{ step.short }}</span>
                  </button>
                  <button
                    type="button"
                    class="picker-solo"
                    :title="`仅标定「${step.name}」`"
                    :data-testid="`cal-solo-${step.id}`"
                    @click="selectOnlyStep(step.id)"
                  >
                    仅标
                  </button>
                </div>
              </div>
            </div>

            <!-- 核心开关 -->
            <div class="toggles-box">
              <label class="toggle-row">
                <div>
                  <div class="t-name">动作前车载语音安全提醒</div>
                  <div class="t-sub">每步动车前先播完 TTS 避让提示（断网自动回退 Piper）</div>
                </div>
                <input v-model="voiceAlert" type="checkbox" data-testid="cal-voice-toggle" />
              </label>

              <label v-if="hasLidar3dSelected" class="toggle-row">
                <div>
                  <div class="t-name">3D 激光仅干跑试测（不写入 lidars.json）</div>
                  <div class="t-sub">默认关闭即质检通过后自动写入；开启可先看指标再手动应用</div>
                </div>
                <input v-model="dryRun" type="checkbox" data-testid="cal-dryrun-toggle" />
              </label>

              <label v-if="hasChassisAutoCalSelected" class="toggle-row">
                <div>
                  <div class="t-name">标定值自动下发驱动 (auto_cal_enable)</div>
                  <div class="t-sub">轮径/轴距/极限标定后立即经 WheelCmps 生效</div>
                </div>
                <input v-model="autoCalEnable" type="checkbox" data-testid="cal-autocal-toggle" />
              </label>
            </div>

            <!-- 前置阻断提示 -->
            <div v-if="blocker" class="alert-box danger" data-testid="cal-blocker-banner">
              {{ blocker }}
            </div>
          </div>

          <div class="side-foot">
            <div class="foot-meta">
              <span v-if="execSteps.length === 1">单步：<strong>{{ execSteps[0].name }}</strong></span>
              <span v-else>已选 <strong>{{ execSteps.length }}</strong> 步 · 自动备份快照</span>
              <span class="mono">约 {{ formatDur(totalEstSec) }}</span>
            </div>
            <button
              type="button"
              class="primary-btn"
              :disabled="Boolean(blocker) || starting"
              data-testid="cal-start-btn"
              @click="openConfirm"
            >
              {{
                starting
                  ? '正在启动...'
                  : execSteps.length === 1
                    ? `开始单步标定（${execSteps[0].short}）`
                    : `开始自动标定${execSteps.length ? `（${execSteps.length} 步）` : ''}`
              }}
            </button>
          </div>
        </template>

        <!-- 状态 B：运行监控态 -->
        <template v-else-if="viewPhase === 'running'">
          <div class="side-scroll">
            <div class="run-card" data-testid="cal-running-card">
              <div class="run-top">
                <span class="run-kicker">正在执行 {{ runIndexText }}</span>
                <span class="run-pct mono">{{ Number(vehicleCal?.progress_pct || 0) }}%</span>
              </div>
              <div class="run-title">{{ activeRunStep?.name || sessionState?.currentStep }}</div>
              <div class="run-bar">
                <div class="run-bar-fill" :style="{ width: `${Math.min(100, Number(vehicleCal?.progress_pct || 0))}%` }" />
              </div>

              <!-- 60 秒机械回稳倒计时高亮卡 -->
              <div v-if="Number(vehicleCal?.countdown_sec || 0) > 0" class="countdown-box" data-testid="cal-countdown-box">
                <span class="cd-num mono">{{ vehicleCal?.countdown_sec }}s</span>
                <div>
                  <strong>机械回稳静置等待中（非卡死）</strong>
                  <p>倒计时结束后自动开始下一阶段旋转，请勿靠近</p>
                </div>
              </div>

              <!-- 货叉 10 轮进度 -->
              <div v-else-if="sessionState?.currentStep === 'CalFork'" class="fork-box" data-testid="cal-fork-progress">
                <div class="fork-top">
                  <span>货叉伸缩往复进度（cal_fork）</span>
                  <strong class="mono">第 {{ forkCycleCurrent }} / {{ forkCycleTotal }} 轮</strong>
                </div>
                <div class="fork-bars">
                  <span
                    v-for="n in forkCycleTotal"
                    :key="n"
                    class="fb"
                    :class="{ done: n < forkCycleCurrent, cur: n === forkCycleCurrent }"
                  />
                </div>
              </div>

              <div class="run-sub">{{ liveSubPhaseText }}</div>
            </div>

            <!-- 执行队列清单 -->
            <div class="queue-list">
              <div
                v-for="sid in sessionState?.steps || []"
                :key="sid"
                class="queue-row"
                :class="sessionState?.stepStates?.[sid] || 'pending'"
              >
                <span class="q-name">{{ stepById(sid)?.name || sid }}</span>
                <span class="q-st">{{ stateLabel(sessionState?.stepStates?.[sid]) }}</span>
              </div>
            </div>
          </div>

          <div class="side-foot">
            <button
              type="button"
              class="danger-btn"
              :disabled="stopping"
              data-testid="cal-stop-btn"
              @click="handleStop"
            >
              {{ stopping ? '正在刹停...' : '立即停止标定' }}
            </button>
          </div>
        </template>

        <!-- 状态 C：验收对比态（完成 / 停止 / 失败） -->
        <template v-else>
          <div class="side-scroll">
            <div
              class="verdict-card"
              :class="viewPhase === 'succeeded' ? 'ok' : viewPhase === 'stopped' ? 'warn' : 'danger'"
              data-testid="cal-verdict-card"
            >
              <strong>
                {{
                  viewPhase === 'succeeded'
                    ? '自动标定完成'
                    : viewPhase === 'stopped'
                      ? '标定已安全停止'
                      : '标定异常中断'
                }}{{ sessionState?.rolledBack ? '（已撤销恢复）' : '' }}
              </strong>
              <p>
                {{
                  sessionState?.failReason ||
                  '点击下方任意变化参数，左侧 3D 镜头自动定位到对应真车部件复核。'
                }}
              </p>
            </div>

            <!-- 3D 激光外参质检指标卡 -->
            <div v-if="lidar3dMetrics && lidar3dMetrics.kind" class="l3d-card" data-testid="cal-lidar3d-summary">
              <div class="l3d-head">
                <strong>3D 主激光质检指标（{{ lidar3dMetrics.kind === 'se2' ? 'SE(2) 三参数' : '仅偏航 Yaw' }}）</strong>
                <span class="pill" :class="lidar3dMetrics.ok ? 'ok' : 'danger'">
                  {{ lidar3dMetrics.ok ? (lidar3dMetrics.applied ? '已写入 lidars.json' : '干跑通过待应用') : '质检未通过' }}
                </span>
              </div>
              <div class="l3d-grid mono">
                <div><span>偏航偏差</span><strong>{{ fmtSigned(lidar3dMetrics.measured_bias_deg, 3) }}°</strong></div>
                <div><span>标准差 std</span><strong>{{ fmtNum(lidar3dMetrics.yaw_std_deg, 3) }}°</strong></div>
                <div><span>正反差</span><strong>{{ fmtNum(lidar3dMetrics.dir_diff_deg, 3) }}°</strong></div>
                <template v-if="lidar3dMetrics.kind === 'se2'">
                  <div><span>旋转 RMS</span><strong>{{ fmtNum((lidar3dMetrics.rot_rms_m || 0) * 1000, 1) }} mm</strong></div>
                  <div><span>ΔX / ΔY</span><strong>{{ fmtSigned((lidar3dMetrics.trans_change_x_m || 0) * 1000, 1) }} / {{ fmtSigned((lidar3dMetrics.trans_change_y_m || 0) * 1000, 1) }} mm</strong></div>
                  <div><span>正反圆心差</span><strong>{{ fmtNum((lidar3dMetrics.rot_dir_diff_m || 0) * 1000, 1) }} mm</strong></div>
                </template>
              </div>
              <button
                v-if="vehicleCal?.pending_lidar3d_apply && lidar3dMetrics.ok"
                type="button"
                class="primary-btn sm"
                :disabled="applyingLidar3d || !canWrite"
                data-testid="cal-apply-lidar3d-btn"
                @click="handleApplyLidar3d"
              >
                {{ applyingLidar3d ? '正在写入 lidars.json...' : '确认应用写入 lidars.json' }}
              </button>
            </div>

            <!-- Before -> After 真实参数 Diff -->
            <div v-if="diffItems.length" class="diff-list" data-testid="cal-diff-list">
              <button
                v-for="item in diffItems"
                :key="item.key"
                type="button"
                class="diff-row"
                :class="{ focused: focusedStepId === item.stepId, warn: item.warn }"
                @click="focusedStepId = item.stepId"
              >
                <div class="diff-top">
                  <span class="diff-label">{{ item.label }}</span>
                  <span class="diff-delta mono" :class="{ warn: item.warn }">
                    {{ item.delta >= 0 ? '+' : '' }}{{ item.delta }} {{ item.unit }}{{ item.warn ? ' 偏大' : '' }}
                  </span>
                </div>
                <div class="diff-sub mono">
                  <span>{{ item.before }} → <strong>{{ item.after }}</strong> {{ item.unit }}</span>
                  <span :class="item.effect === 'restart_urobot' ? 'warn' : 'ok'">{{ item.effectLabel }}</span>
                </div>
              </button>
            </div>
            <div v-else class="empty-diff">本次未改写车端参数（干跑或未完成任何步骤）。</div>
          </div>

          <div class="side-foot">
            <div class="foot-actions">
              <button
                type="button"
                class="ghost-btn"
                :disabled="!sessionState?.canRollback || rollingBack || !canWrite"
                data-testid="cal-rollback-btn"
                @click="handleRollback"
              >
                {{ rollingBack ? '恢复中...' : '撤销恢复快照' }}
              </button>
              <button
                v-if="restartRequired"
                type="button"
                class="warn-btn"
                :disabled="restarting || !canWrite"
                @click="confirmRestart"
              >
                重启导航服务
              </button>
            </div>
            <button
              type="button"
              class="primary-btn"
              data-testid="cal-done-btn"
              @click="handleResetToIdle"
            >
              完成并返回
            </button>
          </div>
        </template>
      </aside>
    </div>

    <!-- 发车前安全空间确认弹窗 -->
    <div v-if="confirmOpen" class="modal-mask" @click.self="confirmOpen = false">
      <div class="modal-card" data-testid="cal-confirm-modal">
        <h3>发车前安全与净空确认</h3>
        <p class="modal-sub">
          即将按顺序执行 <strong>{{ execSteps.length }}</strong> 步（预计 {{ formatDur(totalEstSec) }}），系统将自动创建参数快照。
        </p>
        <ul class="confirm-list">
          <li v-for="sp in requiredSpaces" :key="sp">确认场地满足：<strong>{{ sp }}</strong></li>
          <li v-if="voiceAlert">每步动作切换前，车载喇叭将自动播报安全避让提醒</li>
          <li v-if="hasLidar3dSelected">
            3D 主激光模式：<strong>{{ dryRun ? '干跑试测（不修改 lidars.json）' : '质检通过后自动写入 lidars.json 并留备份' }}</strong>
          </li>
        </ul>
        <label class="confirm-check">
          <input v-model="spaceConfirmed" type="checkbox" data-testid="cal-confirm-checkbox" />
          <span>我已确认叉车空载、周边无人且满足上述净空要求</span>
        </label>
        <div class="modal-foot">
          <button type="button" class="ghost-btn" @click="confirmOpen = false">取消</button>
          <button
            type="button"
            class="primary-btn"
            :disabled="!spaceConfirmed || starting"
            data-testid="cal-confirm-go"
            @click="handleStartConfirmed"
          >
            {{ starting ? '启动中...' : '确认并开始标定' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 标定历史抽屉（后台屏） -->
    <el-drawer v-model="historyOpen" title="标定历史记录" size="min(460px, 92vw)">
      <div v-if="!historyItems.length" class="empty-diff">暂无标定记录</div>
      <div v-for="item in historyItems" :key="item.id" class="hist-card">
        <div class="hist-head">
          <strong>{{ item.steps.length }} 步 · {{ item.robotSubType }}</strong>
          <span class="pill" :class="item.phase === 'succeeded' ? 'ok' : 'warn'">
            {{ item.phase === 'succeeded' ? '通过' : item.phase === 'stopped' ? '已停止' : '失败' }}
          </span>
        </div>
        <div class="hist-meta mono">
          {{ new Date(item.ts).toLocaleString() }} · 耗时 {{ item.durationSec }}s{{ item.dryRun ? ' · 干跑' : '' }}
        </div>
        <div v-if="item.phase !== 'succeeded' && (item.failReason || item.failCode)" class="hist-reason">
          原因：{{ item.failReason || item.failCode }}
        </div>
        <div v-if="item.diff?.length" class="hist-diff mono">
          <div v-for="d in item.diff" :key="d.key">
            {{ d.label }}: {{ d.before }} → {{ d.after }} {{ d.unit }}
          </div>
        </div>
      </div>
    </el-drawer>

    <!-- 重启导航服务进度弹窗 -->
    <el-dialog
      v-model="restartModalOpen"
      title="正在重启车端导航服务 (urobot.service)"
      width="min(460px, 92vw)"
      :close-on-click-modal="false"
      :show-close="!restartPolling"
    >
      <div class="restart-modal-body">
        <p>{{ restartStatusText }}</p>
        <el-progress :percentage="restartProgress" :status="restartDone ? 'success' : undefined" />
        <p class="modal-sub">已等待 {{ restartElapsed }} 秒（含约 35 秒保护延时，恢复后自动刷新状态）</p>
      </div>
      <template #footer>
        <el-button v-if="!restartPolling" type="primary" @click="restartModalOpen = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import CalibrationVehicle2D from './CalibrationVehicle2D.vue'
import type { CalibrationStageTheme } from './CalibrationVehicle3D.vue'
const CalibrationVehicle3D = defineAsyncComponent(() => import('./CalibrationVehicle3D.vue'))
import {
  applyLidar3dCalibration,
  getCalibrationHistory,
  getCalibrationStatus,
  resetCalibration,
  rollbackCalibration,
  startCalibration,
  stopCalibration,
  type CalibrationHistoryItem,
  type CalibrationStatusResponse,
  type CalibrationStepSpec
} from '@/api/calibration'
import { consoleErrorMessage, getSelfCheck, restartUrobotService } from '@/api/console'
import { useConsoleStore } from '@/stores/console'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'

const props = withDefaults(
  defineProps<{
    mode: 'web' | 'hmi'
  }>(),
  { mode: 'web' }
)

const router = useRouter()
const robot = useRobotStore()
const session = useSessionStore()
const consoleStore = useConsoleStore()
const hmi = useHmiStore()

const loading = ref(false)
const statusResp = ref<CalibrationStatusResponse | null>(null)
const presetId = ref('chassis')
const selectedIds = ref<string[]>(['CalWheelZero', 'CalWheelRadius', 'CalWheelBase', 'CalWheelBaseHigh', 'CalWheelLimit'])
const focusedStepId = ref('CalWheelZero')
const voiceAlert = ref(true)
// 用户决策：3D 激光外参默认直接自动写入（dryRun 默认 false）
const dryRun = ref(false)
const autoCalEnable = ref(true)

const confirmOpen = ref(false)
const spaceConfirmed = ref(false)
const starting = ref(false)
const stopping = ref(false)
const applyingLidar3d = ref(false)
const rollingBack = ref(false)
const historyOpen = ref(false)
const historyItems = ref<CalibrationHistoryItem[]>([])

const restarting = ref(false)
const restartModalOpen = ref(false)
const restartPolling = ref(false)
const restartDone = ref(false)
const restartElapsed = ref(0)
const restartStatusText = ref('')
let restartTimer: ReturnType<typeof setInterval> | null = null
let pollTimer: ReturnType<typeof setInterval> | null = null
let pollInFlight = false

const isLocal = computed(() => consoleStore.isKiosk)
const canWrite = computed(() => isLocal.value || session.iAmHolder)
const stageTheme = computed<CalibrationStageTheme>(() => {
  if (props.mode === 'web') return 'web'
  return hmi.settings.theme === 'dark' ? 'hmi-dark' : 'hmi-light'
})

const catalog = computed<CalibrationStepSpec[]>(() => statusResp.value?.catalog || [])
const robotSubType = computed(() => statusResp.value?.robotSubType || 'R1500')
const locMode = computed<'2d' | '3d'>(() => {
  if (robot.localizationMode === '3d') return '3d'
  if (robot.localizationMode === '2d') return '2d'
  return statusResp.value?.localizationMode === '3d' ? '3d' : '2d'
})
const currentValues = computed(() => statusResp.value?.currentValues || {})
const sessionState = computed(() => statusResp.value?.session || null)
const vehicleCal = computed(() => {
  const fromResp = statusResp.value?.vehicle
  const fromWs = robot.calibration
  if (fromWs && fromWs.running) return fromWs
  return fromResp || fromWs || null
})
const isRunning = computed(() => Boolean(sessionState.value?.running || vehicleCal.value?.running))
const viewPhase = computed<'idle' | 'running' | 'succeeded' | 'stopped' | 'failed'>(() => {
  if (isRunning.value) return 'running'
  const p = sessionState.value?.phase || 'idle'
  if (p === 'succeeded' || p === 'stopped' || p === 'failed') return p
  return 'idle'
})
const restartRequired = computed(() => Boolean(sessionState.value?.restartRequired))
const diffItems = computed(() => sessionState.value?.diff || [])
const lidar3dMetrics = computed(() => vehicleCal.value?.metrics?.lidar3d || null)

function isStepSkipped(step: CalibrationStepSpec): boolean {
  return Boolean(step.onlyModel && step.onlyModel !== robotSubType.value)
}

function stepById(id: string): CalibrationStepSpec | undefined {
  return catalog.value.find((s) => s.id === id)
}

const presets = computed(() => {
  const is3d = locMode.value === '3d'
  return [
    {
      id: 'full',
      label: is3d ? '整车全套 (3D)' : '整车全套 (2D)',
      tag: '推荐',
      steps: is3d
        ? ['CalWheelZero', 'CalWheelRadius', 'CalWheelBase', 'CalWheelBaseHigh', 'CalWheelLimit', 'CalLidar3dSe2', 'CalFork']
        : ['CalWheelZero', 'CalWheelRadius', 'CalWheelBase', 'CalWheelBaseHigh', 'CalWheelLimit', 'CalResetLocation', 'CalLaserYaw', 'CalLaserX', 'CalFork']
    },
    {
      id: 'chassis',
      label: '仅底盘运动',
      tag: '舵轮/轴距',
      steps: ['CalWheelZero', 'CalWheelRadius', 'CalWheelBase', 'CalWheelBaseHigh', 'CalWheelLimit']
    },
    {
      id: 'lidar3d_se2',
      label: '3D 激光 SE(2)',
      tag: 'X/Y/Yaw',
      steps: ['CalLidar3dSe2']
    },
    {
      id: 'lidar3d_yaw',
      label: '3D 激光 Yaw',
      tag: '仅偏航',
      steps: ['CalLidar3dYaw']
    },
    {
      id: 'laser2d',
      label: '2D 激光外参',
      tag: '三面墙',
      steps: ['CalResetLocation', 'CalLaserYaw', 'CalLaserX']
    },
    {
      id: 'fork',
      label: '货叉伸缩标定',
      tag: 'cal_fork',
      steps: ['CalFork']
    }
  ]
})

const execSteps = computed(() => catalog.value.filter((s) => selectedIds.value.includes(s.id) && !isStepSkipped(s)))
const selectableCatalog = computed(() => catalog.value.filter((s) => !isStepSkipped(s)))
const isOnlyFocusedSelected = computed(
  () => Boolean(focusedStep.value) && execSteps.value.length === 1 && execSteps.value[0].id === focusedStep.value!.id
)
const totalEstSec = computed(() => execSteps.value.reduce((acc, s) => acc + (s.estSec || 0), 0))
const requiredSpaces = computed(() => Array.from(new Set(execSteps.value.map((s) => s.space))))
const hasLidar3dSelected = computed(() => execSteps.value.some((s) => s.group === 'lidar3d'))
const hasChassisAutoCalSelected = computed(() => execSteps.value.some((s) => s.effect === 'auto_cal_enable'))

const focusedStep = computed(() => stepById(focusedStepId.value) || catalog.value[0] || null)
const activeRunStep = computed(() => stepById(sessionState.value?.currentStep || '') || focusedStep.value)

const runIndexText = computed(() => {
  const total = sessionState.value?.steps?.length || 1
  const idx = Math.max(0, Number(sessionState.value?.currentIndex || 0))
  return `${Math.min(idx + 1, total)} / ${total}`
})

const forkCycleTotal = computed(() => Number(vehicleCal.value?.metrics?.fork_total || 10))
const forkCycleCurrent = computed(() => {
  const m = vehicleCal.value?.metrics
  if (!m) return 0
  return Math.max(Number(m.fork_extend_times || 0), Number(m.fork_retract_times || 0))
})

const liveVoiceText = computed(() => {
  const txt = sessionState.value?.lastVoiceText || ''
  const at = Number(sessionState.value?.lastVoiceAtMs || 0)
  if (!txt) return ''
  if (isRunning.value) return txt
  return Date.now() - at < 8000 ? txt : ''
})

const blocker = computed(() => {
  if (statusResp.value && !statusResp.value.vehicleOnline) return '车端离线，无法执行自动标定'
  if (!canWrite.value) return '远程端请先点击右上角「现场解锁」后再启动标定'
  if (robot.alarm === 'estop' || statusResp.value?.motor === false) return '急停已触发或电机失能，禁止启动标定'
  if (robot.charging || statusResp.value?.charing) return '车辆正在充电中，请先退出充电状态'
  if (robot.isManualMode || statusResp.value?.autoMode === false) return '当前处于手动模式，请先将车身开关切回自动模式'
  if (robot.alarm === 'lost' || statusResp.value?.alarm === 'lost') return '当前定位丢失，请先完成重定位后再启动标定'
  if (robot.forkInfo?.loaded || statusResp.value?.loaded) return '检测到货叉载货，自动标定前请先卸空货叉'
  if (session.flowStatus === 'running' || session.flowStatus === 'paused') return '任务流执行或暂停中，禁止启动标定'
  if (!execSteps.value.length) return '请至少选择一个标定步骤'
  const rd = vehicleCal.value?.readiness
  if (rd) {
    if (execSteps.value.some((s) => s.needsLaser2dNode) && rd.laser2d_node_ready === false) {
      return '未检测到 2D 激光外参标定 ROS 节点'
    }
    if (execSteps.value.some((s) => s.needsLidar3dPose) && rd.lidar3d_pose_ready === false) {
      return '未收到 3D 定位位姿话题 /traverse/localization_pose'
    }
  }
  return ''
})

function fmtNum(v: unknown, digits = 2): string {
  const n = Number(v)
  return Number.isFinite(n) ? n.toFixed(digits) : '--'
}

function fmtSigned(v: unknown, digits = 2): string {
  const n = Number(v)
  if (!Number.isFinite(n)) return '--'
  return `${n >= 0 ? '+' : ''}${n.toFixed(digits)}`
}

function formatDur(sec: number): string {
  const m = Math.floor(sec / 60)
  const s = Math.round(sec % 60)
  if (m <= 0) return `${s} 秒`
  return s > 0 ? `${m} 分 ${s} 秒` : `${m} 分钟`
}

const activeCalloutLines = computed<string[]>(() => {
  const vals = currentValues.value
  const step = focusedStepId.value
  if (step === 'CalWheelZero') {
    return [`0_Front: ${fmtNum(vals['calibration.0_Front'], 2)}°`, `0_Back: ${fmtNum(vals['calibration.0_Back'], 2)}°`]
  }
  if (step === 'CalWheelRadius') {
    return [`wheel_radius: ${vals['calibration.wheel_radius'] ?? '--'} (0.1mm)`]
  }
  if (step === 'CalWheelBase') {
    return [`wheel_base_K: ${vals['calibration.wheel_base_K'] ?? '--'} mm`]
  }
  if (step === 'CalWheelBaseHigh') {
    return [`wheel_base_M: ${vals['calibration.wheel_base_M'] ?? '--'} mm`]
  }
  if (step === 'CalWheelLimit') {
    const cd = Number(vehicleCal.value?.countdown_sec || 0)
    const base = [
      `左+90°: ${fmtNum(vals['calibration.AntiClockwise_limit90_left'], 2)}°`,
      `右-90°: ${fmtNum(vals['calibration.Clockwise_limit90_right'], 2)}°`
    ]
    return cd > 0 ? [`静置倒计时: ${cd}s`, ...base] : base
  }
  if (step === 'CalResetLocation') return ['目标航向: 180.0° (三面墙)']
  if (step === 'CalLaserYaw') return [`laser.pos_th: ${fmtNum(vals['laser.pos_th'], 2)}°`]
  if (step === 'CalLaserX') return [`laser.pos_x: ${vals['laser.pos_x'] ?? '--'} mm`]
  if (step === 'CalLidar3dYaw') {
    return [`delta_yaw_deg: ${fmtSigned(vals['lidars.front.delta_yaw_deg'], 3)}°`]
  }
  if (step === 'CalLidar3dSe2') {
    return [
      `delta_x/y: ${fmtSigned(vals['lidars.front.delta_x_m'], 4)} / ${fmtSigned(vals['lidars.front.delta_y_m'], 4)} m`,
      `delta_yaw: ${fmtSigned(vals['lidars.front.delta_yaw_deg'], 3)}°`
    ]
  }
  if (step === 'CalFork') {
    const lines = [
      `Max_ForkDis: ${vals['robot.Max_ForkDis'] ?? '--'} mm`,
      `Zero_encoder: ${vals['robot.Zero_encoder'] ?? '--'}`
    ]
    if (isRunning.value && sessionState.value?.currentStep === 'CalFork') {
      return [`第 ${forkCycleCurrent.value}/${forkCycleTotal.value} 轮`, ...lines]
    }
    return lines
  }
  return []
})

const focusedCurrentSummary = computed(() => activeCalloutLines.value.join(' · ') || '—')

const stageBottomLeft = computed(() => {
  if (isRunning.value) {
    const v = Math.round(robot.vel[0] || 0)
    const st = robot.steerAngle != null ? `${robot.steerAngle.toFixed(1)}°` : '--'
    const fh = robot.forkInfo?.fork_height ?? '--'
    return `实时遥测 · 车速 ${v} mm/s · 舵角 ${st} · 叉高 ${fh} mm`
  }
  const hint = props.mode === 'hmi' ? '点击底部步骤预览或单选执行' : '拖拽旋转 3D 视角'
  return `所需净空：${focusedStep.value?.space || '—'} · ${hint}`
})

const stageBottomRight = computed(() => {
  if (isRunning.value) return `${Number(vehicleCal.value?.progress_pct || 0)}%`
  return focusedStep.value ? `预计 ${formatDur(focusedStep.value.estSec)}` : ''
})

const liveSubPhaseText = computed(() => {
  const sp = vehicleCal.value?.sub_phase || ''
  const m = vehicleCal.value?.metrics
  if (sp === 'wait_60s') return `机械回稳静置中，剩余 ${vehicleCal.value?.countdown_sec || 0} 秒`
  if (sp === 'rotate_left') return '正在逆时针旋转 +180° 采集左极限漂移'
  if (sp === 'rotate_right') return '正在顺时针旋转 -180° 采集右极限漂移'
  if (sp === 'static_start_settle' || sp === 'se2_straight_settle') {
    return `Stage 1 往返直行采集（第 ${m?.run_index || 1}/${m?.run_total || 4} 趟 · ${m?.direction || 'FWD'}）`
  }
  if (sp === 'se2_rotation') {
    return `Stage 2 原地正反转采集（第 ${m?.run_index || 1}/${m?.run_total || 2} 趟 · ${m?.direction || 'CCW'}）`
  }
  if (sp === 'fork_extending') return `货叉伸出至前限位（第 ${forkCycleCurrent.value}/${forkCycleTotal.value} 轮）`
  if (sp === 'fork_retracting') return `货叉收回至零点限位（第 ${forkCycleCurrent.value}/${forkCycleTotal.value} 轮）`
  return activeRunStep.value?.summary || '正在采集标定数据…'
})

const restartProgress = computed(() => {
  if (restartDone.value) return 100
  return Math.min(95, Math.round((restartElapsed.value / 42) * 100))
})

function stepBadge(step: CalibrationStepSpec, idx: number): string {
  const st = sessionState.value?.stepStates?.[step.id]
  if (st === 'done') return '✓'
  if (st === 'running') return '●'
  if (st === 'failed') return '!'
  if (isStepSkipped(step)) return '—'
  return String(idx + 1)
}

function stateLabel(st?: string): string {
  if (st === 'done') return '已完成'
  if (st === 'running') return '进行中'
  if (st === 'failed') return '失败'
  if (st === 'stopped') return '已停止'
  return '等待中'
}

function pickPreset(id: string) {
  const hit = presets.value.find((p) => p.id === id)
  if (!hit) return
  presetId.value = id
  selectedIds.value = [...hit.steps]
  const first = catalog.value.find((s) => selectedIds.value.includes(s.id) && !isStepSkipped(s))
  if (first) focusedStepId.value = first.id
}

function toggleStep(id: string) {
  presetId.value = 'custom'
  if (selectedIds.value.includes(id)) {
    selectedIds.value = selectedIds.value.filter((x) => x !== id)
  } else {
    selectedIds.value = [...selectedIds.value, id]
  }
}

function selectOnlyStep(id: string) {
  presetId.value = 'single'
  selectedIds.value = [id]
  focusedStepId.value = id
}

function clearSelectedSteps() {
  presetId.value = 'custom'
  selectedIds.value = []
}

function onPickChipClick(id: string) {
  focusedStepId.value = id
  toggleStep(id)
}

function onRibbonClick(step: CalibrationStepSpec) {
  if (isStepSkipped(step)) return
  focusedStepId.value = step.id
}

function openConfirm() {
  if (blocker.value) return
  spaceConfirmed.value = false
  confirmOpen.value = true
}

async function refreshStatus() {
  loading.value = true
  try {
    const res = await getCalibrationStatus()
    statusResp.value = res
    if (res.vehicle?.readiness && typeof res.vehicle.readiness.auto_cal_enable === 'boolean') {
      autoCalEnable.value = res.vehicle.readiness.auto_cal_enable
    }
    if (res.session?.running && res.session.currentStep) {
      focusedStepId.value = res.session.currentStep
    } else if (res.catalog?.length && !res.catalog.some((s) => s.id === focusedStepId.value)) {
      focusedStepId.value = res.catalog[0].id
    }
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  } finally {
    loading.value = false
  }
}

async function handleStartConfirmed() {
  if (!spaceConfirmed.value || starting.value) return
  starting.value = true
  try {
    const res = await startCalibration({
      steps: execSteps.value.map((s) => s.id),
      voiceAlert: voiceAlert.value,
      dryRun: dryRun.value,
      options: {
        auto_cal_enable: autoCalEnable.value
      }
    })
    if (!res.succeed) {
      ElMessage.error(res.message || res.error || '启动标定失败')
      return
    }
    confirmOpen.value = false
    await refreshStatus()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || consoleErrorMessage(e))
  } finally {
    starting.value = false
  }
}

async function handleStop() {
  stopping.value = true
  try {
    await stopCalibration('stopped_by_user')
    await refreshStatus()
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  } finally {
    stopping.value = false
  }
}

async function handleApplyLidar3d() {
  applyingLidar3d.value = true
  try {
    const res = await applyLidar3dCalibration()
    if (res.succeed) {
      ElMessage.success('已写入 lidars.json，重启导航服务后生效')
      await refreshStatus()
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || consoleErrorMessage(e))
  } finally {
    applyingLidar3d.value = false
  }
}

async function handleRollback() {
  try {
    await ElMessageBox.confirm('确认撤销本次标定并恢复至标定前自动备份的参数快照？', '撤销恢复快照', {
      confirmButtonText: '确认恢复',
      cancelButtonText: '取消'
    })
  } catch {
    return
  }
  rollingBack.value = true
  try {
    await rollbackCalibration()
    ElMessage.success('已恢复标定前参数快照')
    await refreshStatus()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || consoleErrorMessage(e))
  } finally {
    rollingBack.value = false
  }
}

async function handleResetToIdle() {
  try {
    await resetCalibration()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || consoleErrorMessage(e))
  }
  await refreshStatus()
}

async function openHistory() {
  historyOpen.value = true
  try {
    const res = await getCalibrationHistory(30)
    historyItems.value = res.items || []
  } catch {
    historyItems.value = []
  }
}

async function confirmRestart() {
  try {
    await ElMessageBox.confirm('重启 urobot.service 期间导航与定位将短暂离线约 35–45 秒，确认现在重启？', '重启导航服务', {
      confirmButtonText: '立即重启',
      cancelButtonText: '取消'
    })
  } catch {
    return
  }
  restarting.value = true
  restartDone.value = false
  restartElapsed.value = 0
  restartStatusText.value = '正在下发重启命令…'
  restartModalOpen.value = true
  restartPolling.value = true
  try {
    await restartUrobotService(true)
    restartStatusText.value = '已触发重启，等待 jarvis-g 恢复在线…'
    if (restartTimer) clearInterval(restartTimer)
    restartTimer = setInterval(async () => {
      restartElapsed.value += 2
      if (restartElapsed.value >= 12) {
        try {
          const chk = await getSelfCheck()
          if (chk.jarvis?.ok) {
            if (restartTimer) clearInterval(restartTimer)
            restartTimer = null
            restartPolling.value = false
            restartDone.value = true
            restartStatusText.value = '车端导航服务已恢复在线，新外参已生效。'
            await refreshStatus()
          }
        } catch {
          /* waiting */
        }
      }
      if (restartElapsed.value >= 90 && restartPolling.value) {
        if (restartTimer) clearInterval(restartTimer)
        restartTimer = null
        restartPolling.value = false
        restartStatusText.value = '等待恢复超时，请稍后手动刷新状态。'
      }
    }, 2000)
  } catch (e: any) {
    restartPolling.value = false
    restartStatusText.value = e?.response?.data?.message || consoleErrorMessage(e)
  } finally {
    restarting.value = false
  }
}

watch(
  () => sessionState.value?.currentStep,
  (step) => {
    if (isRunning.value && step) {
      focusedStepId.value = step
    }
  }
)

watch(
  () => isRunning.value,
  (run) => {
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
    if (run) {
      pollTimer = setInterval(async () => {
        if (pollInFlight) return
        pollInFlight = true
        try {
          await refreshStatus()
        } finally {
          pollInFlight = false
        }
      }, 600)
    }
  }
)

onMounted(() => {
  void refreshStatus()
})

onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer)
  if (restartTimer) clearInterval(restartTimer)
})
</script>

<style scoped>
.cal-workbench {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  --cw-bg: var(--hud-bg, #0b101b);
  --cw-panel: var(--hud-panel, #111827);
  --cw-panel-2: var(--hud-surface-2, #151f32);
  --cw-line: var(--hud-line, rgba(148, 163, 184, 0.16));
  --cw-line-strong: var(--hud-line-strong, rgba(56, 189, 248, 0.42));
  --cw-accent: var(--hud-accent, #38bdf8);
  --cw-accent-fg: var(--hud-accent-contrast, #ffffff);
  --cw-accent-soft: var(--hud-accent-soft, rgba(59, 130, 246, 0.16));
  --cw-text: var(--hud-text, #f1f5f9);
  --cw-muted: var(--hud-muted, #8b9bb4);
  --cw-ok: var(--hud-done, #34d399);
  --cw-ok-soft: rgba(16, 185, 129, 0.14);
  --cw-warn: var(--hud-warn, #f59e0b);
  --cw-warn-soft: rgba(245, 158, 11, 0.15);
  --cw-danger: var(--hud-danger, #f87171);
  --cw-danger-soft: rgba(239, 68, 68, 0.14);
  background: var(--cw-bg);
  color: var(--cw-text);
}

.cal-workbench.theme-hmi-light {
  --cw-bg: var(--hmi-canvas, #e9eff6);
  --cw-panel: var(--hmi-surface-2, #ffffff);
  --cw-panel-2: var(--hmi-surface-1, #f4f7fb);
  --cw-line: var(--hmi-line, rgba(15, 29, 54, 0.12));
  --cw-line-strong: var(--hmi-accent-border, rgba(29, 78, 216, 0.35));
  --cw-accent: var(--hmi-accent, #1d4ed8);
  --cw-accent-fg: #ffffff;
  --cw-accent-soft: var(--hmi-accent-soft, rgba(29, 78, 216, 0.1));
  --cw-text: var(--hmi-text, #0f172a);
  --cw-muted: var(--hmi-muted, #5b6b82);
  --cw-ok: var(--hmi-ok, #059669);
  --cw-ok-soft: var(--hmi-ok-soft, rgba(5, 150, 105, 0.12));
  --cw-warn: var(--hmi-warn, #d97706);
  --cw-warn-soft: var(--hmi-warn-soft, rgba(217, 119, 6, 0.13));
  --cw-danger: var(--hmi-danger, #dc2626);
  --cw-danger-soft: var(--hmi-danger-soft, rgba(220, 38, 38, 0.12));
}

.cal-workbench.theme-hmi-dark {
  --cw-bg: var(--hmi-canvas, #090e18);
  --cw-panel: var(--hmi-surface-1, #111927);
  --cw-panel-2: var(--hmi-surface-2, #172235);
  --cw-line: var(--hmi-line, rgba(148, 163, 184, 0.16));
  --cw-line-strong: var(--hmi-accent-border, rgba(56, 189, 248, 0.42));
  --cw-accent: var(--hmi-accent, #3b82f6);
  --cw-accent-fg: #ffffff;
  --cw-accent-soft: var(--hmi-accent-soft, rgba(56, 189, 248, 0.16));
  --cw-text: var(--hmi-text, #f1f5f9);
  --cw-muted: var(--hmi-muted, #8496ae);
  --cw-ok: var(--hmi-ok, #34d399);
  --cw-ok-soft: var(--hmi-ok-soft, rgba(52, 211, 153, 0.14));
  --cw-warn: var(--hmi-warn, #fbbf24);
  --cw-warn-soft: var(--hmi-warn-soft, rgba(251, 191, 36, 0.16));
  --cw-danger: var(--hmi-danger, #f87171);
  --cw-danger-soft: var(--hmi-danger-soft, rgba(248, 113, 113, 0.16));
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-variant-numeric: tabular-nums;
}

.cal-header {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 16px;
  background: var(--cw-panel);
  border-bottom: 1px solid var(--cw-line);
  flex-wrap: wrap;
}

.head-left,
.head-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.cal-header h1 {
  margin: 0;
  font-size: 18px;
  font-weight: 800;
}

.hmi-back-btn {
  min-height: 40px;
  padding: 0 14px;
  border-radius: 12px;
  border: 1px solid var(--cw-line);
  background: var(--cw-panel-2);
  color: var(--cw-text);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}

.pill {
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  background: var(--cw-panel-2);
  color: var(--cw-muted);
}

.pill.ok {
  background: var(--cw-ok-soft);
  color: var(--cw-ok);
}

.pill.warn {
  background: var(--cw-warn-soft);
  color: var(--cw-warn);
}

.pill.danger {
  background: var(--cw-danger-soft);
  color: var(--cw-danger);
}

.restart-bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 16px;
  background: var(--cw-warn-soft);
  border-bottom: 1px solid var(--cw-warn);
  font-size: 13px;
  flex-wrap: wrap;
}

.cal-main {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 370px;
}

@media (max-width: 980px) {
  .cal-main {
    grid-template-columns: 1fr;
    overflow-y: auto;
  }
  .stage-col {
    border-right: 0;
    border-bottom: 1px solid var(--cw-line);
  }
  .stage-wrap {
    min-height: 260px;
  }
}

.stage-col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  border-right: 1px solid var(--cw-line);
}

.stage-wrap {
  flex: 1;
  min-height: 360px;
  position: relative;
}

.step-ribbon {
  flex: none;
  display: flex;
  gap: 6px;
  padding: 10px 14px;
  background: var(--cw-panel);
  border-top: 1px solid var(--cw-line);
  overflow-x: auto;
}

.ribbon-item {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 11px;
  border-radius: 9px;
  border: 1px solid var(--cw-line);
  background: transparent;
  color: var(--cw-muted);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}

.mode-hmi .ribbon-item {
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 14px;
}

.ribbon-item.planned {
  background: var(--cw-panel-2);
  color: var(--cw-text);
  border-color: var(--cw-line-strong);
}

.ribbon-item.done {
  background: var(--cw-ok-soft);
  color: var(--cw-ok);
  border-color: transparent;
}

.ribbon-item.failed {
  background: var(--cw-danger-soft);
  color: var(--cw-danger);
  border-color: var(--cw-danger);
}

.ribbon-item.focused {
  background: var(--cw-accent);
  color: var(--cw-accent-fg);
  border-color: transparent;
}

.ribbon-item.skipped {
  opacity: 0.35;
  cursor: not-allowed;
}

.r-idx {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.side-col {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--cw-panel);
  padding: 14px 16px;
  gap: 12px;
}

.side-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.section-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--cw-muted);
  margin-bottom: 8px;
}

.preset-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.preset-btn {
  padding: 9px 10px;
  border-radius: 10px;
  border: 1px solid var(--cw-line);
  background: var(--cw-panel-2);
  color: var(--cw-text);
  text-align: left;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.mode-hmi .preset-btn {
  padding: 12px 12px;
  border-radius: 14px;
}

.preset-btn.on {
  background: var(--cw-accent-soft);
  border-color: var(--cw-accent);
  color: var(--cw-accent);
}

.p-label {
  font-size: 13px;
  font-weight: 800;
}

.p-tag {
  font-size: 11px;
  color: var(--cw-muted);
}

.detail-card,
.run-card,
.l3d-card {
  padding: 12px;
  border-radius: 12px;
  border: 1px solid var(--cw-line);
  background: var(--cw-panel-2);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.detail-head,
.l3d-head,
.run-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.check-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  font-weight: 700;
  color: var(--cw-accent);
  cursor: pointer;
}

.detail-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.solo-btn {
  padding: 4px 9px;
  border-radius: 7px;
  border: 1px solid var(--cw-line-strong);
  background: var(--cw-accent-soft);
  color: var(--cw-accent);
  font-size: 12px;
  font-weight: 800;
  cursor: pointer;
  white-space: nowrap;
}

.solo-btn.active {
  background: var(--cw-accent);
  color: var(--cw-accent-fg);
  border-color: transparent;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}

.section-head .section-title {
  margin-bottom: 0;
}

.link-btn {
  padding: 2px 6px;
  border: none;
  background: transparent;
  color: var(--cw-muted);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.link-btn:hover {
  color: var(--cw-accent);
}

.step-picker-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}

.picker-chip {
  display: flex;
  align-items: stretch;
  border-radius: 8px;
  border: 1px solid var(--cw-line);
  background: var(--cw-panel-2);
  overflow: hidden;
}

.picker-chip.selected {
  border-color: var(--cw-line-strong);
  background: var(--cw-accent-soft);
}

.picker-chip.focused {
  border-color: var(--cw-accent);
}

.picker-main {
  flex: 1;
  min-width: 0;
  padding: 6px 8px;
  border: none;
  background: transparent;
  color: var(--cw-text);
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  text-align: left;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.mode-hmi .picker-main {
  padding: 9px 10px;
  font-size: 13px;
}

.picker-check {
  width: 15px;
  height: 15px;
  border-radius: 4px;
  border: 1px solid var(--cw-line-strong);
  display: inline-grid;
  place-items: center;
  font-size: 11px;
  font-weight: 900;
  flex-shrink: 0;
}

.picker-chip.selected .picker-check {
  background: var(--cw-accent);
  color: var(--cw-accent-fg);
  border-color: transparent;
}

.picker-solo {
  flex: none;
  padding: 0 7px;
  border: none;
  border-left: 1px solid var(--cw-line);
  background: transparent;
  color: var(--cw-muted);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

.picker-solo:hover {
  background: var(--cw-accent);
  color: var(--cw-accent-fg);
}

.hist-reason {
  font-size: 12px;
  color: var(--cw-warn);
  line-height: 1.4;
}

.detail-rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
}

.detail-rows > div {
  display: flex;
  justify-content: space-between;
  gap: 8px;
}

.detail-rows .k {
  color: var(--cw-muted);
  flex-shrink: 0;
}

.detail-rows .v {
  text-align: right;
  font-weight: 600;
}

.detail-rows .v.ok,
.diff-sub .ok {
  color: var(--cw-ok);
}

.detail-rows .v.warn,
.diff-sub .warn {
  color: var(--cw-warn);
}

.toggles-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.toggle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--cw-line);
  background: var(--cw-panel-2);
  cursor: pointer;
}

.t-name {
  font-size: 13px;
  font-weight: 700;
}

.t-sub {
  font-size: 11px;
  color: var(--cw-muted);
  margin-top: 2px;
}

.alert-box {
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 700;
}

.alert-box.danger {
  background: var(--cw-danger-soft);
  border: 1px solid var(--cw-danger);
  color: var(--cw-danger);
}

.side-foot {
  flex: none;
  padding-top: 10px;
  border-top: 1px solid var(--cw-line);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.foot-meta {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: var(--cw-muted);
}

.foot-actions {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 8px;
}

.primary-btn,
.danger-btn,
.ghost-btn,
.warn-btn {
  min-height: 42px;
  padding: 0 16px;
  border-radius: 10px;
  border: 1px solid transparent;
  font-size: 14px;
  font-weight: 800;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.mode-hmi .primary-btn,
.mode-hmi .danger-btn {
  min-height: 56px;
  border-radius: 14px;
  font-size: 16px;
}

.primary-btn {
  background: var(--cw-accent);
  color: var(--cw-accent-fg);
}

.primary-btn.sm {
  min-height: 36px;
  font-size: 13px;
}

.danger-btn {
  background: #dc2626;
  color: #ffffff;
}

.warn-btn {
  background: var(--cw-warn);
  color: #111827;
}

.ghost-btn {
  background: var(--cw-panel-2);
  border-color: var(--cw-line);
  color: var(--cw-text);
  font-weight: 700;
}

button:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}

.run-kicker {
  font-size: 12px;
  font-weight: 700;
  color: var(--cw-accent);
}

.run-pct {
  font-size: 15px;
  font-weight: 800;
  color: var(--cw-accent);
}

.run-title {
  font-size: 17px;
  font-weight: 800;
}

.run-bar {
  width: 100%;
  height: 8px;
  border-radius: 999px;
  background: var(--cw-bg);
  overflow: hidden;
}

.run-bar-fill {
  height: 100%;
  background: var(--cw-accent);
  transition: width 0.2s ease;
}

.run-sub {
  font-size: 13px;
  color: var(--cw-muted);
}

.countdown-box {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px;
  border-radius: 10px;
  background: var(--cw-warn-soft);
  border: 1px solid var(--cw-warn);
  color: var(--cw-warn);
}

.cd-num {
  font-size: 24px;
  font-weight: 900;
  flex-shrink: 0;
}

.countdown-box p {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--cw-text);
}

.fork-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.fork-top {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
}

.fork-bars {
  display: grid;
  grid-template-columns: repeat(10, 1fr);
  gap: 4px;
}

.fork-bars .fb {
  height: 8px;
  border-radius: 3px;
  background: var(--cw-bg);
}

.fork-bars .fb.done {
  background: var(--cw-ok);
}

.fork-bars .fb.cur {
  background: var(--cw-warn);
}

.queue-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.queue-row {
  display: flex;
  justify-content: space-between;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--cw-panel-2);
  font-size: 13px;
}

.queue-row.running {
  background: var(--cw-accent-soft);
  color: var(--cw-accent);
  font-weight: 700;
}

.queue-row.done .q-st {
  color: var(--cw-ok);
}

.queue-row.failed .q-st {
  color: var(--cw-danger);
}

.verdict-card {
  padding: 12px;
  border-radius: 12px;
  border: 1px solid var(--cw-line);
}

.verdict-card.ok {
  background: var(--cw-ok-soft);
  border-color: var(--cw-ok);
  color: var(--cw-ok);
}

.verdict-card.warn {
  background: var(--cw-warn-soft);
  border-color: var(--cw-warn);
  color: var(--cw-warn);
}

.verdict-card.danger {
  background: var(--cw-danger-soft);
  border-color: var(--cw-danger);
  color: var(--cw-danger);
}

.verdict-card p {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--cw-text);
  line-height: 1.45;
}

.l3d-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  font-size: 12px;
}

.l3d-grid > div {
  padding: 6px 8px;
  border-radius: 8px;
  background: var(--cw-bg);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.l3d-grid span {
  color: var(--cw-muted);
  font-size: 11px;
}

.diff-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.diff-row {
  text-align: left;
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid var(--cw-line);
  background: var(--cw-panel-2);
  color: var(--cw-text);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.diff-row.focused {
  border-color: var(--cw-accent);
}

.diff-top,
.diff-sub {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}

.diff-label {
  font-weight: 700;
}

.diff-delta {
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--cw-accent-soft);
  color: var(--cw-accent);
  font-weight: 700;
}

.diff-delta.warn {
  background: var(--cw-warn-soft);
  color: var(--cw-warn);
}

.empty-diff {
  padding: 14px;
  text-align: center;
  font-size: 12px;
  color: var(--cw-muted);
}

.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 55;
  background: rgba(8, 12, 18, 0.68);
  display: grid;
  place-items: center;
  padding: 16px;
}

.modal-card {
  width: min(480px, 94vw);
  padding: 20px;
  border-radius: 16px;
  background: var(--cw-panel);
  border: 1px solid var(--cw-line-strong);
  color: var(--cw-text);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.modal-card h3 {
  margin: 0;
  font-size: 17px;
}

.modal-sub {
  margin: 0;
  font-size: 13px;
  color: var(--cw-muted);
}

.confirm-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.6;
}

.confirm-check {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--cw-panel-2);
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
}

.modal-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.hist-card {
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--cw-line);
  margin-bottom: 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.hist-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.hist-meta {
  font-size: 12px;
  color: var(--cw-muted);
}

.hist-diff {
  font-size: 12px;
  line-height: 1.5;
}

.restart-modal-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
</style>
