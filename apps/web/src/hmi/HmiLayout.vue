<template>
  <div class="hmi-shell">
    <HmiStatusBar />
    <div class="hmi-body">
      <router-view />
      <HmiIdleScreen v-if="showIdle" @wake="wake" />
      <HmiEstopBanner />
      <div v-if="hmi.voiceOpen" class="voice" @click="hmi.voiceOpen = false">语音操作在下一步接入，点此关闭</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { getEngineStatus } from '@/api/flows'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiStatusBar from '@/hmi/components/HmiStatusBar.vue'
import HmiEstopBanner from '@/hmi/components/HmiEstopBanner.vue'
import HmiIdleScreen from '@/hmi/components/HmiIdleScreen.vue'
import { useIdleTimer } from '@/hmi/composables/useIdleTimer'
import '@/hmi/styles/hmi.css'

const session = useSessionStore()
const trace = useTraceStore()
const hmi = useHmiStore()
const { idle } = useIdleTimer()
const swallowing = ref(false)
const hadDark = ref(false)
let swallowTimer = 0
const showIdle = computed(() => idle.value || swallowing.value)

function wake() {
  idle.value = false
  swallowing.value = true
  swallowTimer = window.setTimeout(() => (swallowing.value = false), 350)
}

onMounted(async () => {
  hadDark.value = document.documentElement.classList.contains('dark')
  try {
    await hmi.loadSettings()
  } catch {
    hmi.applyTheme()
  }
  try {
    const st = await getEngineStatus()
    session.flowStatus = st.flowStatus
    session.flowId = st.flowId || ''
    session.currentNodeId = st.currentNodeId || ''
    session.flowNodeStates = st.nodeStates || {}
  } catch {
    /* 未配对时路由守卫不会进到这里 */
  }
  trace.loadHistory().catch(() => {})
})

onBeforeUnmount(() => {
  window.clearTimeout(swallowTimer)
  document.documentElement.classList.toggle('dark', hadDark.value)
  delete document.documentElement.dataset.hmiTheme
})
</script>

<style scoped>
.voice {
  position: absolute;
  inset: 0;
  z-index: 30;
  display: grid;
  place-items: center;
  background: rgba(0, 0, 0, 0.45);
  color: #fff;
  font-size: 22px;
}
</style>
