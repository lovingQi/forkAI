<template>
  <div data-testid="hmi-voice" class="overlay">
    <div v-if="wakeActive" class="wake-badge">
      <span class="wake-dot"></span>
      <span>
        免唤醒连续对话 · 唤醒词「{{ hmi.settings.wakeWord }}」
        <template v-if="hmi.settings.wakeContinuousSeconds > 0">
          · {{ hmi.settings.wakeContinuousSeconds }}秒内可直接说下一句
        </template>
        · 说「退出」回到待命
      </span>
    </div>

    <div class="orb-stage" :class="{ holding: orbHolding, recognizing: orbRecognizing }">
      <span class="wave w1" aria-hidden="true"></span>
      <span class="wave w2" aria-hidden="true"></span>
      <span class="wave w3" aria-hidden="true"></span>
      <svg v-if="orbRecognizing" class="spin-arc" viewBox="0 0 260 260" aria-hidden="true">
        <circle cx="130" cy="130" r="122" fill="none" stroke="rgba(125,211,252,0.22)" stroke-width="4" />
        <path d="M 130 8 A 122 122 0 0 1 252 130" fill="none" stroke="#38bdf8" stroke-width="5" stroke-linecap="round" />
      </svg>
      <button
        class="hold"
        type="button"
        @pointerdown.prevent="onHoldStart"
        @pointerup="onHoldEnd"
        @pointercancel="onHoldEnd"
      >
        <HmiIcon name="mic" :size="50" :stroke-width="1.9" />
        <span>{{ holdLabel }}</span>
      </button>
    </div>

    <HmiHelpGuideCard v-if="showHelpGuide" inline />

    <div v-else class="transcript" :class="{ awaiting: isAwaiting }">
      <p class="partial">{{ statusText }}</p>
      <p v-if="displayUtterance" class="said" :class="{ detail: isAwaiting }">
        {{ displayUtterance }}
      </p>
      <div v-if="showStarterChips" class="starter-chips" data-testid="hmi-help-starters">
        <button
          v-for="item in starterPrompts"
          :key="item.prompt"
          type="button"
          class="starter-chip"
          @click="say(item.prompt)"
        >
          {{ item.label }}
        </button>
      </div>
    </div>

    <div class="ops">
      <button class="hmi-btn primary" type="button" @click="say('确认')">
        <HmiIcon name="check" :size="20" />
        <span>确认</span>
      </button>
      <button class="hmi-btn ghost" type="button" @click="say('取消')">
        <span>取消</span>
      </button>
      <button class="hmi-btn ghost" type="button" @click="closeOverlay">
        <HmiIcon name="close" :size="20" />
        <span>关闭</span>
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useVoicePtt } from '@/composables/useVoicePtt'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import HmiHelpGuideCard from '@/hmi/components/HmiHelpGuideCard.vue'

const hmi = useHmiStore()
const session = useSessionStore()
const trace = useTraceStore()
const { holding, recognizing, partial, start, end } = useVoicePtt()

const isAwaiting = computed(() => trace.mission?.status === 'waiting')
const showHelpGuide = computed(() => Boolean(session.activeHelpGuide && !isAwaiting.value))
const starterPrompts = [
  { label: '这车怎么用？', prompt: '第一次用这台车怎么开始' },
  { label: '怎么去取货？', prompt: '怎么让你去取货' },
  { label: '去哪建图？', prompt: '去哪建图' },
  { label: '怎么自动标定？', prompt: '怎么自动标定' }
]
const showStarterChips = computed(
  () => !isAwaiting.value && !displayUtterance.value && !holding.value && !recognizing.value
)
const displayUtterance = computed(() => {
  if (isAwaiting.value && trace.caption?.cat === 'ASK' && trace.caption.msg) {
    return trace.caption.msg
  }
  return session.lastUtterance
})

const wakeActive = computed(() =>
  ['replying', 'listening', 'speaking', 'recognizing'].includes(hmi.wakeState)
)
const orbHolding = computed(() =>
  holding.value || hmi.wakeState === 'listening' || hmi.wakeState === 'speaking'
)
const orbRecognizing = computed(() =>
  recognizing.value || hmi.wakeState === 'recognizing'
)
const holdLabel = computed(() => {
  if (holding.value) return '松手结束'
  if (hmi.wakeState === 'speaking') return '正在收音'
  if (hmi.wakeState === 'listening') return '直接说话'
  if (hmi.wakeState === 'replying') return '播报中'
  return '按住说话'
})
const statusText = computed(() => {
  if (recognizing.value) return '识别中…'
  if (partial.value) return partial.value
  if (holding.value) return '正在聆听…'
  if (wakeActive.value && hmi.wakeHint) {
    // 避免非追问短回复与下方 .said 显示完全相同的两行重复文本
    if (!isAwaiting.value && hmi.wakeHint === displayUtterance.value) {
      return hmi.wakeState === 'replying' ? '正在播报' : hmi.wakeHint
    }
    return hmi.wakeHint
  }
  if (isAwaiting.value) return '请核对任务，说「确认」或「取消」，也可点击下方按钮'
  return hmi.settings.wakeEnabled
    ? `按住说话，或直接喊「${hmi.settings.wakeWord}」`
    : '按下按钮说出指令'
})

function onHoldStart() {
  hmi.pauseWakeForPtt()
  void start()
}

function onHoldEnd() {
  end()
  if (!recognizing.value) {
    hmi.resumeWakeAfterPtt()
  }
}

watch(recognizing, (rec, prev) => {
  if (prev && !rec && !holding.value) {
    hmi.resumeWakeAfterPtt()
  }
})

function closeOverlay() {
  hmi.resumeWakeAfterPtt()
  hmi.sleepWake()
  hmi.voiceOpen = false
}

onBeforeUnmount(() => {
  hmi.resumeWakeAfterPtt()
})

async function say(text: string) {
  try {
    await session.sendText(text, 'ptt')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || e?.message || '发送失败')
  }
}
</script>

<style scoped>
.overlay {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 24px;
  padding: 32px;
  background:
    radial-gradient(620px 440px at 50% 42%, rgba(30, 64, 175, 0.36), transparent 72%),
    rgba(6, 10, 19, 0.93);
  color: #f8fafc;
}

.wake-badge {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 8px 18px;
  border-radius: 999px;
  background: rgba(14, 165, 233, 0.16);
  border: 1px solid rgba(56, 189, 248, 0.42);
  color: #bae6fd;
  font-size: 16px;
  font-weight: 600;
}

.wake-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #38bdf8;
  box-shadow: 0 0 10px #38bdf8;
}

.orb-stage {
  position: relative;
  width: 280px;
  height: 280px;
  display: grid;
  place-items: center;
}

.wave {
  position: absolute;
  width: 216px;
  height: 216px;
  border-radius: 50%;
  border: 2px solid rgba(56, 189, 248, 0.42);
  opacity: 0;
  pointer-events: none;
}

.orb-stage:not(.holding):not(.recognizing) .w1 {
  opacity: 0.38;
  animation: orb-idle 2.8s ease-in-out infinite;
}

.orb-stage.holding .wave {
  animation: orb-ripple 1.8s cubic-bezier(0.15, 0.7, 0.3, 1) infinite;
}

.orb-stage.holding .w2 { animation-delay: 0.6s; }
.orb-stage.holding .w3 { animation-delay: 1.2s; }

@keyframes orb-idle {
  0%, 100% { transform: scale(1.03); opacity: 0.25; }
  50% { transform: scale(1.13); opacity: 0.55; }
}

@keyframes orb-ripple {
  0% { transform: scale(1); opacity: 0.72; }
  100% { transform: scale(1.58); opacity: 0; }
}

.spin-arc {
  position: absolute;
  width: 256px;
  height: 256px;
  pointer-events: none;
  animation: orb-spin 1.1s linear infinite;
}

@keyframes orb-spin {
  to { transform: rotate(360deg); }
}

.hold {
  position: relative;
  z-index: 2;
  width: 216px;
  height: 216px;
  border-radius: 50%;
  border: 2px solid rgba(147, 197, 253, 0.45);
  background: radial-gradient(circle at 32% 28%, #38bdf8 0%, #2563eb 52%, #1e3a8a 100%);
  color: #ffffff;
  font-size: 24px;
  font-weight: 800;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  cursor: pointer;
  box-shadow:
    inset 0 2px 6px rgba(255, 255, 255, 0.35),
    0 18px 46px rgba(37, 99, 235, 0.48);
  transition: transform 140ms cubic-bezier(0.2, 0.8, 0.2, 1), box-shadow 180ms ease;
}

.orb-stage.holding .hold {
  transform: scale(1.06);
  border-color: #7dd3fc;
  box-shadow:
    inset 0 2px 10px rgba(255, 255, 255, 0.45),
    0 0 0 8px rgba(56, 189, 248, 0.22),
    0 20px 56px rgba(56, 189, 248, 0.52);
}

.transcript {
  width: min(860px, 94%);
  min-height: 98px;
  padding: 18px 28px;
  border-radius: 20px;
  background: rgba(23, 34, 53, 0.78);
  border: 1px solid rgba(148, 163, 184, 0.2);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  text-align: center;
}

.transcript.awaiting {
  border-color: rgba(251, 191, 36, 0.65);
  background: rgba(23, 34, 53, 0.92);
  box-shadow: 0 0 24px rgba(251, 191, 36, 0.16);
}

.partial {
  margin: 0;
  min-height: 28px;
  font-size: 22px;
  font-weight: 700;
  color: #f8fafc;
}

.transcript.awaiting .partial {
  font-size: 18px;
  color: #fde68a;
}

.said {
  margin: 0;
  min-height: 24px;
  font-size: 18px;
  line-height: 1.45;
  color: #93c5fd;
  word-break: break-word;
}

.said.detail {
  width: 100%;
  max-height: 28vh;
  overflow-y: auto;
  font-size: 22px;
  font-weight: 700;
  line-height: 1.5;
  color: #f8fafc;
  text-align: left;
  padding: 4px 2px;
}

.ops {
  display: flex;
  gap: 16px;
}

.ops .hmi-btn {
  min-width: 144px;
  padding: 0 28px;
}

.ops .ghost {
  background: rgba(30, 41, 59, 0.88);
  border-color: rgba(148, 163, 184, 0.28);
  color: #f1f5f9;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

.starter-chips {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
  margin-top: 4px;
}

.starter-chip {
  min-height: 40px;
  padding: 6px 16px;
  border-radius: 999px;
  border: 1px solid rgba(56, 189, 248, 0.45);
  background: rgba(14, 165, 233, 0.16);
  color: #bae6fd;
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
}
</style>
