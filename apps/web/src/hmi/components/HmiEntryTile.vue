<template>
  <button
    class="tile"
    :class="{ featured }"
    type="button"
    :disabled="disabled"
    @click="go"
  >
    <div class="tile-top" aria-hidden="true">
      <span class="icon-badge">
        <HmiIcon v-if="icon" :name="icon" :size="36" :stroke-width="1.8" />
        <span v-else class="mark-fallback">{{ mark }}</span>
      </span>
      <span class="corner-arrow">
        <HmiIcon name="chevron-right" :size="20" />
      </span>
    </div>

    <span v-if="icon" class="watermark" aria-hidden="true">
      <HmiIcon :name="icon" :size="172" :stroke-width="1.15" />
    </span>

    <div class="tile-body">
      <span v-if="meta" class="tile-meta hmi-num">{{ meta }}</span>
      <span class="body-rule" aria-hidden="true"></span>
      <span class="tile-label">{{ label }}</span>
      <span v-if="subtitle" class="tile-sub" aria-hidden="true">{{ subtitle }}</span>
    </div>
  </button>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import HmiIcon, { type HmiIconName } from '@/hmi/components/HmiIcon.vue'

const props = defineProps<{
  label: string
  subtitle?: string
  meta?: string
  icon?: HmiIconName
  mark?: string
  to?: string
  disabled?: boolean
  featured?: boolean
}>()

const emit = defineEmits<{ press: [] }>()
const router = useRouter()

function go() {
  if (props.to) router.push(props.to)
  else emit('press')
}
</script>

<style scoped>
.tile {
  position: relative;
  overflow: hidden;
  min-height: 160px;
  height: 100%;
  padding: 28px 24px 26px;
  border: 1px solid var(--hmi-line);
  border-radius: 26px;
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: stretch;
  text-align: left;
  cursor: pointer;
  transition:
    transform 100ms cubic-bezier(0.2, 0.8, 0.2, 1),
    border-color 150ms ease,
    box-shadow 150ms ease;
}

.tile::after {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(280px 200px at 100% 0%, var(--hmi-accent-soft), transparent 72%);
  pointer-events: none;
  opacity: 0.7;
}

.tile:active:not(:disabled) {
  transform: scale(0.975);
  border-color: var(--hmi-accent-border);
}

.tile:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}

.tile-top {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
}

.icon-badge {
  width: 74px;
  height: 74px;
  border-radius: 22px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  display: grid;
  place-items: center;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.25);
}

.mark-fallback {
  font-size: 18px;
  font-weight: 700;
}

.corner-arrow {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-muted);
  display: grid;
  place-items: center;
}

.watermark {
  position: absolute;
  right: -24px;
  top: 46%;
  transform: translateY(-50%);
  color: var(--hmi-accent);
  opacity: 0.065;
  pointer-events: none;
  z-index: 0;
}

.tile.featured .watermark {
  color: #ffffff;
  opacity: 0.1;
}

.tile-body {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.tile-meta {
  align-self: flex-start;
  height: 30px;
  padding: 0 12px;
  border-radius: 999px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
  font-size: 14px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.tile.featured .tile-meta {
  background: rgba(255, 255, 255, 0.16);
  border-color: rgba(255, 255, 255, 0.26);
  color: #f8fafc;
}

.body-rule {
  width: 34px;
  height: 3px;
  border-radius: 999px;
  background: var(--hmi-accent);
  opacity: 0.5;
  margin-bottom: 2px;
}

.tile.featured .body-rule {
  background: #93c5fd;
  opacity: 0.85;
}

.tile-label {
  font-size: 27px;
  font-weight: 800;
  letter-spacing: -0.01em;
  line-height: 1.2;
}

.tile-sub {
  font-size: 16px;
  font-weight: 500;
  color: var(--hmi-muted);
  line-height: 1.45;
}

/* 主锚点卡片（快速下发）：深海蓝精工渐变 */
.tile.featured {
  background: linear-gradient(155deg, #162b63 0%, #1d4ed8 58%, #2563eb 100%);
  border-color: rgba(147, 197, 253, 0.34);
  color: #ffffff;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.26),
    0 16px 34px var(--hmi-accent-glow);
}

.tile.featured::after {
  background: radial-gradient(320px 220px at 88% 8%, rgba(125, 211, 252, 0.28), transparent 70%);
  opacity: 1;
}

.tile.featured .icon-badge {
  background: rgba(255, 255, 255, 0.16);
  border-color: rgba(255, 255, 255, 0.28);
  color: #ffffff;
}

.tile.featured .corner-arrow {
  background: rgba(255, 255, 255, 0.14);
  border-color: rgba(255, 255, 255, 0.2);
  color: rgba(255, 255, 255, 0.9);
}

.tile.featured .tile-sub {
  color: rgba(226, 238, 255, 0.84);
}
</style>
