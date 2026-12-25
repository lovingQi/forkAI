<template>
  <div class="join hmi-panel">
    <div class="left">
      <div v-if="canShowCa" class="mode-tabs">
        <button type="button" class="tab-btn" :class="{ active: mode === 'join' }" @click="mode = 'join'">
          扫码接入
        </button>
        <button type="button" class="tab-btn" :class="{ active: mode === 'ca' }" @click="openCa">
          语音根证书
        </button>
      </div>

      <QrJoinPanel v-if="mode === 'join'" />

      <div v-else class="ca-qr">
        <div class="ca-box">
          <img v-if="caQr" :src="caQr" alt="根证书下载二维码" class="ca-img" />
        </div>
        <p class="ca-url hmi-mono">{{ tls?.caUrl }}</p>
        <p class="ca-tip">首次使用手机/平板语音需安装一次</p>
      </div>
    </div>

    <div v-if="mode === 'join'" class="steps">
      <div class="step-item">
        <span class="num hmi-num">1</span>
        <span>确保手机/平板与车载工控机处于同一局域网</span>
      </div>
      <div class="step-item">
        <span class="num hmi-num">2</span>
        <span>
          使用浏览器扫码直接进入{{ tls?.active ? '（已装证书自动切 HTTPS 开麦，未装证书直接 HTTP 进入）' : '' }}
        </span>
      </div>
      <div class="step-item">
        <span class="num hmi-num">3</span>
        <span>二维码为一次性凭证，过期前自动刷新</span>
      </div>
      <div v-if="canShowCa" class="step-item ca-hint">
        <span class="num hmi-num">!</span>
        <span>不用语音可直接扫码使用；如需手机/平板开麦，可切到「语音根证书」或在进入后点击语音按钮按引导安装（每台设备仅需一次）</span>
      </div>
    </div>

    <div v-else class="steps">
      <div class="step-item">
        <span class="num hmi-num">1</span>
        <span>用手机/平板浏览器扫描左侧二维码下载 <b>easyfork-ca.crt</b></span>
      </div>
      <div class="step-item">
        <span class="num hmi-num">2</span>
        <span><b>iOS / iPad</b>：设置 → 通用 → VPN 与设备管理安装描述文件，再到「关于本机 → 证书信任设置」开启完全信任</span>
      </div>
      <div class="step-item">
        <span class="num hmi-num">3</span>
        <span><b>Android</b>：设置 → 安全 → 加密与凭据 → 安装证书 → CA 证书，选择下载的文件即可永久生效</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import QRCode from 'qrcode'
import { getTlsStatus, type TlsStatus } from '@/api/console'
import QrJoinPanel from '@/components/QrJoinPanel.vue'

const tls = ref<TlsStatus | null>(null)
const mode = ref<'join' | 'ca'>('join')
const caQr = ref('')

const canShowCa = computed(() => Boolean(tls.value?.hasCaCert && tls.value?.caUrl))

async function openCa() {
  mode.value = 'ca'
  if (caQr.value || !tls.value?.caUrl) return
  try {
    caQr.value = await QRCode.toDataURL(tls.value.caUrl, {
      margin: 2,
      width: 280,
      color: { dark: '#0f172a', light: '#ffffff' }
    })
  } catch {
    /* ignore */
  }
}

onMounted(async () => {
  try {
    tls.value = await getTlsStatus()
  } catch {
    /* 忽略，保持默认扫码加入 */
  }
})
</script>

<style scoped>
.join {
  padding: 28px 32px;
  display: grid;
  grid-template-columns: auto 1fr;
  align-items: center;
  gap: 36px;
  max-width: 900px;
}

.left {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
}

.mode-tabs {
  display: inline-flex;
  padding: 4px;
  border-radius: 999px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  gap: 4px;
}

.tab-btn {
  border: 0;
  background: transparent;
  color: var(--hmi-muted);
  padding: 8px 18px;
  border-radius: 999px;
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
}

.tab-btn.active {
  background: var(--hmi-accent);
  color: #ffffff;
}

.ca-qr {
  display: grid;
  justify-items: center;
  gap: 10px;
}

.ca-box {
  padding: 14px;
  border-radius: 22px;
  background: #ffffff;
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-shadow);
}

.ca-img {
  width: 240px;
  height: 240px;
  display: block;
  border-radius: 8px;
}

.ca-url {
  margin: 0;
  font-size: 13px;
  color: var(--hmi-muted);
  max-width: 280px;
  word-break: break-all;
  text-align: center;
}

.ca-tip {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: var(--hmi-accent);
  padding: 4px 14px;
  border-radius: 999px;
  background: var(--hmi-accent-soft);
}

.steps {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.step-item {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  font-size: 17px;
  color: var(--hmi-text-2);
  line-height: 1.4;
}

.step-item.ca-hint {
  border-color: var(--hmi-accent);
  background: var(--hmi-accent-soft);
  color: var(--hmi-text);
}

.num {
  width: 32px;
  height: 32px;
  border-radius: 10px;
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-weight: 800;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}
</style>
