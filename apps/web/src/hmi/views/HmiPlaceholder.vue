<template>
  <div class="ph">{{ title }}即将在后续步骤接入</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const title = computed(() => String(route.meta.title || '此页'))
</script>

<style scoped>
.ph { height: 100%; display: grid; place-items: center; color: var(--hmi-muted); }
</style>
