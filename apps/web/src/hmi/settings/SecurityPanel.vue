<template>
  <div class="panel">
    <div class="status-banner hmi-card">
      <span class="ico" :class="hmi.settings.hasPassword ? 'ok' : 'muted'">
        <HmiIcon :name="hmi.settings.hasPassword ? 'lock' : 'unlock'" :size="26" />
      </span>
      <div>
        <strong>{{ hmi.settings.hasPassword ? '已开启车载屏密码保护' : '当前未设置密码' }}</strong>
        <p>{{ hmi.settings.hasPassword ? '修改或清除密码需验证当前密码' : '设置 4 到 12 位数字密码后，进入设置与编辑任务前需解锁' }}</p>
      </div>
    </div>

    <div class="form-card hmi-panel">
      <input
        v-if="hmi.settings.hasPassword"
        v-model="oldPassword"
        type="password"
        inputmode="numeric"
        class="sec-input"
        placeholder="当前密码"
      />
      <input
        v-model="nextPassword"
        type="password"
        inputmode="numeric"
        class="sec-input"
        placeholder="新密码，4 到 12 位数字"
      />
      <input
        v-model="again"
        type="password"
        inputmode="numeric"
        class="sec-input"
        placeholder="再输入一次"
      />
      <div class="ops">
        <button type="button" class="hmi-btn primary" @click="save">
          <HmiIcon name="save" :size="20" />
          <span>保存密码</span>
        </button>
        <button v-if="hmi.settings.hasPassword" type="button" class="hmi-btn soft-danger" @click="clearPassword">
          <HmiIcon name="trash" :size="20" />
          <span>清除密码</span>
        </button>
      </div>
    </div>

    <div class="hint-card">
      <HmiIcon name="info" :size="18" />
      <span>忘记密码时，在工控机上删除 <code class="hmi-mono">hmi.json</code> 里的 <code class="hmi-mono">password</code> 字段，然后重启 core。</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { setHmiPassword } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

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
.panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: 680px;
}

.status-banner {
  padding: 18px 20px;
  display: flex;
  align-items: center;
  gap: 16px;
}

.ico {
  width: 54px;
  height: 54px;
  border-radius: 16px;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.ico.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.ico.muted {
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
}

.status-banner strong {
  display: block;
  font-size: 20px;
  font-weight: 800;
  margin-bottom: 3px;
}

.status-banner p {
  margin: 0;
  font-size: 15px;
  color: var(--hmi-muted);
}

.form-card {
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.sec-input {
  min-height: 62px;
  padding: 0 18px;
  border-radius: 14px;
  font-size: 19px;
}

.ops {
  display: flex;
  gap: 12px;
  margin-top: 6px;
}

.ops .hmi-btn {
  flex: 1;
}

.hint-card {
  padding: 14px 18px;
  border-radius: 14px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-muted);
  font-size: 15px;
  display: flex;
  align-items: center;
  gap: 10px;
}
</style>
