<template>
  <div v-if="active" data-testid="hmi-estop-banner" class="banner">
    <div class="hazard top" aria-hidden="true"></div>

    <div class="core">
      <div class="badge" aria-hidden="true">
        <HmiIcon name="estop" :size="54" :stroke-width="2" />
      </div>
      <strong>急停中</strong>
      <div class="notice">
        <p v-if="robotEstop">请检查并复位车上的物理急停，然后再操作。</p>
        <p v-else>软件急停已生效。车上的物理急停仍然有效。</p>
      </div>
      <button v-if="!robotEstop" class="release-btn" type="button" @click="release">
        解除软件急停
      </button>
    </div>

    <div class="hazard bottom" aria-hidden="true"></div>
  </div>
</template>

<script setup lang="ts">
import { computed, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { consoleEstopRelease, consoleErrorMessage } from '@/api/console'
import { unlockSite } from '@/api/http'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const consoleStore = useConsoleStore()
const robot = useRobotStore()
const session = useSessionStore()
const latched = computed(() => !!consoleStore.status?.estopLatched)
const robotEstop = computed(() => robot.alarm === 'estop')
const active = computed(() => latched.value || robotEstop.value)

watch(robotEstop, (on) => {
  if (on) ElMessageBox.close()
})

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
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  background: radial-gradient(740px 440px at 50% 44%, #dc2626 0%, #991b1b 65%, #7f1d1d 100%);
  color: #ffffff;
  text-align: center;
  overflow: hidden;
}

.hazard {
  position: absolute;
  left: 0;
  right: 0;
  height: 22px;
  background: repeating-linear-gradient(
    -45deg,
    #facc15 0px,
    #facc15 18px,
    #18181b 18px,
    #18181b 36px
  );
  opacity: 0.92;
}

.hazard.top { top: 0; }
.hazard.bottom { bottom: 0; }

.core {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 20px;
  padding: 32px;
  max-width: 760px;
}

.badge {
  width: 104px;
  height: 104px;
  border-radius: 28px;
  background: rgba(255, 255, 255, 0.14);
  border: 2px solid rgba(255, 255, 255, 0.42);
  display: grid;
  place-items: center;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.28);
}

.core strong {
  font-size: 56px;
  font-weight: 900;
  letter-spacing: 0.08em;
  line-height: 1.1;
}

.notice {
  padding: 16px 28px;
  border-radius: 16px;
  background: rgba(69, 10, 10, 0.46);
  border: 1px solid rgba(255, 255, 255, 0.24);
}

.notice p {
  margin: 0;
  font-size: 22px;
  font-weight: 500;
  line-height: 1.5;
  color: #fef2f2;
}

.release-btn {
  margin-top: 8px;
  min-height: 68px;
  min-width: 240px;
  padding: 0 36px;
  border-radius: 18px;
  border: 2px solid #ffffff;
  background: #ffffff;
  color: #b91c1c;
  font-size: 22px;
  font-weight: 800;
  cursor: pointer;
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.34);
  transition: transform 90ms ease, background-color 140ms ease;
}

.release-btn:active {
  transform: scale(0.96);
  background: #fee2e2;
}
</style>
