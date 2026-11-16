<template>
  <button class="tile" type="button" :disabled="disabled" @click="go">
    <span class="mark">{{ mark }}</span>
    <span>{{ label }}</span>
  </button>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'

const props = defineProps<{ label: string; mark: string; to?: string; disabled?: boolean }>()
const emit = defineEmits<{ press: [] }>()
const router = useRouter()

function go() {
  if (props.to) router.push(props.to)
  else emit('press')
}
</script>

<style scoped>
.tile {
  min-height: 120px;
  border: 0;
  border-radius: 24px;
  background: var(--hmi-card);
  color: var(--hmi-text);
  box-shadow: var(--hmi-shadow);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  font-size: 22px;
}
.tile:disabled { opacity: 0.4; }
.mark {
  width: 64px;
  height: 64px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--hmi-accent);
  color: var(--hmi-accent-text);
  font-size: 16px;
}
</style>
