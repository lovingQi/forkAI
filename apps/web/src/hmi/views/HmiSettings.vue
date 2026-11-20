<template>
  <div class="settings">
    <nav>
      <button
        v-for="item in menu"
        :key="item.id"
        type="button"
        :class="{ on: section === item.id }"
        @click="open(item.id)"
      >
        {{ item.label }}
      </button>
    </nav>
    <section>
      <InfoPanel v-if="section === 'info'" />
      <DisplayPanel v-else-if="section === 'display'" />
      <TransportPanel v-else-if="section === 'transport'" />
      <UtterancePanel v-else-if="section === 'utterances'" />
      <SecurityPanel v-else-if="section === 'security'" />
      <JoinPanel v-else-if="section === 'join'" />
      <NetworkPanel v-else-if="section === 'network'" />
      <DiagnosisPanel v-else-if="section === 'diagnosis'" />
      <VersionPanel v-else />
    </section>
    <div v-if="needUnlock" class="lock">
      <HmiPasswordPad :message="message" :locked="locked" @submit="unlock" @cancel="router.push('/hmi')" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiPasswordPad from '@/hmi/components/HmiPasswordPad.vue'
import InfoPanel from '@/hmi/settings/InfoPanel.vue'
import DisplayPanel from '@/hmi/settings/DisplayPanel.vue'
import TransportPanel from '@/hmi/settings/TransportPanel.vue'
import UtterancePanel from '@/hmi/settings/UtterancePanel.vue'
import SecurityPanel from '@/hmi/settings/SecurityPanel.vue'
import JoinPanel from '@/hmi/settings/JoinPanel.vue'
import DiagnosisPanel from '@/hmi/settings/DiagnosisPanel.vue'
import VersionPanel from '@/hmi/settings/VersionPanel.vue'
import NetworkPanel from '@/hmi/settings/NetworkPanel.vue'

const route = useRoute()
const router = useRouter()
const hmi = useHmiStore()
const message = ref('')
const locked = ref(false)
const menu = [
  { id: 'info', label: '本机信息' },
  { id: 'display', label: '显示与声音' },
  { id: 'transport', label: '搬运设置' },
  { id: 'utterances', label: '播报语' },
  { id: 'security', label: '密码与安全' },
  { id: 'maps', label: '地图管理' },
  { id: 'join', label: '手机接入' },
  { id: 'network', label: '网络设置' },
  { id: 'diagnosis', label: '诊断' },
  { id: 'version', label: '版本信息' }
]
const section = computed(() => String(route.params.section || 'info'))
const needUnlock = computed(() => hmi.settings.hasPassword && !hmi.canEdit)

function open(id: string) {
  if (id === 'maps') {
    router.push('/hmi/maps')
    return
  }
  router.replace(`/hmi/settings/${id}`)
}

async function unlock(password: string) {
  try {
    await hmi.verifyPassword(password)
    message.value = ''
    locked.value = false
  } catch (e: any) {
    const data = e?.response?.data || {}
    if (data.error === 'locked') {
      locked.value = true
      message.value = '密码错误次数过多，请稍后再试'
      return
    }
    message.value = '密码不正确'
  }
}
</script>

<style scoped>
.settings { height: 100%; display: grid; grid-template-columns: 220px 1fr; min-height: 0; position: relative; }
nav { display: flex; flex-direction: column; gap: 4px; padding: 12px; background: var(--hmi-card); overflow: auto; }
nav button { min-height: 56px; border: 0; border-radius: 12px; background: transparent; color: var(--hmi-text); font-size: 18px; text-align: left; padding: 0 12px; }
nav .on { background: var(--hmi-accent); color: var(--hmi-accent-text); }
section { overflow: auto; padding: 16px; }
.lock { position: absolute; inset: 0; display: flex; background: var(--hmi-bg); }
</style>
