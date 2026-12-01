<template>
  <div class="join hmi-panel">
    <QrJoinPanel />
    <div class="steps">
      <div class="step-item">
        <span class="num hmi-num">1</span>
        <span>确保手机与车载工控机处于同一局域网</span>
      </div>
      <div class="step-item">
        <span class="num hmi-num">2</span>
        <span>使用手机浏览器或微信扫码打开接入链接</span>
      </div>
      <div class="step-item">
        <span class="num hmi-num">3</span>
        <span>二维码为一次性凭证，过期前自动刷新</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import QrJoinPanel from '@/components/QrJoinPanel.vue'
</script>

<style scoped>
.join {
  padding: 28px 32px;
  display: grid;
  grid-template-columns: auto 1fr;
  align-items: center;
  gap: 36px;
  max-width: 820px;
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
