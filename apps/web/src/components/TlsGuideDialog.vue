<template>
  <el-dialog
    :model-value="modelValue"
    title="启用语音控制 · 安装内网根证书"
    width="min(520px, 92vw)"
    align-center
    destroy-on-close
    class="auth-dialog tls-guide-dialog"
    data-testid="tls-guide-dialog"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div class="tls-body">
      <p class="tls-desc">
        浏览器要求 HTTPS 安全连接才能启用麦克风语音（不用语音可直接关闭继续使用）。安装一次车端根证书后，以后扫码将自动进入 HTTPS 并直接开麦。
      </p>

      <div class="os-tabs">
        <button type="button" class="os-tab" :class="{ active: osKind === 'ios' }" @click="osKind = 'ios'">
          iOS / iPad
        </button>
        <button type="button" class="os-tab" :class="{ active: osKind === 'android' }" @click="osKind = 'android'">
          Android
        </button>
        <button type="button" class="os-tab" :class="{ active: osKind === 'desktop' }" @click="osKind = 'desktop'">
          Windows / macOS
        </button>
      </div>

      <ol v-if="osKind === 'ios'" class="tls-steps">
        <li>点击下方「下载根证书」，弹窗点<b>允许</b>下载配置描述文件。</li>
        <li>打开系统 <b>设置 → 通用 → VPN 与设备管理</b> 安装描述文件。</li>
        <li>打开 <b>设置 → 通用 → 关于本机 → 证书信任设置</b>，开启 <b>EasyFork LAN Root CA</b> 完全信任。</li>
      </ol>
      <ol v-else-if="osKind === 'android'" class="tls-steps">
        <li>点击下方「下载根证书」保存 <b>easyfork-ca.crt</b> 到本机。</li>
        <li>打开系统 <b>设置 → 安全（或隐私）→ 加密与凭据 → 安装证书 → CA 证书</b>，选择刚下载的文件即可。</li>
      </ol>
      <ol v-else class="tls-steps">
        <li>点击下方「下载根证书」保存 <b>easyfork-ca.crt</b>。</li>
        <li>Windows 双击安装到<b>受信任的根证书颁发机构</b>；macOS 拖入<b>钥匙串访问（系统）</b>并设为<b>始终信任</b>，然后重启浏览器。</li>
      </ol>

      <div class="tls-actions">
        <el-button v-if="hasCaCert" type="primary" size="large" @click="downloadCaCert">
          ① 下载根证书 (easyfork-ca.crt)
        </el-button>
        <el-button type="success" size="large" :loading="rechecking" @click="recheckAndEnterHttps">
          ② 已安装并信任，切到 HTTPS 开麦
        </el-button>
      </div>

      <p v-if="recheckMsg" class="tls-warn">{{ recheckMsg }}</p>

      <div class="tls-footer">
        <button type="button" class="text-link" :disabled="rechecking" @click="openHttpsDirectly">
          仍直接打开 HTTPS
        </button>
        <span class="dot">·</span>
        <button type="button" class="text-link" @click="$emit('update:modelValue', false)">
          暂不用语音，关闭
        </button>
      </div>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { detectClientOs, navigateToHttpsWithHandoff, probeHttps, type ClientOs } from '@/utils/tls'

const props = defineProps<{
  modelValue: boolean
  httpsOrigin: string
  hasCaCert: boolean
}>()

defineEmits<{
  (e: 'update:modelValue', val: boolean): void
}>()

const osKind = ref<ClientOs>(detectClientOs())
const rechecking = ref(false)
const recheckMsg = ref('')

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      recheckMsg.value = ''
      rechecking.value = false
    }
  }
)

function downloadCaCert() {
  window.location.href = '/api/tls/ca.crt'
}

async function recheckAndEnterHttps() {
  if (!props.httpsOrigin || rechecking.value) return
  rechecking.value = true
  recheckMsg.value = ''
  try {
    const ok = await probeHttps(props.httpsOrigin, 3000)
    if (ok) {
      await navigateToHttpsWithHandoff(props.httpsOrigin, true)
      return
    }
    recheckMsg.value =
      '暂未检测到根证书生效：请确认已在系统设置中开启完全信任后再试（部分浏览器需完全关闭重开一次）。'
  } finally {
    rechecking.value = false
  }
}

async function openHttpsDirectly() {
  if (!props.httpsOrigin || rechecking.value) return
  rechecking.value = true
  try {
    await navigateToHttpsWithHandoff(props.httpsOrigin, false)
  } finally {
    rechecking.value = false
  }
}
</script>

<style scoped>
.tls-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tls-desc {
  margin: 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--hud-muted, #9fb3a6);
}

.os-tabs {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.os-tab {
  border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.25));
  background: transparent;
  color: var(--hud-muted, #9fb3a6);
  padding: 6px 12px;
  border-radius: 8px;
  font-size: 13px;
  cursor: pointer;
}

.os-tab.active {
  border-color: var(--hud-accent, #b6ff3b);
  color: var(--hud-accent, #b6ff3b);
  background: rgba(182, 255, 59, 0.1);
  font-weight: 700;
}

.tls-steps {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--hud-text, #e8f5ec);
}

.tls-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 4px;
}

.tls-actions :deep(.el-button) {
  width: 100%;
  margin-left: 0;
}

.tls-warn {
  margin: 0;
  font-size: 13px;
  line-height: 1.5;
  color: var(--hud-warn, #ffc53d);
}

.tls-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin-top: 2px;
  font-size: 13px;
  color: var(--hud-muted, #9fb3a6);
}

.text-link {
  border: 0;
  background: transparent;
  color: var(--hud-muted, #9fb3a6);
  text-decoration: underline;
  cursor: pointer;
  padding: 2px 4px;
  font-size: 13px;
}

.text-link:hover {
  color: var(--hud-text, #e8f5ec);
}

.text-link:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.dot {
  opacity: 0.5;
}
</style>
