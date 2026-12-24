<template>
  <Teleport to="body">
    <div v-if="open" class="hmi-pwd-modal" data-testid="hmi-password-modal" @click.self="onCancel">
      <HmiPasswordPad :message="message" :locked="locked" @submit="onSubmit" @cancel="onCancel" />
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiPasswordPad from '@/hmi/components/HmiPasswordPad.vue'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ unlocked: []; cancel: [] }>()

const hmi = useHmiStore()
const message = ref('')
const locked = ref(false)

watch(
  () => props.open,
  (v) => {
    if (v) {
      message.value = ''
      locked.value = false
    }
  }
)

async function onSubmit(password: string) {
  try {
    await hmi.verifyPassword(password)
    message.value = ''
    locked.value = false
    emit('unlocked')
  } catch (e: any) {
    const data = e?.response?.data || {}
    if (data.error === 'locked') {
      locked.value = true
      message.value = '密码错误次数过多，请稍后再试'
      return
    }
    message.value = '密码不正确'
  }
}

function onCancel() {
  emit('cancel')
}
</script>

<style scoped>
.hmi-pwd-modal {
  position: fixed;
  inset: 0;
  z-index: 2500;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(9, 14, 24, 0.72);
  backdrop-filter: blur(4px);
}
</style>
