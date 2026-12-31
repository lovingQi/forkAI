<template>
  <section
    v-if="guide"
    data-testid="hmi-help-guide-card"
    class="hmi-guide"
    :class="{ inline }"
    role="region"
    aria-label="车载屏操作引导卡"
  >
    <header class="hg-head">
      <div class="hg-title-row">
        <span class="hg-badge">操作引导</span>
        <h3 class="hg-title">{{ guide.title }}</h3>
      </div>
      <button
        type="button"
        class="hg-close"
        data-testid="hmi-help-guide-close"
        aria-label="关闭操作引导"
        @click="session.dismissHelpGuide()"
      >
        <HmiIcon name="close" :size="20" />
      </button>
    </header>

    <div v-if="guide.liveTip" class="hg-tip" data-testid="hmi-help-guide-tip">
      <span>{{ guide.liveTip }}</span>
    </div>

    <ol class="hg-steps">
      <li v-for="(step, idx) in guide.steps" :key="idx" class="hg-step">
        {{ step }}
      </li>
    </ol>

    <div class="hg-footer">
      <div v-if="guide.safeExamples.length" class="hg-group">
        <span class="hg-label">点一下试试（只读安全）</span>
        <div class="hg-chips">
          <button
            v-for="ex in guide.safeExamples"
            :key="ex"
            type="button"
            class="hg-chip primary"
            data-testid="hmi-help-safe-chip"
            :disabled="busy"
            @click="ask(ex)"
          >
            {{ ex }}
          </button>
        </div>
      </div>

      <div v-if="guide.relatedTopics.length" class="hg-group">
        <span class="hg-label">继续了解</span>
        <div class="hg-chips">
          <button
            v-for="rel in guide.relatedTopics"
            :key="rel.id"
            type="button"
            class="hg-chip ghost"
            :disabled="busy"
            @click="ask(rel.prompt)"
          >
            {{ rel.label }}
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useSessionStore } from '@/stores/session'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

withDefaults(defineProps<{ inline?: boolean }>(), { inline: false })

const session = useSessionStore()
const busy = ref(false)
const guide = computed(() => session.activeHelpGuide)

async function ask(prompt: string) {
  if (busy.value || !prompt.trim()) return
  busy.value = true
  try {
    await session.sendText(prompt, 'ptt')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || e?.message || '发送失败')
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.hmi-guide {
  position: fixed;
  left: 50%;
  bottom: 24px;
  transform: translateX(-50%);
  z-index: 44;
  width: min(860px, calc(100vw - 48px));
  max-height: 54vh;
  padding: 20px 24px;
  border-radius: 22px;
  background: rgba(15, 23, 42, 0.94);
  border: 1.5px solid rgba(56, 189, 248, 0.55);
  box-shadow: 0 22px 54px rgba(0, 0, 0, 0.45);
  color: #f8fafc;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow-y: auto;
  text-align: left;
}

.hmi-guide.inline {
  position: static;
  left: auto;
  bottom: auto;
  transform: none;
  z-index: auto;
  width: min(880px, 94%);
  max-height: 40vh;
  box-shadow: 0 12px 32px rgba(2, 6, 23, 0.45);
}

.hg-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.hg-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.hg-badge {
  flex-shrink: 0;
  padding: 4px 12px;
  border-radius: 999px;
  background: rgba(56, 189, 248, 0.2);
  border: 1px solid rgba(56, 189, 248, 0.55);
  color: #7dd3fc;
  font-size: 14px;
  font-weight: 700;
}

.hg-title {
  margin: 0;
  font-size: 21px;
  font-weight: 800;
  color: #f8fafc;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.hg-close {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  border: 1px solid rgba(148, 163, 184, 0.3);
  background: rgba(30, 41, 59, 0.85);
  color: #e2e8f0;
  display: grid;
  place-items: center;
  cursor: pointer;
  flex-shrink: 0;
}

.hg-tip {
  padding: 10px 14px;
  border-radius: 12px;
  background: rgba(245, 158, 11, 0.16);
  border: 1px solid rgba(251, 191, 36, 0.55);
  color: #fde68a;
  font-size: 16px;
  font-weight: 700;
}

.hg-steps {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.hg-step {
  font-size: 17px;
  line-height: 1.5;
  padding: 9px 14px;
  border-radius: 12px;
  background: rgba(30, 41, 59, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.2);
  color: #f1f5f9;
}

.hg-footer {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.hg-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.hg-label {
  font-size: 14px;
  font-weight: 600;
  color: #94a3b8;
}

.hg-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.hg-chip {
  min-height: 42px;
  padding: 8px 16px;
  border-radius: 999px;
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
}

.hg-chip:disabled {
  opacity: 0.55;
  cursor: wait;
}

.hg-chip.primary {
  border: 1px solid rgba(56, 189, 248, 0.6);
  background: rgba(14, 165, 233, 0.22);
  color: #bae6fd;
}

.hg-chip.ghost {
  border: 1px solid rgba(148, 163, 184, 0.35);
  background: rgba(30, 41, 59, 0.85);
  color: #e2e8f0;
}
</style>
