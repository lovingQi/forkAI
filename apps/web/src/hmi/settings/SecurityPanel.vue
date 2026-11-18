<template>
  <div class="panel">
    <p>{{ hmi.settings.hasPassword ? '修改或清除密码' : '设置密码' }}</p>
    <input v-if="hmi.settings.hasPassword" v-model="oldPassword" type="password" inputmode="numeric" placeholder="当前密码" />
    <input v-model="nextPassword" type="password" inputmode="numeric" placeholder="新密码，4 到 12 位数字" />
    <input v-model="again" type="password" inputmode="numeric" placeholder="再输入一次" />
    <button type="button" class="hmi-btn primary" @click="save">保存密码</button>
    <button v-if="hmi.settings.hasPassword" type="button" class="hmi-btn danger" @click="clearPassword">清除密码</button>
    <p class="hint">忘记密码时，在工控机上删除 hmi.json 里的 password 字段，然后重启 core。</p>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { setHmiPassword } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'

const hmi = useHmiStore()
const oldPassword = ref('')
const nextPassword = ref('')
const again = ref('')

async function save() {
  if (!/^\d{4,12}$/.test(nextPassword.value)) {
    ElMessage.warning('新密码需要 4 到 12 位数字')
    return
  }
  if (nextPassword.value !== again.value) {
    ElMessage.warning('两次输入不一致')
    return
  }
  try {
    await setHmiPassword(oldPassword.value, nextPassword.value)
    await hmi.loadSettings()
    oldPassword.value = ''
    nextPassword.value = ''
    again.value = ''
    ElMessage.success('密码已更新')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '保存失败')
  }
}

async function clearPassword() {
  try {
    await setHmiPassword(oldPassword.value, '')
    await hmi.loadSettings()
    hmi.unlockToken = ''
    ElMessage.success('密码已清除')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '清除失败')
  }
}
</script>

<style scoped>
.panel { display: flex; flex-direction: column; gap: 12px; max-width: 420px; }
input { min-height: 64px; font-size: 18px; border-radius: 12px; border: 1px solid var(--hmi-line); padding: 0 12px; }
.hint { color: var(--hmi-muted); }
</style>
