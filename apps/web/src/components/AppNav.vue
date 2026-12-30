<template>
  <nav class="app-nav" :class="{ bottom: bottom, compact: compact }" aria-label="页面">
    <a
      v-for="item in items"
      :key="item.to"
      :href="item.to"
      :class="{ on: route.path === item.path, pending: pendingPath === item.path }"
      @click="onNavClick($event, item.path)"
    >
      {{ compact ? item.short : item.label }}
    </a>
  </nav>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()
const bottom = ref(window.innerWidth < 1024)
const compact = ref(window.innerWidth < 768)
const pendingPath = ref('')

const items = [
  { label: '主页', short: '主页', to: '#/', path: '/' },
  { label: '建图', short: '建图', to: '#/mapping', path: '/mapping' },
  { label: '基本控制', short: '控制', to: '#/control', path: '/control' },
  { label: '参数', short: '参数', to: '#/params', path: '/params' },
  { label: '自动标定', short: '标定', to: '#/calibration', path: '/calibration' },
  { label: '问题分析', short: '诊断', to: '#/diagnosis', path: '/diagnosis' },
  { label: '任务流', short: '流程', to: '#/flow', path: '/flow' },
  { label: '任务记录', short: '记录', to: '#/history', path: '/history' }
]

async function onNavClick(ev: MouseEvent, path: string) {
  if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return
  ev.preventDefault()
  if (route.path === path) return
  pendingPath.value = path
  try {
    await router.push(path)
  } catch {
    /* router.onError 已统一处理并提示/刷新恢复 */
  } finally {
    if (pendingPath.value === path) pendingPath.value = ''
  }
}

function onResize() {
  bottom.value = window.innerWidth < 1024
  compact.value = window.innerWidth < 768
}
onMounted(() => window.addEventListener('resize', onResize))
onBeforeUnmount(() => window.removeEventListener('resize', onResize))
</script>

<style scoped>
.app-nav {
  position: relative;
  z-index: 10;
  width: 168px;
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px;
  border-right: 1px solid var(--hud-line, rgba(182, 255, 59, 0.22));
  background: rgba(5, 8, 6, 0.92);
}
.app-nav a {
  color: var(--hud-muted, #7f8f84);
  text-decoration: none;
  font-size: 14px;
  padding: 8px 10px;
  border: 1px solid transparent;
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
}
.app-nav a.on {
  color: var(--hud-accent, #b6ff3b);
  border-color: var(--hud-line-strong, rgba(182, 255, 59, 0.55));
}
.app-nav a.pending {
  color: var(--hud-text, #e8f5e1);
  border-color: var(--hud-line, rgba(182, 255, 59, 0.35));
  opacity: 0.75;
}
.app-nav.bottom {
  width: auto;
  flex-direction: row;
  justify-content: space-around;
  overflow-x: auto;
  border-right: 0;
  border-top: 1px solid var(--hud-line, rgba(182, 255, 59, 0.22));
  padding: 6px 8px max(6px, env(safe-area-inset-bottom, 0px));
  gap: 4px;
}
.app-nav.bottom a {
  white-space: nowrap;
  text-align: center;
  padding: 8px 10px;
}
.app-nav.bottom.compact {
  display: grid;
  grid-template-columns: repeat(8, minmax(0, 1fr));
  overflow-x: hidden;
  padding: 6px 4px max(6px, env(safe-area-inset-bottom, 0px));
}
.app-nav.bottom.compact a {
  font-size: 13px;
  padding: 8px 2px;
  border-radius: 4px;
}
</style>
