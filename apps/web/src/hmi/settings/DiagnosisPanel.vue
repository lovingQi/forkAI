<template>
  <div class="panel">
    <div class="cards">
      <div class="card hmi-card">
        <span class="lbl">核心自检</span>
        <div class="chips">
          <span class="chip" :class="check.core?.ok ? 'ok' : 'danger'">core {{ check.core?.ok ? '正常' : '失败' }}</span>
          <span class="chip" :class="check.jarvis?.ok ? 'ok' : 'danger'">车端 {{ check.jarvis?.ok ? '正常' : '失败' }}</span>
          <span v-if="check.rosbridge?.detail" class="chip muted">{{ check.rosbridge.detail }}</span>
        </div>
      </div>

      <div class="card hmi-card">
        <span class="lbl">实时车况</span>
        <p class="val hmi-num">
          {{ robot.connected ? '在线' : '离线' }} · 电量 {{ robot.battery }}% · 告警 {{ robot.alarm }} · 叉高 {{ robot.forkInfo?.fork_height ?? '-' }}
        </p>
      </div>

      <div class="card hmi-card">
        <span class="lbl">建图服务</span>
        <p class="val">{{ mapping }}</p>
      </div>

      <div class="card hmi-card">
        <span class="lbl">语音模型</span>
        <p class="val">{{ models }}</p>
      </div>
    </div>

    <section class="log-box hmi-panel">
      <div class="log-head">
        <h3>最近事件（只读）</h3>
        <span class="hmi-num">{{ recent.length }} 条</span>
      </div>
      <ul v-if="recent.length" class="log-list hmi-mono">
        <li v-for="entry in recent" :key="entry.id">
          <span class="cat" :class="entry.cat === 'GUARD' ? 'warn' : 'accent'">{{ entry.cat }}</span>
          <span class="msg">{{ entry.msg }}</span>
        </li>
      </ul>
      <p v-else class="log-empty">暂无门控或连接异常记录</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { getSelfCheck, type SelfCheck } from '@/api/console'
import { getVoiceProviders } from '@/api/http'
import { mappingStatus } from '@/api/mapping'
import { useRobotStore } from '@/stores/robot'
import { useTraceStore } from '@/stores/trace'

const robot = useRobotStore()
const trace = useTraceStore()
const check = ref<Partial<SelfCheck>>({})
const mapping = ref('读取中')
const models = ref('-')
const recent = computed(() => trace.entries.filter((entry) => entry.cat === 'GUARD' || entry.cat === 'LINK').slice(-50).reverse())

onMounted(async () => {
  try {
    check.value = await getSelfCheck()
  } catch {
    check.value = {}
  }
  try {
    const status = await mappingStatus()
    mapping.value = status.activeTaskId ? `建图中 ${status.activeTaskId}` : '空闲'
  } catch {
    mapping.value = '不可用'
  }
  try {
    const providers = await getVoiceProviders()
    models.value = `识别 ${providers.asr?.selected || '-'} · 合成 ${providers.tts?.selected || '-'} · 理解 ${providers.llm?.selected || '-'}`
  } catch {
    models.value = '读取失败'
  }
})
</script>

<style scoped>
.panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.cards {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.card {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.lbl {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.val {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  line-height: 1.45;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.chip {
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
}

.chip.ok { background: var(--hmi-ok-soft); color: var(--hmi-ok); }
.chip.danger { background: var(--hmi-danger-soft); color: var(--hmi-danger); }
.chip.muted { background: var(--hmi-surface-inset); color: var(--hmi-muted); }

.log-box {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.log-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--hmi-muted);
  font-size: 14px;
  font-weight: 700;
}

.log-head h3 {
  margin: 0;
  font-size: 18px;
  color: var(--hmi-text);
}

.log-list {
  list-style: none;
  margin: 0;
  padding: 12px;
  border-radius: 14px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  max-height: 240px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 14px;
}

.log-list li {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.cat {
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 800;
  flex-shrink: 0;
}

.cat.warn { background: var(--hmi-warn-soft); color: var(--hmi-warn); }
.cat.accent { background: var(--hmi-accent-soft); color: var(--hmi-accent); }

.msg {
  color: var(--hmi-text-2);
  word-break: break-all;
}

.log-empty {
  margin: 0;
  padding: 20px;
  text-align: center;
  color: var(--hmi-muted);
  border-radius: 14px;
  background: var(--hmi-surface-inset);
}
</style>
