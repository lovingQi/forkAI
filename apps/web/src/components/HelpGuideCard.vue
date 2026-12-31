<template>
  <Teleport to="body">
    <section
      v-if="visible"
      data-testid="help-guide-card"
      class="help-card"
      role="dialog"
      aria-label="叉车使用操作引导卡"
    >
      <header class="hc-head">
        <div class="hc-title-wrap">
          <span class="hc-badge">{{ showCatalog ? '功能手册' : '操作引导' }}</span>
          <h3 class="hc-title">
            {{ showCatalog ? '系统全功能语音引导' : guide?.title || '使用帮助' }}
          </h3>
        </div>
        <div class="hc-head-actions">
          <button
            v-if="!showCatalog"
            type="button"
            class="hc-link-btn"
            data-testid="help-guide-all-topics"
            @click="openCatalog"
          >
            全部主题
          </button>
          <button
            v-else-if="guide"
            type="button"
            class="hc-link-btn"
            @click="session.helpCatalogOpen = false"
          >
            返回当前引导
          </button>
          <button
            type="button"
            class="hc-close"
            data-testid="help-guide-close"
            aria-label="关闭操作引导卡"
            @click="closeAll"
          >
            ✕
          </button>
        </div>
      </header>

      <!-- 全功能主题目录 -->
      <div v-if="showCatalog" class="hc-body hc-catalog">
        <p class="hc-sub">点击任一主题，车端将播报口语要点并展开分步指引（只读安全，不触发运动）：</p>
        <div v-if="loadingCatalog" class="hc-loading">加载主题目录中…</div>
        <div v-else class="hc-topic-grid">
          <button
            v-for="item in session.helpCatalog"
            :key="item.id"
            type="button"
            class="hc-topic-btn"
            :disabled="busy"
            @click="ask(item.prompt)"
          >
            <span class="hc-topic-name">{{ item.title }}</span>
            <span class="hc-topic-desc">{{ item.summary }}</span>
          </button>
        </div>
      </div>

      <!-- 单个主题操作引导详卡 -->
      <div v-else-if="guide" class="hc-body">
        <div v-if="guide.liveTip" class="hc-live-tip" data-testid="help-guide-live-tip">
          <span class="hc-tip-dot" />
          <span>{{ guide.liveTip }}</span>
        </div>

        <ol class="hc-steps" data-testid="help-guide-steps">
          <li v-for="(step, idx) in guide.steps" :key="idx" class="hc-step">
            {{ step }}
          </li>
        </ol>

        <div v-if="guide.safeExamples.length" class="hc-section">
          <div class="hc-sec-label">一键试问（只读查询，零运动风险）</div>
          <div class="hc-chips">
            <button
              v-for="ex in guide.safeExamples"
              :key="ex"
              type="button"
              class="hc-chip primary"
              data-testid="help-guide-safe-chip"
              :disabled="busy"
              @click="ask(ex)"
            >
              {{ ex }}
            </button>
          </div>
        </div>

        <div v-if="guide.voiceExamples.length" class="hc-section">
          <div class="hc-sec-label">常用语音口令参考（请确认安全后口述）</div>
          <div class="hc-chips">
            <span v-for="ex in guide.voiceExamples" :key="ex" class="hc-ref-tag">
              「{{ ex }}」
            </span>
          </div>
        </div>

        <div v-if="guide.relatedTopics.length" class="hc-section">
          <div class="hc-sec-label">继续了解</div>
          <div class="hc-chips">
            <button
              v-for="rel in guide.relatedTopics"
              :key="rel.id"
              type="button"
              class="hc-chip ghost"
              :disabled="busy"
              @click="ask(rel.prompt)"
            >
              {{ rel.label }}
            </button>
          </div>
        </div>
      </div>
    </section>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const busy = ref(false)
const loadingCatalog = ref(false)

const guide = computed(() => session.activeHelpGuide)
const showCatalog = computed(() => session.helpCatalogOpen)
const visible = computed(() => Boolean(guide.value || showCatalog.value))

async function openCatalog() {
  session.helpCatalogOpen = true
  if (session.helpCatalog.length === 0) {
    loadingCatalog.value = true
    try {
      await session.loadHelpCatalog()
    } finally {
      loadingCatalog.value = false
    }
  }
}

watch(
  () => session.helpCatalogOpen,
  (open) => {
    if (open && session.helpCatalog.length === 0) {
      void openCatalog()
    }
  }
)

function closeAll() {
  session.dismissHelpGuide()
}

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
.help-card {
  position: fixed;
  right: 20px;
  bottom: 132px;
  z-index: 60;
  width: min(460px, calc(100vw - 28px));
  max-height: min(68vh, 560px);
  display: flex;
  flex-direction: column;
  border-radius: 14px;
  background: var(--hud-panel, rgba(15, 23, 42, 0.94));
  border: 1px solid var(--hud-accent, rgba(56, 189, 248, 0.5));
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.38);
  color: var(--hud-text, #f8fafc);
  backdrop-filter: blur(14px);
  overflow: hidden;
}

.hc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--hud-border, rgba(148, 163, 184, 0.22));
  background: rgba(148, 163, 184, 0.08);
}

.hc-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.hc-badge {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  background: var(--hud-accent-soft, rgba(56, 189, 248, 0.18));
  color: var(--hud-accent, #38bdf8);
  border: 1px solid var(--hud-accent, rgba(56, 189, 248, 0.4));
}

.hc-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.hc-head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.hc-link-btn {
  border: 1px solid var(--hud-border, rgba(148, 163, 184, 0.3));
  background: transparent;
  color: var(--hud-accent, #38bdf8);
  border-radius: 6px;
  padding: 3px 9px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.hc-link-btn:hover {
  background: var(--hud-accent-soft, rgba(56, 189, 248, 0.14));
}

.hc-close {
  border: none;
  background: transparent;
  color: var(--hud-muted, #94a3b8);
  font-size: 16px;
  line-height: 1;
  padding: 4px 6px;
  border-radius: 6px;
  cursor: pointer;
}

.hc-close:hover {
  color: var(--hud-text, #f8fafc);
  background: rgba(148, 163, 184, 0.16);
}

.hc-body {
  padding: 12px 14px 14px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.hc-live-tip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: rgba(245, 158, 11, 0.14);
  border: 1px solid rgba(245, 158, 11, 0.45);
  color: var(--hud-warn, #fbbf24);
  font-size: 12.5px;
  font-weight: 600;
}

.hc-tip-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f59e0b;
  flex-shrink: 0;
}

.hc-steps {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.hc-step {
  font-size: 13px;
  line-height: 1.55;
  padding: 7px 10px;
  border-radius: 8px;
  background: rgba(148, 163, 184, 0.08);
  border: 1px solid var(--hud-border, rgba(148, 163, 184, 0.16));
}

.hc-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.hc-sec-label {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--hud-muted, #94a3b8);
}

.hc-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.hc-chip {
  border-radius: 999px;
  padding: 5px 12px;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: transform 120ms ease, opacity 120ms ease;
}

.hc-chip:disabled {
  opacity: 0.55;
  cursor: wait;
}

.hc-chip.primary {
  border: 1px solid var(--hud-accent, rgba(56, 189, 248, 0.55));
  background: var(--hud-accent-soft, rgba(56, 189, 248, 0.16));
  color: var(--hud-accent, #38bdf8);
}

.hc-chip.primary:hover:not(:disabled) {
  transform: translateY(-1px);
}

.hc-chip.ghost {
  border: 1px solid var(--hud-border, rgba(148, 163, 184, 0.28));
  background: rgba(148, 163, 184, 0.08);
  color: var(--hud-text, #e2e8f0);
}

.hc-ref-tag {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 6px;
  font-size: 12px;
  color: var(--hud-muted, #cbd5e1);
  background: rgba(148, 163, 184, 0.1);
  border: 1px dashed var(--hud-border, rgba(148, 163, 184, 0.28));
}

.hc-sub {
  margin: 0;
  font-size: 12.5px;
  color: var(--hud-muted, #94a3b8);
}

.hc-loading {
  padding: 16px;
  text-align: center;
  font-size: 13px;
  color: var(--hud-muted, #94a3b8);
}

.hc-topic-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.hc-topic-btn {
  text-align: left;
  padding: 9px 10px;
  border-radius: 9px;
  border: 1px solid var(--hud-border, rgba(148, 163, 184, 0.24));
  background: rgba(148, 163, 184, 0.08);
  color: var(--hud-text, #f8fafc);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.hc-topic-btn:hover:not(:disabled) {
  border-color: var(--hud-accent, #38bdf8);
  background: var(--hud-accent-soft, rgba(56, 189, 248, 0.12));
}

.hc-topic-name {
  font-size: 13px;
  font-weight: 700;
}

.hc-topic-desc {
  font-size: 11.5px;
  line-height: 1.4;
  color: var(--hud-muted, #94a3b8);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

@media (max-width: 767px) {
  .help-card {
    right: 10px;
    left: 10px;
    bottom: 96px;
    width: auto;
    max-height: 62vh;
  }

  .hc-topic-grid {
    grid-template-columns: 1fr;
  }
}
</style>
