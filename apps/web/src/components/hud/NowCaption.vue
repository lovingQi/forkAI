<template>
  <div v-if="entry" class="caption" :class="{ asking: entry.cat === 'ASK' }" :key="entry.id">
    <div class="msg">{{ entry.msg }}</div>
    <div class="en">{{ meta.id }} · {{ meta.en }}</div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { catMeta } from '@/api/trace'
import { useTraceStore } from '@/stores/trace'

const trace = useTraceStore()
const entry = computed(() => trace.caption)
const meta = computed(() => catMeta(entry.value?.cat || ''))
</script>

<style scoped>
.caption {
  background: var(--hud-caption-bg, rgba(11, 16, 27, 0.88));
  border: 1px solid rgba(148, 163, 184, 0.25);
  border-radius: var(--hud-radius-sm, 6px);
  padding: 8px 14px;
  backdrop-filter: blur(8px);
  animation: fade 0.35s ease;
  max-height: 36vh;
  overflow-y: auto;
  color: #f8fafc;
}
.caption.asking {
  border-color: rgba(255, 197, 61, 0.78);
  box-shadow: 0 0 18px rgba(255, 197, 61, 0.2);
}
.msg { font-size: 24px; font-weight: 700; line-height: 1.3; word-break: break-word; color: #f8fafc; }
.en {
  margin-top: 2px;
  font-family: var(--hud-mono);
  font-size: 12px;
  letter-spacing: 0.08em;
  color: #94a3b8;
}
@keyframes fade {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: none; }
}
</style>
