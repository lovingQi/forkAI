<template>
  <div class="hmi-cal-wrap" data-testid="hmi-calibration-page">
    <div v-if="needUnlock" class="lock">
      <HmiPasswordPad
        :message="message"
        :locked="locked"
        @submit="unlock"
        @cancel="router.push('/hmi/settings')"
      />
    </div>
    <CalibrationWorkbench v-else mode="hmi" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import CalibrationWorkbench from '@/components/calibration/CalibrationWorkbench.vue'
import HmiPasswordPad from '@/hmi/components/HmiPasswordPad.vue'
import { useHmiStore } from '@/hmi/stores/hmi'

const router = useRouter()
const hmi = useHmiStore()
const message = ref('')
const locked = ref(false)
const needUnlock = computed(() => hmi.settings.hasPassword && !hmi.canEdit)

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
.hmi-cal-wrap {
  height: 100%;
  min-height: 0;
  position: relative;
}

.lock {
  position: absolute;
  inset: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--hmi-canvas);
}
</style>
