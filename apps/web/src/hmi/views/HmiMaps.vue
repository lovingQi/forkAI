<template>
  <div class="maps">
    <div v-if="needUnlock" class="lock">
      <HmiPasswordPad :message="message" :locked="locked" @submit="unlock" @cancel="router.push('/hmi')" />
    </div>
    <template v-else>
      <MappingView touch-ui />
      <div v-if="guide" class="guide">
        <p>单指点选和拖动。双指缩放、移动地图。长按可以查看对象。</p>
        <button type="button" class="hmi-btn primary" @click="dismiss">我知道了</button>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import MappingView from '@/views/MappingView.vue'
import HmiPasswordPad from '@/hmi/components/HmiPasswordPad.vue'
import { useHmiStore } from '@/hmi/stores/hmi'

const GUIDE_KEY = 'forkai_hmi_map_guide'
const router = useRouter()
const hmi = useHmiStore()
const message = ref('')
const locked = ref(false)
const guide = ref(localStorage.getItem(GUIDE_KEY) !== '1')
const needUnlock = computed(() => hmi.settings.hasPassword && !hmi.canEdit)

function dismiss() {
  localStorage.setItem(GUIDE_KEY, '1')
  guide.value = false
}

async function unlock(password: string) {
  try {
    await hmi.verifyPassword(password)
    message.value = ''
    locked.value = false
  } catch (e: any) {
    if (e?.response?.data?.error === 'locked') {
      locked.value = true
      message.value = '密码错误次数过多，请稍后再试'
      return
    }
    message.value = '密码不正确'
  }
}
</script>

<style scoped>
.maps { height: 100%; position: relative; }
.lock, .guide { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 16px; background: var(--hmi-bg); z-index: 5; }
.guide { background: rgba(18, 22, 28, 0.82); color: #fff; }
</style>
