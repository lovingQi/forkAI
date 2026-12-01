<template>
  <div class="maps">
    <div v-if="needUnlock" class="lock">
      <HmiPasswordPad :message="message" :locked="locked" @submit="unlock" @cancel="router.push('/hmi')" />
    </div>
    <template v-else>
      <MappingView touch-ui />
      <div v-if="guide" class="guide">
        <div class="guide-card hmi-card">
          <span class="guide-ico"><HmiIcon name="map" :size="36" /></span>
          <h3>触屏地图操作引导</h3>
          <div class="tips">
            <span><strong>单指</strong> 点选和拖动对象</span>
            <span><strong>双指</strong> 缩放与平移地图</span>
            <span><strong>长按</strong> 查看对象详情</span>
          </div>
          <button type="button" class="hmi-btn primary guide-btn" @click="dismiss">我知道了</button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import MappingView from '@/views/MappingView.vue'
import HmiPasswordPad from '@/hmi/components/HmiPasswordPad.vue'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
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
.maps {
  height: 100%;
  position: relative;
}
.lock,
.guide {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: var(--hmi-canvas);
  z-index: 5;
}
.guide {
  background: rgba(6, 10, 19, 0.78);
}
.guide-card {
  width: min(520px, 92%);
  padding: 28px 32px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 18px;
  text-align: center;
}
.guide-ico {
  width: 72px;
  height: 72px;
  border-radius: 22px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  display: grid;
  place-items: center;
}
.guide-card h3 {
  margin: 0;
  font-size: 24px;
  font-weight: 800;
}
.tips {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.tips span {
  padding: 12px 16px;
  border-radius: 14px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  font-size: 18px;
  color: var(--hmi-text-2);
}
.tips strong {
  color: var(--hmi-accent);
  margin-right: 8px;
}
.guide-btn {
  min-width: 200px;
}
</style>
