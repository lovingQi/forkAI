<template>
  <div class="pad hmi-card">
    <div class="pad-head">
      <span class="pad-ico"><HmiIcon name="lock" :size="28" /></span>
      <div>
        <p class="title">请输入密码</p>
        <p class="sub">输入 4 到 12 位数字解锁车载屏设置</p>
      </div>
    </div>

    <div class="dots-box" :class="{ hasErr: !!message }">
      <div class="dots" aria-live="polite">
        <span v-for="n in value.length" :key="n" class="dot-item"></span>
        <span v-if="!value.length" class="dot-placeholder">等待输入</span>
      </div>
    </div>

    <p v-if="message" class="err">{{ message }}</p>

    <div class="keys">
      <button
        v-for="key in digits1to9"
        :key="key"
        type="button"
        class="hmi-btn key-btn hmi-num"
        :disabled="locked"
        @click="press(key)"
      >
        {{ key }}
      </button>
      <button type="button" class="hmi-btn key-btn aux" @click="emit('cancel')">取消</button>
      <button type="button" class="hmi-btn key-btn hmi-num" :disabled="locked" @click="press('0')">0</button>
      <button type="button" class="hmi-btn key-btn aux" :disabled="!value.length" @click="value = value.slice(0, -1)">
        <HmiIcon name="backspace" :size="22" />
        <span>删除</span>
      </button>
    </div>

    <button type="button" class="hmi-btn primary submit-btn" :disabled="locked || !value.length" @click="submit">
      <HmiIcon name="check" :size="22" />
      <span>确定</span>
    </button>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

defineProps<{ message?: string; locked?: boolean }>()
const emit = defineEmits<{ submit: [string]; cancel: [] }>()
const digits1to9 = ['1', '2', '3', '4', '5', '6', '7', '8', '9']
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
.pad {
  width: min(440px, 92%);
  margin: auto;
  padding: 26px 28px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.pad-head {
  display: flex;
  align-items: center;
  gap: 14px;
}

.pad-ico {
  width: 54px;
  height: 54px;
  border-radius: 16px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.title {
  margin: 0;
  font-size: 22px;
  font-weight: 800;
}

.sub {
  margin: 2px 0 0;
  font-size: 14px;
  color: var(--hmi-muted);
}

.dots-box {
  min-height: 60px;
  padding: 0 18px;
  border-radius: 16px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  display: flex;
  align-items: center;
  justify-content: center;
}

.dots-box.hasErr {
  border-color: var(--hmi-danger);
  background: var(--hmi-danger-soft);
}

.dots {
  display: flex;
  align-items: center;
  gap: 12px;
}

.dot-item {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: var(--hmi-accent);
  box-shadow: 0 0 10px var(--hmi-accent-glow);
}

.dot-placeholder {
  font-size: 16px;
  color: var(--hmi-muted);
}

.err {
  margin: 0;
  color: var(--hmi-danger);
  font-size: 16px;
  font-weight: 700;
  text-align: center;
}

.keys {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.key-btn {
  min-height: 68px;
  font-size: 26px;
  font-weight: 800;
  padding: 0;
}

.key-btn.aux {
  font-size: 17px;
  font-weight: 700;
  background: var(--hmi-surface-1);
  color: var(--hmi-text-2);
}

.submit-btn {
  width: 100%;
  min-height: 64px;
  font-size: 20px;
}
</style>
