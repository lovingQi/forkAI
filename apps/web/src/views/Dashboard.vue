<template>
  <!-- 手机端（< 768px）：分页主视图（地图/任务/车况/日志/算力）+ 底部常驻触屏语音条 -->
  <div v-if="isMobile" class="dashboard-mobile">
    <div class="m-tabs" role="tablist" aria-label="调试视图">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        type="button"
        role="tab"
        :aria-selected="mobileTab === tab.id"
        class="m-tab"
        :class="{ active: mobileTab === tab.id }"
        @click="mobileTab = tab.id"
      >
        <span>{{ tab.label }}</span>
        <i v-if="tab.id === 'mission' && missionRunning" class="live-dot" />
      </button>
    </div>

    <div class="m-stage">
      <div v-show="mobileTab === 'map'" class="m-pane m-map-pane">
        <CanvasView :show-map="true" enable-relocate enable-route-nav />
        <div class="m-caption">
          <NowCaption />
        </div>
      </div>
      <div v-if="mobileTab === 'mission'" class="m-pane m-scroll-pane">
        <MissionTimeline class="m-full" />
      </div>
      <div v-else-if="mobileTab === 'status'" class="m-pane m-scroll-pane">
        <HudFrame title="STATUS" sub="车况" class="m-full">
          <StatusPanel />
        </HudFrame>
      </div>
      <div v-else-if="mobileTab === 'trace'" class="m-pane m-scroll-pane">
        <TracePanel class="m-full" />
      </div>
      <div v-else-if="mobileTab === 'model'" class="m-pane m-scroll-pane">
        <ModelPanel class="m-full" />
      </div>
    </div>

    <div class="m-voice-dock">
      <VoiceBar />
    </div>
  </div>

  <!-- 平板端（768px ~ 1199px）：全幅地图 + 顶部面板抽屉切换 + 底部紧凑语音条 -->
  <div
    v-else-if="isTablet"
    class="dashboard-tablet"
    :class="{ 'drawer-open': !!tabletDrawer }"
    :style="tabletStyle"
  >
    <div class="dash-map">
      <CanvasView :show-map="true" enable-relocate enable-route-nav />
    </div>

    <div class="t-pills">
      <button
        v-for="tab in drawerTabs"
        :key="tab.id"
        type="button"
        class="t-pill"
        :class="{ active: tabletDrawer === tab.id }"
        @click="toggleTabletDrawer(tab.id)"
      >
        <span>{{ tab.label }}</span>
        <i v-if="tab.id === 'mission' && missionRunning" class="live-dot" />
      </button>
    </div>

    <aside v-if="tabletDrawer" class="t-drawer">
      <MissionTimeline v-if="tabletDrawer === 'mission'" class="m-full" />
      <HudFrame v-else-if="tabletDrawer === 'status'" title="STATUS" sub="车况" class="m-full">
        <StatusPanel />
      </HudFrame>
      <TracePanel v-else-if="tabletDrawer === 'trace'" class="m-full" />
      <ModelPanel v-else-if="tabletDrawer === 'model'" class="m-full" />
    </aside>

    <div ref="tabletCaptionRef" class="t-caption">
      <NowCaption />
    </div>

    <div class="t-bottom">
      <HudFrame title="VOICE" sub="语音控制" class="voice-frame">
        <VoiceBar />
      </HudFrame>
    </div>
  </div>

  <!-- 桌面端（>= 1200px）：完整三栏 HUD 悬浮布局 -->
  <div v-else class="dashboard" :style="desktopStyle">
    <div class="dash-map" :class="{ 'hud-on': trace.hudVisible, 'map-framed': trace.hudVisible && consoleTheme.theme !== 'tactical' }">
      <CanvasView :show-map="true" enable-relocate enable-route-nav />
    </div>
    <template v-if="trace.hudVisible">
      <div class="hud-left">
        <MissionTimeline class="grow" />
        <HudFrame title="STATUS" sub="车况" collapsible class="status-frame">
          <StatusPanel />
        </HudFrame>
      </div>
      <div class="hud-right">
        <TracePanel />
      </div>
      <div ref="hudCaptionRef" class="hud-caption">
        <NowCaption />
      </div>
    </template>
    <div class="hud-bottom">
      <HudFrame title="VOICE" sub="语音控制" class="voice-frame">
        <VoiceBar />
      </HudFrame>
      <ModelPanel />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import CanvasView from '@/components/CanvasView.vue'
import StatusPanel from '@/components/StatusPanel.vue'
import VoiceBar from '@/components/VoiceBar.vue'
import HudFrame from '@/components/hud/HudFrame.vue'
import MissionTimeline from '@/components/hud/MissionTimeline.vue'
import ModelPanel from '@/components/hud/ModelPanel.vue'
import NowCaption from '@/components/hud/NowCaption.vue'
import TracePanel from '@/components/hud/TracePanel.vue'
import { useConsoleThemeStore } from '@/stores/consoleTheme'
import { useTraceStore } from '@/stores/trace'

type MobileTab = 'map' | 'mission' | 'status' | 'trace' | 'model'
type DrawerTab = 'mission' | 'status' | 'trace' | 'model'

const trace = useTraceStore()
const consoleTheme = useConsoleThemeStore()
const width = ref(window.innerWidth)
const isMobile = computed(() => width.value < 768)
const isTablet = computed(() => width.value >= 768 && width.value < 1200)
const missionRunning = computed(
  () => trace.mission?.status === 'running' || trace.mission?.status === 'waiting'
)

const mobileTab = ref<MobileTab>('map')
const tabletDrawer = ref<DrawerTab | null>('mission')
const hudCaptionRef = ref<HTMLElement | null>(null)
const tabletCaptionRef = ref<HTMLElement | null>(null)
const hudCaptionHeight = ref(0)
const tabletCaptionHeight = ref(0)

const CAPTION_GAP = 10
const DESKTOP_LEGEND_BASE = 224
const TABLET_LEGEND_BASE = 174

const desktopStyle = computed(() => ({
  '--hud-legend-bottom': `${
    hudCaptionHeight.value > 0
      ? DESKTOP_LEGEND_BASE + hudCaptionHeight.value + CAPTION_GAP
      : DESKTOP_LEGEND_BASE
  }px`,
  '--hud-framed-legend-bottom': `${
    hudCaptionHeight.value > 0
      ? 12 + hudCaptionHeight.value + CAPTION_GAP
      : 12
  }px`
}))
const tabletStyle = computed(() => ({
  '--tablet-legend-bottom': `${
    tabletCaptionHeight.value > 0
      ? TABLET_LEGEND_BASE + tabletCaptionHeight.value + CAPTION_GAP
      : TABLET_LEGEND_BASE
  }px`
}))

function measureHeight(el: HTMLElement | null): number {
  if (!el) return 0
  return Math.max(el.offsetHeight, Math.ceil(el.getBoundingClientRect().height))
}

function observeCaptionHeight(
  target: typeof hudCaptionRef,
  heightOut: typeof hudCaptionHeight
) {
  watch(
    target,
    (el, _prev, onCleanup) => {
      if (!el) {
        heightOut.value = 0
        return
      }
      const update = () => {
        heightOut.value = measureHeight(el)
      }
      update()
      if (typeof ResizeObserver === 'undefined') return
      const ro = new ResizeObserver(update)
      ro.observe(el)
      onCleanup(() => {
        ro.disconnect()
        heightOut.value = 0
      })
    },
    { immediate: true, flush: 'post' }
  )
}

observeCaptionHeight(hudCaptionRef, hudCaptionHeight)
observeCaptionHeight(tabletCaptionRef, tabletCaptionHeight)

const tabs: { id: MobileTab; label: string }[] = [
  { id: 'map', label: '地图' },
  { id: 'mission', label: '任务' },
  { id: 'status', label: '车况' },
  { id: 'trace', label: '日志' },
  { id: 'model', label: '算力' }
]
const drawerTabs: { id: DrawerTab; label: string }[] = [
  { id: 'mission', label: '任务' },
  { id: 'status', label: '车况' },
  { id: 'trace', label: '日志' },
  { id: 'model', label: '算力' }
]

function toggleTabletDrawer(id: DrawerTab) {
  tabletDrawer.value = tabletDrawer.value === id ? null : id
}

function onResize() {
  width.value = window.innerWidth
}
onMounted(() => window.addEventListener('resize', onResize))
onBeforeUnmount(() => window.removeEventListener('resize', onResize))
</script>

<style scoped>
/* ===== 桌面端 (>= 1200px) ===== */
.dashboard {
  position: relative;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: var(--hud-bg);
}
.dash-map {
  position: absolute;
  inset: 0;
}
.dash-map.hud-on.map-framed {
  top: 16px;
  left: 448px;
  right: 488px;
  bottom: 208px;
  border-radius: var(--hud-radius, 8px);
  border: 1px solid var(--hud-line);
  box-shadow: var(--hud-shadow, none);
  overflow: hidden;
}
.dash-map.hud-on.map-framed :deep(.canvas-wrap) {
  border-radius: 0;
}
.dash-map.hud-on:not(.map-framed) :deep(.canvas-top-stack) {
  top: 16px;
  left: 452px;
  right: 492px;
}
.dash-map.hud-on.map-framed :deep(.canvas-top-stack) {
  top: 10px;
  left: 10px;
  right: 10px;
}
.dash-map :deep(.canvas-legend) {
  left: 16px;
  bottom: 212px;
  transition: bottom 0.2s ease, left 0.2s ease;
}
.dash-map.hud-on:not(.map-framed) :deep(.canvas-legend) {
  left: 452px;
  bottom: var(--hud-legend-bottom, 224px);
}
.dash-map.hud-on.map-framed :deep(.canvas-legend) {
  left: 10px;
  bottom: var(--hud-framed-legend-bottom, 12px);
}
.dash-map :deep(.fpv-panel) {
  right: 16px;
  bottom: 212px;
}
.dash-map.hud-on:not(.map-framed) :deep(.fpv-panel) {
  right: 492px;
  bottom: var(--hud-legend-bottom, 224px);
  width: min(360px, max(240px, calc(100% - 960px)));
  max-height: calc(100% - 310px);
}
.dash-map.hud-on.map-framed :deep(.fpv-panel) {
  right: 10px;
  bottom: var(--hud-framed-legend-bottom, 12px);
  width: min(340px, max(220px, calc(100% - 20px)));
  max-height: calc(100% - 100px);
}
.dash-map.hud-on:not(.map-framed) :deep(.fpv-panel.expanded) {
  width: min(560px, max(280px, calc(100% - 960px)));
}
.dash-map.hud-on.map-framed :deep(.fpv-panel.expanded) {
  width: min(520px, calc(100% - 20px));
}
.hud-left,
.hud-right {
  position: absolute;
  top: 16px;
  bottom: 212px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  z-index: 2;
}
.hud-left { left: 16px; width: 420px; }
.hud-right { right: 16px; width: 460px; }
.grow { flex: 1; min-height: 0; }
.status-frame { max-height: 300px; flex: 0 1 auto; }
.hud-caption {
  position: absolute;
  left: 452px;
  right: 492px;
  bottom: 224px;
  z-index: 2;
}
.hud-bottom {
  position: absolute;
  left: 16px;
  right: 16px;
  bottom: 16px;
  height: 180px;
  display: grid;
  grid-template-columns: 1fr 720px;
  gap: 10px;
  z-index: 3;
}
.voice-frame,
.hud-bottom :deep(.model-frame) {
  height: 100%;
  min-height: 0;
}
@media (max-width: 1599px) {
  .hud-left { width: 360px; }
  .hud-right { width: 400px; }
  .dash-map.hud-on.map-framed { left: 388px; right: 428px; }
  .dash-map.hud-on:not(.map-framed) :deep(.canvas-top-stack) { left: 392px; right: 432px; }
  .dash-map.hud-on:not(.map-framed) :deep(.canvas-legend) { left: 392px; }
  .dash-map.hud-on:not(.map-framed) :deep(.fpv-panel) {
    right: 432px;
    width: min(300px, max(220px, calc(100% - 840px)));
    max-height: calc(100% - 310px);
  }
  .dash-map.hud-on:not(.map-framed) :deep(.fpv-panel.expanded) {
    width: min(440px, max(240px, calc(100% - 840px)));
  }
  .hud-caption { left: 396px; right: 436px; }
  .hud-bottom { grid-template-columns: 1fr 600px; }
}

/* ===== 平板端 (768px ~ 1199px) ===== */
.dashboard-tablet {
  position: relative;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}
.dashboard-tablet :deep(.canvas-top-stack) {
  top: 56px;
  left: 12px;
  right: 12px;
}
.dashboard-tablet.drawer-open :deep(.canvas-top-stack) {
  left: calc(min(380px, 48vw) + 20px);
}
.dashboard-tablet :deep(.canvas-legend) {
  left: 12px;
  bottom: var(--tablet-legend-bottom, 174px);
  transition: bottom 0.2s ease, left 0.2s ease;
}
.dashboard-tablet :deep(.fpv-panel) {
  right: 12px;
  bottom: var(--tablet-legend-bottom, 174px);
}
.dashboard-tablet.drawer-open :deep(.canvas-legend) {
  left: calc(min(380px, 48vw) + 20px);
}
.t-pills {
  position: absolute;
  top: 12px;
  left: 12px;
  z-index: 4;
  display: flex;
  gap: 6px;
  background: var(--hud-panel);
  border: 1px solid var(--hud-line);
  border-radius: var(--hud-radius-sm, 6px);
  padding: 4px;
  backdrop-filter: blur(8px);
}
.t-pill {
  border: 1px solid transparent;
  border-radius: var(--hud-radius-sm, 4px);
  background: transparent;
  color: var(--hud-muted);
  font-size: 13px;
  padding: 6px 12px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  transition: background-color 140ms ease, color 140ms ease;
}
.t-pill:hover:not(.active) {
  background: var(--hud-surface-hover);
  color: var(--hud-text);
}
.t-pill.active {
  color: var(--hud-accent);
  border-color: var(--hud-line-strong);
  background: var(--hud-accent-soft);
}
.t-drawer {
  position: absolute;
  top: 60px;
  left: 12px;
  bottom: 176px;
  width: min(380px, 48vw);
  z-index: 4;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.t-caption {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 174px;
  z-index: 2;
  pointer-events: none;
}
.t-bottom {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 12px;
  z-index: 4;
}

/* ===== 手机端 (< 768px) ===== */
.dashboard-mobile {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--hud-bg, #050806);
}
.m-tabs {
  flex: none;
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 4px;
  padding: 6px 8px;
  background: var(--hud-header-bg);
  border-bottom: 1px solid var(--hud-line);
}
.m-tab {
  border: 1px solid transparent;
  background: transparent;
  color: var(--hud-muted);
  font-size: 13px;
  padding: 6px 4px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  border-radius: var(--hud-radius-sm, 4px);
}
.m-tab.active {
  color: var(--hud-accent);
  border-color: var(--hud-line-strong);
  background: var(--hud-accent-soft);
  font-weight: 700;
}
.m-stage {
  flex: 1;
  min-height: 0;
  position: relative;
  overflow: hidden;
}
.m-pane {
  height: 100%;
  width: 100%;
  box-sizing: border-box;
}
.m-map-pane {
  position: relative;
}
.m-caption {
  position: absolute;
  left: 8px;
  right: 8px;
  bottom: 8px;
  z-index: 3;
  pointer-events: none;
}
.m-scroll-pane {
  padding: 8px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}
.m-full {
  flex: 1;
  min-height: 0;
  height: 100%;
}
.m-voice-dock {
  flex: none;
  padding: 8px 10px;
  background: var(--hud-header-bg);
  border-top: 1px solid var(--hud-line-strong);
}

.live-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--hud-accent, #b6ff3b);
  display: inline-block;
  animation: pulse 1.2s ease-in-out infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 0.4; }
  50% { opacity: 1; }
}
</style>
