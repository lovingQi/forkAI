<template>
  <div v-if="active" data-testid="hmi-estop-banner" class="banner">
    <strong>急停中</strong>
    <p v-if="robotEstop">请检查并复位车上的物理急停，然后再操作。</p>
    <p v-else>软件急停已生效。车上的物理急停仍然有效。</p>
    <button v-if="!robotEstop" class="hmi-btn danger" type="button" @click="release">解除软件急停</button>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { consoleEstopRelease, consoleErrorMessage } from '@/api/console'
import { unlockSite } from '@/api/http'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'

const consoleStore = useConsoleStore()
const robot = useRobotStore()
const session = useSessionStore()
const latched = computed(() => !!consoleStore.status?.estopLatched)
const robotEstop = computed(() => robot.alarm === 'estop')
const active = computed(() => latched.value || robotEstop.value)

async function release() {
  try {
    await ElMessageBox.confirm('确认解除软件急停并恢复电机？', '解除软件急停', {
      confirmButtonText: '确定',
      cancelButtonText: '取消'
    })
    await unlockSite({ local: true, force: true })
    await session.refreshSite()
    await consoleEstopRelease(true)
    await consoleStore.loadStatus()
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(consoleErrorMessage(e))
  }
}
</script>

<style scoped>
.banner {
  position: absolute;
  inset: 0;
  z-index: 40;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  background: rgba(220, 38, 38, 0.94);
  color: #fff;
  text-align: center;
}
.banner strong { font-size: 48px; }
.banner p { margin: 0; font-size: 20px; }
</style>
