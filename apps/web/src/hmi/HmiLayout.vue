<template>
  <div class="hmi-shell">
    <HmiStatusBar v-if="!taskBusy" />
    <div class="hmi-body">
      <router-view />
      <HmiIdleScreen v-if="showIdle" @wake="wake" />
      <HmiRunningPanel v-if="taskBusy" />
      <HmiTaskFailureModal />
      <HmiFaultDrawer v-if="!taskBusy" />
      <HmiEstopBanner />
      <HmiVoiceOverlay v-if="hmi.voiceOpen && !taskBusy" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getEngineStatus } from '@/api/flows'
import { useConsoleStore } from '@/stores/console'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiStatusBar from '@/hmi/components/HmiStatusBar.vue'
import HmiRunningPanel from '@/hmi/components/HmiRunningPanel.vue'
import HmiTaskFailureModal from '@/hmi/components/HmiTaskFailureModal.vue'
import HmiFaultDrawer from '@/hmi/components/HmiFaultDrawer.vue'
import HmiEstopBanner from '@/hmi/components/HmiEstopBanner.vue'
import HmiIdleScreen from '@/hmi/components/HmiIdleScreen.vue'
import HmiVoiceOverlay from '@/hmi/components/HmiVoiceOverlay.vue'
import { useIdleTimer } from '@/hmi/composables/useIdleTimer'
import { useWakeVoice } from '@/hmi/composables/useWakeVoice'
import '@/hmi/styles/hmi.css'

const consoleStore = useConsoleStore()
const session = useSessionStore()
const trace = useTraceStore()
const hmi = useHmiStore()
const { idle } = useIdleTimer()
useWakeVoice()
const swallowing = ref(false)
const hadDark = ref(false)
let swallowTimer = 0
const showIdle = computed(() => idle.value || swallowing.value)
const flowBusy = computed(() => session.flowStatus === 'running' || session.flowStatus === 'paused')
const missionBusy = computed(
  () =>
    (trace.mission?.source === 'external' || trace.mission?.source === 'route') &&
    (trace.mission.status === 'running' || trace.mission.status === 'paused')
)
const taskBusy = computed(() => flowBusy.value || missionBusy.value)

watch(
  () => consoleStore.isKiosk,
  (isKiosk) => {
    if (isKiosk) document.documentElement.dataset.hmiKiosk = '1'
    else delete document.documentElement.dataset.hmiKiosk
  },
  { immediate: true }
)

watch(taskBusy, (busy) => {
  if (busy) {
    hmi.faultDrawerOpen = false
    hmi.voiceOpen = false
    hmi.sleepWake()
  }
})

watch(() => hmi.voiceOpen, (open) => {
  if (open && idle.value) {
    idle.value = false
  }
})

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
  void hmi.loadFaultCatalog()
  consoleStore.loadStatus().catch(() => {})
  try {
    const st = await getEngineStatus()
    session.syncEngineStatus(st)
  } catch {
    /* 未配对时路由守卫不会进到这里 */
  }
  trace.loadHistory().catch(() => {})
})

onBeforeUnmount(() => {
  window.clearTimeout(swallowTimer)
  document.documentElement.classList.toggle('dark', hadDark.value)
  delete document.documentElement.dataset.hmiTheme
  delete document.documentElement.dataset.hmiKiosk
})
</script>

