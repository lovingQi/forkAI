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
  /* 跟随当前后台调试屏主题令牌 */
  --hmi-canvas: var(--hud-bg);
  --hmi-bg: var(--hud-bg);
  --hmi-surface-1: var(--hud-bg-2);
  --hmi-surface-2: var(--hud-surface-2);
  --hmi-card: var(--hud-surface-2);
  --hmi-surface-inset: var(--hud-surface-inset);
  --hmi-surface-hover: var(--hud-surface-hover);
  --hmi-text: var(--hud-text);
  --hmi-text-2: var(--hud-text-2);
  --hmi-muted: var(--hud-muted);
  --hmi-line: var(--hud-line);
  --hmi-line-strong: var(--hud-line-strong);
  --hmi-accent: var(--hud-accent);
  --hmi-accent-2: var(--hud-accent-solid);
  --hmi-accent-text: var(--hud-accent-contrast);
  --hmi-accent-soft: var(--hud-accent-soft);
  --hmi-accent-border: var(--hud-line-strong);
  --hmi-accent-glow: var(--hud-accent-glow);
  --hmi-ok: var(--hud-done);
  --hmi-ok-soft: rgba(16, 185, 129, 0.14);
  --hmi-warn: var(--hud-warn);
  --hmi-warn-soft: rgba(245, 158, 11, 0.16);
  --hmi-danger: var(--hud-danger);
  --hmi-danger-soft: rgba(239, 68, 68, 0.16);
  --hmi-shadow: var(--hud-shadow);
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
