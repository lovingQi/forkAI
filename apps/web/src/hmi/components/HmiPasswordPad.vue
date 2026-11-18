<template>
  <div class="pad">
    <p class="title">请输入密码</p>
    <p class="dots">{{ '●'.repeat(value.length) || ' ' }}</p>
    <p v-if="message" class="err">{{ message }}</p>
    <div class="keys">
      <button v-for="key in keys" :key="key" type="button" class="hmi-btn" :disabled="locked" @click="press(key)">
        {{ key }}
      </button>
    </div>
    <div class="ops">
      <button type="button" class="hmi-btn" @click="value = value.slice(0, -1)">删除</button>
      <button type="button" class="hmi-btn" @click="emit('cancel')">取消</button>
      <button type="button" class="hmi-btn primary" :disabled="locked" @click="submit">确定</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'

defineProps<{ message?: string; locked?: boolean }>()
const emit = defineEmits<{ submit: [string]; cancel: [] }>()
const keys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0']
const value = ref('')

function press(key: string) {
  if (value.value.length >= 12) return
  value.value += key
}

function submit() {
  emit('submit', value.value)
  value.value = ''
}
</script>

<style scoped>
.pad { width: min(420px, 100%); margin: auto; display: flex; flex-direction: column; gap: 12px; }
.title, .dots { text-align: center; margin: 0; }
.dots { min-height: 32px; letter-spacing: 0.4em; font-size: 24px; }
.err { color: var(--hmi-danger); text-align: center; margin: 0; }
.keys { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.ops { display: flex; gap: 8px; }
.ops .hmi-btn { flex: 1; }
</style>
