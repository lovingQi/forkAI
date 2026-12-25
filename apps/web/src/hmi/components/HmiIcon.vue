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
    <template v-else-if="name === 'fork-extend'">
      <path d="M4 5v14h4" />
      <path d="M8 14h12" />
      <path d="m17 11 3 3-3 3" />
      <path d="m12 11-3 3 3 3" />
    </template>
    <template v-else-if="name === 'map'">
      <path d="M3 6.5 9 4l6 2.5L21 4v13.5L15 20l-6-2.5L3 20V6.5Z" />
      <path d="M9 4v13.5M15 6.5V20" />
    </template>
    <template v-else-if="name === 'shield-ok'">
      <path d="M12 3 5 6v6c0 4.5 3 7.8 7 9 4-1.2 7-4.5 7-9V6l-7-3Z" />
      <path d="m9 12 2 2 4-4.5" />
    </template>
    <template v-else-if="name === 'shield-off'">
      <path d="M12 3 5 6v6c0 4.5 3 7.8 7 9 4-1.2 7-4.5 7-9V6l-7-3Z" />
      <path d="m9.5 9.5 5 5M14.5 9.5l-5 5" />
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
    <template v-else-if="name === 'pin'">
      <path d="M12 21s-6.5-5.8-6.5-11a6.5 6.5 0 1 1 13 0c0 5.2-6.5 11-6.5 11Z" />
      <circle cx="12" cy="10" r="2.3" />
    </template>
    <template v-else-if="name === 'pallet'">
      <rect x="4" y="5" width="16" height="9" rx="1.5" />
      <path d="M3 17.5h18M5.5 14v3.5M12 14v3.5M18.5 14v3.5M3 20h18" />
    </template>
    <template v-else-if="name === 'rotate'">
      <path d="M20 12a8 8 0 1 1-2.3-5.6L20 8.5" />
      <path d="M20 4v4.5h-4.5" />
    </template>
    <template v-else-if="name === 'play'">
      <polygon points="7 4.5 19.5 12 7 19.5 7 4.5" />
    </template>
    <template v-else-if="name === 'edit'">
      <path d="M15.2 4.8a2.1 2.1 0 0 1 3 3L8.5 17.5l-4 1 1-4 9.7-9.7Z" />
    </template>
    <template v-else-if="name === 'trash'">
      <path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13M10 11v5.5M14 11v5.5" />
    </template>
    <template v-else-if="name === 'plus'">
      <path d="M12 5v14M5 12h14" />
    </template>
    <template v-else-if="name === 'minus'">
      <path d="M5 12h14" />
    </template>
    <template v-else-if="name === 'up'">
      <path d="m6 15 6-6 6 6" />
    </template>
    <template v-else-if="name === 'down'">
      <path d="m6 9 6 6 6-6" />
    </template>
    <template v-else-if="name === 'lock'">
      <rect x="5" y="11" width="14" height="10" rx="2.5" />
      <path d="M8 11V7.5a4 4 0 0 1 8 0V11" />
    </template>
    <template v-else-if="name === 'unlock'">
      <rect x="5" y="11" width="14" height="10" rx="2.5" />
      <path d="M8 11V7.5a4 4 0 0 1 7.6-1.7" />
    </template>
    <template v-else-if="name === 'backspace'">
      <path d="M9.5 6H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9.5L4 12l5.5-6Z" />
      <path d="m12.5 9.5 4 5M16.5 9.5l-4 5" />
    </template>
    <template v-else-if="name === 'info'">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 10.5v5.5M12 7.5h.01" />
    </template>
    <template v-else-if="name === 'sun'">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2.2M12 19.3v2.2M4.9 4.9l1.6 1.6M17.5 17.5l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.9 19.1l1.6-1.6M17.5 6.5l1.6-1.6" />
    </template>
    <template v-else-if="name === 'moon'">
      <path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a6.7 6.7 0 0 0 10.5 10.5Z" />
    </template>
    <template v-else-if="name === 'volume'">
      <path d="M4 9.5h4l5-4v13l-5-4H4v-5Z" />
      <path d="M16.5 8.8a4.5 4.5 0 0 1 0 6.4M19.2 6.2a8 8 0 0 1 0 11.6" />
    </template>
    <template v-else-if="name === 'chat'">
      <path d="M4.5 6.5a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-6l-4.5 3.5V16.5h-.5a2 2 0 0 1-2-2v-8Z" />
      <path d="M8.5 9.5h7M8.5 12.8h4.5" />
    </template>
    <template v-else-if="name === 'qr'">
      <rect x="4" y="4" width="6" height="6" rx="1" />
      <rect x="14" y="4" width="6" height="6" rx="1" />
      <rect x="4" y="14" width="6" height="6" rx="1" />
      <path d="M14 14h2.5v2.5H14zM18.5 14H20v2M14 18.5h2M18 18h2v2h-2z" />
    </template>
    <template v-else-if="name === 'wifi'">
      <path d="M3.5 9.2a12.5 12.5 0 0 1 17 0M6.8 12.8a8 8 0 0 1 10.4 0M10.2 16.4a3 3 0 0 1 3.6 0M12 19.5h.01" />
    </template>
    <template v-else-if="name === 'signal'">
      <path d="M4 18v-3M9 18v-6M14 18V9M19 18V5" />
    </template>
    <template v-else-if="name === 'diag'">
      <path d="M3 12h4l2.5-6 4 12 2.5-6H21" />
    </template>
    <template v-else-if="name === 'tag'">
      <path d="M12.5 3.5H6a2.5 2.5 0 0 0-2.5 2.5v6.5l8.8 8.8a2 2 0 0 0 2.8 0l5.2-5.2a2 2 0 0 0 0-2.8l-7.8-9.8Z" />
      <circle cx="8" cy="8" r="1.2" />
    </template>
    <template v-else-if="name === 'refresh'">
      <path d="M20 6v5h-5M4 18v-5h5" />
      <path d="M5.2 9.5A7.5 7.5 0 0 1 18.2 7L20 11M18.8 14.5A7.5 7.5 0 0 1 5.8 17L4 13" />
    </template>
    <template v-else-if="name === 'save'">
      <path d="M5 4h11l3 3v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4Z" />
      <path d="M8 4v5h7V4M8 20v-6h8v6" />
    </template>
    <template v-else-if="name === 'stop'">
      <rect x="6" y="6" width="12" height="12" rx="2.5" />
    </template>
    <template v-else-if="name === 'clock'">
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.5V12l3 2" />
    </template>
    <template v-else-if="name === 'cpu'">
      <rect x="6.5" y="6.5" width="11" height="11" rx="2" />
      <rect x="10" y="10" width="4" height="4" rx="0.5" />
      <path d="M9.5 3v3.5M14.5 3v3.5M9.5 17.5V21M14.5 17.5V21M3 9.5h3.5M3 14.5h3.5M17.5 9.5H21M17.5 14.5H21" />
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
  | 'fork-extend'
  | 'map'
  | 'shield-ok'
  | 'shield-off'
  | 'alert'
  | 'estop'
  | 'control'
  | 'check'
  | 'close'
  | 'pin'
  | 'pallet'
  | 'rotate'
  | 'play'
  | 'edit'
  | 'trash'
  | 'plus'
  | 'minus'
  | 'up'
  | 'down'
  | 'lock'
  | 'unlock'
  | 'backspace'
  | 'info'
  | 'sun'
  | 'moon'
  | 'volume'
  | 'chat'
  | 'qr'
  | 'wifi'
  | 'signal'
  | 'diag'
  | 'tag'
  | 'refresh'
  | 'save'
  | 'stop'
  | 'clock'
  | 'cpu'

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
