<template>
  <div data-testid="hmi-voice" class="overlay">
    <button
      class="hold"
      type="button"
      @pointerdown.prevent="start"
      @pointerup="end"
      @pointercancel="end"
    >
      {{ holding ? '松手结束' : '按住说话' }}
    </button>
    <p class="partial">{{ recognizing ? '识别中…' : partial }}</p>
    <p class="said">{{ session.lastUtterance }}</p>
    <div class="ops">
      <button class="hmi-btn primary" type="button" @click="say('确认')">确认</button>
      <button class="hmi-btn" type="button" @click="say('取消')">取消</button>
      <button class="hmi-btn" type="button" @click="hmi.voiceOpen = false">关闭</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { useVoicePtt } from '@/composables/useVoicePtt'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useSessionStore } from '@/stores/session'

const hmi = useHmiStore()
const session = useSessionStore()
const { holding, recognizing, partial, start, end } = useVoicePtt()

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
  position: absolute;
  inset: 0;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 20px;
  background: rgba(18, 22, 28, 0.72);
  color: #fff;
}
.hold {
  width: 220px;
  height: 220px;
  border: 0;
  border-radius: 50%;
  background: var(--hmi-accent, #3b82f6);
  color: var(--hmi-accent-text, #fff);
  font-size: 28px;
}
.partial, .said { min-height: 28px; margin: 0; font-size: 22px; }
.ops { display: flex; gap: 16px; }
</style>
