<template>
  <div class="maps-workspace" data-testid="web-maps-workspace">
    <HmiMaps initial-tab="mapping" :touch-ui="false" :kiosk-mode="false" />
  </div>
</template>

<script setup lang="ts">
import HmiMaps from '@/hmi/views/HmiMaps.vue'
</script>

<style scoped>
.maps-workspace {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  /* 适配手机/PC 深色 HUD 主题下的 HMI 样式变量 */
  --hmi-canvas: #0b110d;
  --hmi-bg: #0b110d;
  --hmi-surface-1: #101712;
  --hmi-surface-2: #151f18;
  --hmi-card: #151f18;
  --hmi-surface-inset: #0c130e;
  --hmi-surface-hover: #1a271e;
  --hmi-text: #e8f5e1;
  --hmi-text-2: #b5c7b6;
  --hmi-muted: #7f8f84;
  --hmi-line: rgba(182, 255, 59, 0.2);
  --hmi-line-strong: rgba(182, 255, 59, 0.36);
  --hmi-accent: #b6ff3b;
  --hmi-accent-2: #9ae826;
  --hmi-accent-text: #0a100c;
  --hmi-accent-soft: rgba(182, 255, 59, 0.14);
  --hmi-accent-border: rgba(182, 255, 59, 0.36);
  --hmi-accent-glow: rgba(182, 255, 59, 0.24);
  --hmi-ok: #34d399;
  --hmi-ok-soft: rgba(52, 211, 153, 0.14);
  --hmi-warn: #f59e0b;
  --hmi-warn-soft: rgba(245, 158, 11, 0.16);
  --hmi-danger: #f87171;
  --hmi-danger-soft: rgba(248, 113, 113, 0.16);
  --hmi-shadow: 0 6px 20px rgba(0, 0, 0, 0.3);
  color: var(--hmi-text);
  background: var(--hmi-canvas);
}

.maps-workspace :deep(.hmi-card) {
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  border-radius: 14px;
}

.maps-workspace :deep(.hmi-btn) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border-radius: 10px;
  padding: 8px 14px;
  font-weight: 700;
  cursor: pointer;
  border: 1px solid var(--hmi-line-strong);
  background: var(--hmi-surface-1);
  color: var(--hmi-text);
}

.maps-workspace :deep(.hmi-btn.primary) {
  background: var(--hmi-accent);
  color: var(--hmi-accent-text);
  border-color: var(--hmi-accent);
}

.maps-workspace :deep(.hmi-btn:disabled) {
  opacity: 0.45;
  cursor: not-allowed;
}

.maps-workspace :deep(.hmi-mono) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}
</style>
