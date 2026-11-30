<template>
  <svg
    class="hmi-icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <template v-if="name === 'bolt'">
      <path d="M13 2 4.5 13.5h6L9.5 22 19.5 10.5h-6L13 2Z" />
    </template>
    <template v-else-if="name === 'list'">
      <rect x="4" y="4" width="16" height="16" rx="3" />
      <path d="M8.5 9h7M8.5 12.5h7M8.5 16h4.5" />
    </template>
    <template v-else-if="name === 'flow'">
      <rect x="3" y="4" width="6" height="6" rx="1.5" />
      <rect x="15" y="4" width="6" height="6" rx="1.5" />
      <rect x="9" y="14" width="6" height="6" rx="1.5" />
      <path d="M9 7h6M6 10v3a2 2 0 0 0 2 2h1M18 10v3a2 2 0 0 1-2 2h-1" />
    </template>
    <template v-else-if="name === 'charge'">
      <path d="M6 20V6a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v14" />
      <path d="M4 20h14" />
      <path d="M16 9h2a2 2 0 0 1 2 2v4a1.5 1.5 0 0 1-3 0v-2" />
      <path d="M11.5 8.5 9.5 12h2.5l-1.5 3.5" />
    </template>
    <template v-else-if="name === 'standby'">
      <circle cx="12" cy="12" r="8" />
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v3M12 19v3M2 12h3M19 12h3" />
    </template>
    <template v-else-if="name === 'manual'">
      <path d="M12 3v18M3 12h18" />
      <path d="m9 6 3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3" />
    </template>
    <template v-else-if="name === 'history'">
      <path d="M3.5 12a8.5 8.5 0 1 0 2.5-6.1L3.5 8.5" />
      <path d="M3.5 4.5v4h4" />
      <path d="M12 7.5V12l3 2" />
    </template>
    <template v-else-if="name === 'settings'">
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
    </template>
    <template v-else-if="name === 'mic'">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7" />
    </template>
    <template v-else-if="name === 'back'">
      <path d="M19 12H5M11 6l-6 6 6 6" />
    </template>
    <template v-else-if="name === 'chevron-right'">
      <path d="m9 6 6 6-6 6" />
    </template>
    <template v-else-if="name === 'radar'">
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="4" />
      <path d="M12 12 17.5 6.5" />
    </template>
    <template v-else-if="name === 'fork'">
      <path d="M7 4v15h11" />
      <path d="M7 14h9" />
      <path d="M16 5v6M13.5 7.5 16 5l2.5 2.5" />
    </template>
    <template v-else-if="name === 'map'">
      <path d="M3 6.5 9 4l6 2.5L21 4v13.5L15 20l-6-2.5L3 20V6.5Z" />
      <path d="M9 4v13.5M15 6.5V20" />
    </template>
    <template v-else-if="name === 'shield-ok'">
      <path d="M12 3 5 6v6c0 4.5 3 7.8 7 9 4-1.2 7-4.5 7-9V6l-7-3Z" />
      <path d="m9 12 2 2 4-4.5" />
    </template>
    <template v-else-if="name === 'alert'">
      <path d="M10.3 3.9 2.6 17.5A2 2 0 0 0 4.3 20.5h15.4a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" />
      <path d="M12 9.5v4.5M12 17h.01" />
    </template>
    <template v-else-if="name === 'estop'">
      <polygon points="7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2" />
      <path d="M12 8v5M12 16.5h.01" />
    </template>
    <template v-else-if="name === 'control'">
      <rect x="4" y="6" width="16" height="12" rx="3" />
      <path d="M8.5 12h3M10 10.5v3M15.5 11h.01M17.5 13h.01" />
    </template>
    <template v-else-if="name === 'check'">
      <path d="m5 12.5 4.5 4.5L19 7.5" />
    </template>
    <template v-else-if="name === 'close'">
      <path d="M6 6l12 12M18 6 6 18" />
    </template>
  </svg>
</template>

<script setup lang="ts">
export type HmiIconName =
  | 'bolt'
  | 'list'
  | 'flow'
  | 'charge'
  | 'standby'
  | 'manual'
  | 'history'
  | 'settings'
  | 'mic'
  | 'back'
  | 'chevron-right'
  | 'radar'
  | 'fork'
  | 'map'
  | 'shield-ok'
  | 'alert'
  | 'estop'
  | 'control'
  | 'check'
  | 'close'

withDefaults(
  defineProps<{
    name: HmiIconName
    size?: number
    strokeWidth?: number
  }>(),
  {
    size: 24,
    strokeWidth: 1.85
  }
)
</script>

<style scoped>
.hmi-icon {
  display: inline-block;
  flex-shrink: 0;
  vertical-align: middle;
}
</style>
