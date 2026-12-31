<template>
  <div class="home forkai-mapping-home">
    <div class="tabs">
      <button type="button" :class="{ on: dimension === '2d' }" @click="dimension = '2d'">2D</button>
      <button type="button" :class="{ on: dimension === '3d' }" @click="dimension = '3d'">3D</button>
    </div>
    <div class="grid">
      <button
        v-for="item in entries"
        :key="item.id"
        type="button"
        class="card"
        :disabled="item.id !== 'online' || !item.enabled"
        @click="item.id === 'online' && item.enabled && emit('enter', { id: item.id, dimension })"
      >
        <strong>{{ item.title }}</strong>
        <span>{{ item.enabled ? item.group : '页面未完成' }}</span>
      </button>
    </div>
    <div class="list-head">
      <h2>已保存的地图</h2>
      <button type="button" data-testid="import-map-zip" @click="triggerImport">导入工程 ZIP</button>
      <input ref="fileInput" type="file" accept=".zip,application/zip" class="sr-only" @change="onFilePicked" />
    </div>
    <p v-if="!maps.length" class="empty">还没有地图</p>
    <ul>
      <li v-for="map in maps" :key="map.projectId">
        <span>{{ map.name }}</span>
        <span class="meta">{{ map.dimension === '3d' ? '3D' : '2D' }}</span>
        <span v-if="map.hasEngineState === false" class="meta">运行图</span>
        <span class="meta">{{ map.createdAt || '' }}</span>
        <button type="button" data-testid="edit-map" @click="emit('edit', map)">编辑</button>
        <button
          v-if="showPublish && (map.dimension !== '3d' || map.schemaVersion === 2)"
          type="button"
          data-testid="publish-map"
          @click="emit('publish', map)"
        >发布到车端</button>
        <button
          v-if="map.schemaVersion === 2"
          type="button"
          data-testid="export-runtime-map"
          @click="emit('export-runtime', map)"
        >导出运行图</button>
        <button
          v-if="map.hasEngineState !== false"
          type="button"
          data-testid="export-full-map"
          @click="emit('export', map)"
        >导出 ZIP</button>
        <button type="button" @click="emit('remove', map)">删除</button>
      </li>
    </ul>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

const props = defineProps<{ capabilities: any; maps: { projectId: string; name: string; createdAt: string; dimension?: string; schemaVersion?: number; hasEngineState?: boolean }[]; showPublish?: boolean; canWrite?: boolean }>()
const emit = defineEmits<{ enter: [payload: { id: string; dimension: '2d' | '3d' }]; edit: [map: any]; publish: [map: any]; export: [map: any]; 'export-runtime': [map: any]; import: [file: File]; 'import-denied': []; remove: [map: any] }>()
const fileInput = ref<HTMLInputElement | null>(null)
function triggerImport() {
  if (props.canWrite === false) {
    emit('import-denied')
    return
  }
  fileInput.value?.click()
}
function onFilePicked(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) emit('import', file)
}
const dimension = ref<'2d' | '3d'>('2d')
const entries = computed(() => {
  const cap = props.capabilities?.[dimension.value] || {}
  return [
    { id: 'offline', title: '离线建图', group: '新建', enabled: false },
    { id: 'online', title: '在线建图', group: '新建', enabled: !!cap.online },
    { id: 'extend', title: '扩建', group: '增量', enabled: false },
    { id: 'patch', title: '更新局部', group: '增量', enabled: false }
  ]
})
const maps = computed(() => props.maps || [])
</script>

<style scoped>
.home { padding: 16px; overflow: auto; height: 100%; }
.tabs { display: flex; gap: 8px; margin-bottom: 16px; }
.tabs button, .card, li button {
  border: 1px solid var(--hud-line, var(--hmi-line, rgba(182, 255, 59, 0.22)));
  border-radius: var(--hud-radius-sm, 6px);
  background: var(--hud-surface-2, var(--hmi-surface-2, #101712));
  color: var(--hud-text, var(--hmi-text, #e8f5e1));
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}
.tabs button { width: 64px; height: 36px; font-weight: 600; }
.tabs button:hover:not(.on), .card:hover:not(:disabled), li button:hover, .list-head button:hover {
  border-color: var(--hud-line-strong);
  background: var(--hud-surface-hover);
}
.tabs button.on {
  border-color: var(--hud-accent);
  background: var(--hud-accent-soft);
  color: var(--hud-accent);
}
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; max-width: 1000px; }
.card { min-height: 96px; text-align: left; padding: 14px 16px; display: flex; flex-direction: column; gap: 8px; font-weight: 600; }
.card:disabled { opacity: 0.48; cursor: not-allowed; }
.card span, .meta, .empty { color: var(--hud-muted, #7f8f84); font-size: 12px; font-weight: 400; }
ul { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }
li { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
li span:first-child { flex: 1; }
h2 { font-size: 16px; margin: 24px 0 8px; }
.list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 24px 0 8px; }
.list-head h2 { margin: 0; }
.list-head button {
  border: 1px solid var(--hud-line, var(--hmi-line, rgba(182, 255, 59, 0.22)));
  border-radius: var(--hud-radius-sm, 6px);
  background: var(--hud-surface-2, var(--hmi-surface-2, #101712));
  color: var(--hud-text, var(--hmi-text, #e8f5e1));
  padding: 6px 12px;
  cursor: pointer;
}
.sr-only { display: none; }

/* 车载屏座舱主题适配 */
</style>

<style>
html[data-hmi-theme] .forkai-mapping-home {
  padding: 20px;
  background: var(--hmi-canvas);
  color: var(--hmi-text);
}
html[data-hmi-theme] .forkai-mapping-home .tabs {
  gap: 10px;
  margin-bottom: 18px;
}
html[data-hmi-theme] .forkai-mapping-home .tabs button,
html[data-hmi-theme] .forkai-mapping-home .card,
html[data-hmi-theme] .forkai-mapping-home .list-head button,
html[data-hmi-theme] .forkai-mapping-home li button {
  border: 1px solid var(--hmi-line);
  border-radius: 16px;
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  cursor: pointer;
}
html[data-hmi-theme] .forkai-mapping-home .list-head button {
  min-height: 52px;
  padding: 0 18px;
  font-size: 16px;
  font-weight: 700;
}
html[data-hmi-theme] .forkai-mapping-home .tabs button {
  width: 96px;
  height: 56px;
  font-size: 18px;
  font-weight: 700;
}
html[data-hmi-theme] .forkai-mapping-home .tabs button.on {
  background: linear-gradient(135deg, var(--hmi-accent) 0%, var(--hmi-accent-2) 100%);
  border-color: transparent;
  color: var(--hmi-accent-text);
}
html[data-hmi-theme] .forkai-mapping-home .card {
  min-height: 112px;
  padding: 20px;
  font-size: 20px;
}
html[data-hmi-theme] .forkai-mapping-home .card span,
html[data-hmi-theme] .forkai-mapping-home .meta,
html[data-hmi-theme] .forkai-mapping-home .empty {
  color: var(--hmi-muted);
  font-size: 15px;
}
html[data-hmi-theme] .forkai-mapping-home h2 {
  font-size: 20px;
  font-weight: 800;
  margin: 26px 0 12px;
}
html[data-hmi-theme] .forkai-mapping-home li {
  padding: 14px 18px;
  border-radius: 18px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
  gap: 12px;
}
html[data-hmi-theme] .forkai-mapping-home li span:first-child {
  font-size: 19px;
  font-weight: 700;
}
html[data-hmi-theme] .forkai-mapping-home li button {
  min-height: 52px;
  padding: 0 18px;
  font-size: 16px;
  font-weight: 700;
}
</style>
