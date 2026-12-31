<template>
  <div class="pad forkai-drive-pad">
    <button
      v-for="item in cells"
      :key="item.id"
      type="button"
      class="pad-btn"
      :class="{ stop: item.stop, down: holding === item.id }"
      :disabled="disabled && !item.stop"
      @pointerdown.prevent="onDown(item, $event)"
      @pointerup="onUp"
      @pointercancel="onUp"
    >
      <svg class="dir-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <template v-if="item.id === 'fwd'">
          <path d="M12 19V5M6.5 10.5 12 5l5.5 5.5" />
        </template>
        <template v-else-if="item.id === 'back'">
          <path d="M12 5v14M6.5 13.5 12 19l5.5-5.5" />
        </template>
        <template v-else-if="item.id === 'spin_left'">
          <path d="M4.5 12a7.5 7.5 0 1 1 2.2 5.3" />
          <path d="M4.5 7.5V12H9" />
        </template>
        <template v-else-if="item.id === 'spin_right'">
          <path d="M19.5 12a7.5 7.5 0 1 0-2.2 5.3" />
          <path d="M19.5 7.5V12H15" />
        </template>
        <template v-else-if="item.id === 'fwd_left'">
          <path d="M17 18V12a5 5 0 0 0-5-5H6" />
          <path d="M10 3.5 6 7l4 3.5" />
        </template>
        <template v-else-if="item.id === 'fwd_right'">
          <path d="M7 18V12a5 5 0 0 1 5-5h6" />
          <path d="m14 3.5 4 3.5-4 3.5" />
        </template>
        <template v-else-if="item.id === 'back_left'">
          <path d="M17 6v6a5 5 0 0 1-5 5H6" />
          <path d="m10 13.5-4 3.5 4 3.5" />
        </template>
        <template v-else-if="item.id === 'back_right'">
          <path d="M7 6v6a5 5 0 0 0 5 5h6" />
          <path d="m14 13.5 4 3.5-4 3.5" />
        </template>
        <template v-else>
          <rect x="6.5" y="6.5" width="11" height="11" rx="2.5" fill="currentColor" stroke="none" />
        </template>
      </svg>
      <span class="dir-label">{{ item.label }}</span>
    </button>
  </div>
</template>

<script setup lang="ts">
import { useHoldToRun } from '@/composables/useHoldToRun'

const props = defineProps<{ disabled?: boolean; trans: number }>()
const emit = defineEmits<{ stop: [] }>()
const { start, stop, holding } = useHoldToRun(() => props.trans)

const cells = [
  { id: 'spin_left', label: '原地左转' },
  { id: 'fwd', label: '前进' },
  { id: 'spin_right', label: '原地右转' },
  { id: 'fwd_left', label: '前进左转' },
  { id: 'stop', label: '停止', stop: true },
  { id: 'fwd_right', label: '前进右转' },
  { id: 'back_left', label: '后退左转' },
  { id: 'back', label: '后退' },
  { id: 'back_right', label: '后退右转' }
]

async function onDown(item: { id: string; stop?: boolean }, ev: PointerEvent) {
  if (item.stop) {
    await stop()
    emit('stop')
    return
  }
  if (props.disabled) return
  const el = ev.currentTarget as HTMLElement
  el.setPointerCapture?.(ev.pointerId)
  await start(item.id)
}
function onUp() {
  void stop()
}
</script>

<style scoped>
.pad {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.pad-btn {
  min-height: 64px;
  border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.22));
  border-radius: var(--hud-radius-sm, 6px);
  background: var(--hud-surface-2, #101712);
  color: var(--hud-text, #e8f5e1);
  font-size: 14px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  cursor: pointer;
  touch-action: none;
  user-select: none;
  -webkit-user-select: none;
  -webkit-touch-callout: none;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}
.pad-btn:hover:not(:disabled) {
  border-color: var(--hud-line-strong);
  background: var(--hud-surface-hover);
}
@media (max-width: 767px) {
  .pad-btn {
    min-height: 58px;
    font-size: 13px;
  }
}
.dir-ico {
  width: 22px;
  height: 22px;
}
.pad-btn.down,
.pad-btn:active:not(:disabled) {
  border-color: var(--hud-accent, #b6ff3b);
  color: var(--hud-accent, #b6ff3b);
}
.pad-btn.stop {
  color: var(--hud-danger, #ff4d4f);
  font-weight: 700;
}
.pad-btn:disabled {
  opacity: 0.4;
}
</style>

<style>
html[data-hmi-theme] .forkai-drive-pad {
  gap: 10px;
}
html[data-hmi-theme] .forkai-drive-pad .pad-btn {
  min-height: 76px;
  border-radius: 16px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 16px;
  font-weight: 700;
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  transition: transform 80ms ease, background-color 120ms ease, border-color 120ms ease;
}
html[data-hmi-theme] .forkai-drive-pad .pad-btn .dir-ico {
  width: 24px;
  height: 24px;
  color: var(--hmi-accent);
}
html[data-hmi-theme] .forkai-drive-pad .pad-btn.down,
html[data-hmi-theme] .forkai-drive-pad .pad-btn:active:not(:disabled) {
  transform: scale(0.95);
  background: linear-gradient(135deg, var(--hmi-accent) 0%, var(--hmi-accent-2) 100%);
  border-color: transparent;
  color: var(--hmi-accent-text);
  box-shadow: 0 8px 20px var(--hmi-accent-glow);
}
html[data-hmi-theme] .forkai-drive-pad .pad-btn.down .dir-ico,
html[data-hmi-theme] .forkai-drive-pad .pad-btn:active:not(:disabled) .dir-ico {
  color: currentColor;
}
html[data-hmi-theme] .forkai-drive-pad .pad-btn.stop {
  background: var(--hmi-danger-soft);
  border-color: transparent;
  color: var(--hmi-danger);
}
html[data-hmi-theme] .forkai-drive-pad .pad-btn.stop .dir-ico {
  color: var(--hmi-danger);
}
html[data-hmi-theme] .forkai-drive-pad .pad-btn.stop:active {
  background: var(--hmi-danger);
  color: #ffffff;
}
html[data-hmi-theme] .forkai-drive-pad .pad-btn.stop:active .dir-ico {
  color: #ffffff;
}
</style>
