<template>
  <div class="settings">
    <nav class="side hmi-panel">
      <button
        v-for="item in menu"
        :key="item.id"
        type="button"
        class="nav-btn"
        :class="{ on: section === item.id }"
        @click="open(item.id)"
      >
        <HmiIcon :name="item.icon" :size="20" class="nav-ico" />
        <span>{{ item.label }}</span>
        <HmiIcon v-if="item.id === 'maps' || item.id === 'calibration'" name="chevron-right" :size="18" class="nav-ext" />
      </button>
    </nav>

    <section class="content-pane">
      <div class="pane-head">
        <h2>{{ activeItem.label }}</h2>
        <p>{{ activeItem.desc }}</p>
      </div>
      <div class="pane-body">
        <InfoPanel v-if="section === 'info'" />
        <DisplayPanel v-else-if="section === 'display'" />
        <ModelsPanel v-else-if="section === 'models'" />
        <TransportPanel v-else-if="section === 'transport'" />
        <UtterancePanel v-else-if="section === 'utterances'" />
        <SecurityPanel v-else-if="section === 'security'" />
        <JoinPanel v-else-if="section === 'join'" />
        <NetworkPanel v-else-if="section === 'network'" />
        <DiagnosisPanel v-else-if="section === 'diagnosis'" />
        <VersionPanel v-else />
      </div>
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
import HmiIcon, { type HmiIconName } from '@/hmi/components/HmiIcon.vue'
import InfoPanel from '@/hmi/settings/InfoPanel.vue'
import DisplayPanel from '@/hmi/settings/DisplayPanel.vue'
import ModelsPanel from '@/hmi/settings/ModelsPanel.vue'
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

const menu: Array<{ id: string; label: string; icon: HmiIconName; desc: string }> = [
  { id: 'info', label: '本机信息', icon: 'info', desc: '车辆编号、车型、网络地址与当前加载地图' },
  { id: 'display', label: '显示与声音', icon: 'sun', desc: '浅/深座舱主题、播报音量、语音唤醒词与待机时长' },
  { id: 'models', label: '语音模型', icon: 'cpu', desc: '配置语音识别、大模型理解、语音合成音色与解析策略' },
  { id: 'transport', label: '搬运设置', icon: 'standby', desc: '指定首页一键回航与任务收尾默认待机点' },
  { id: 'utterances', label: '播报语', icon: 'chat', desc: '自定义任务流语音播报模板，保留原占位符' },
  { id: 'security', label: '密码与安全', icon: 'lock', desc: '设置或清除车载屏设置与任务编辑解锁密码' },
  { id: 'maps', label: '地图管理', icon: 'map', desc: '建图与触屏地图编辑' },
  { id: 'calibration', label: '车辆标定', icon: 'control', desc: '底盘运动、2D/3D 激光外参与货叉伸缩 3D 自动标定' },
  { id: 'join', label: '手机接入', icon: 'qr', desc: '手机扫码接入控制台调试与查看状态' },
  { id: 'network', label: '网络设置', icon: 'wifi', desc: '配置车端 WiFi / 5G 网卡、IP 地址模式与链路优先级' },
  { id: 'diagnosis', label: '诊断', icon: 'diag', desc: '核心服务自检、车况、语音模型与最近事件只读视图' },
  { id: 'version', label: '版本信息', icon: 'tag', desc: '车载屏界面、后端 core 与构建提交信息' }
]

const section = computed(() => String(route.params.section || 'info'))
const activeItem = computed(() => menu.find((m) => m.id === section.value) || menu[0])
const needUnlock = computed(() => hmi.settings.hasPassword && !hmi.canEdit)

function open(id: string) {
  if (id === 'maps') {
    router.push('/hmi/maps')
    return
  }
  if (id === 'calibration') {
    router.push('/hmi/calibration')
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
.settings {
  height: 100%;
  display: grid;
  grid-template-columns: 262px 1fr;
  gap: 18px;
  padding: 18px;
  box-sizing: border-box;
  min-height: 0;
  position: relative;
}

.side {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px;
  overflow: auto;
  min-height: 0;
}

.nav-btn {
  min-height: 58px;
  padding: 0 14px;
  border: 1px solid transparent;
  border-radius: 14px;
  background: transparent;
  color: var(--hmi-text-2);
  font-size: 18px;
  font-weight: 700;
  text-align: left;
  display: flex;
  align-items: center;
  gap: 12px;
  cursor: pointer;
  flex-shrink: 0;
  transition: background-color 120ms ease, color 120ms ease, transform 80ms ease;
}

.nav-btn:active {
  transform: scale(0.97);
}

.nav-ico {
  color: var(--hmi-muted);
}

.nav-ext {
  margin-left: auto;
  color: var(--hmi-muted);
}

.nav-btn.on {
  background: linear-gradient(135deg, var(--hmi-accent) 0%, var(--hmi-accent-2) 100%);
  color: var(--hmi-accent-text);
  box-shadow: 0 6px 16px var(--hmi-accent-glow);
}

.nav-btn.on .nav-ico {
  color: currentColor;
}

.content-pane {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.pane-head {
  padding: 2px 4px;
  flex-shrink: 0;
}

.pane-head h2 {
  margin: 0;
  font-size: 24px;
  font-weight: 800;
}

.pane-head p {
  margin: 4px 0 0;
  font-size: 15px;
  color: var(--hmi-muted);
}

.pane-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding-right: 4px;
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
