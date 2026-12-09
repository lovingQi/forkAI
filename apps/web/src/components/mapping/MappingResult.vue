<template>
  <div class="result">
    <h2>{{ name }}</h2>
    <p v-if="dimension === '3d'" class="caption">二维导航投影</p>
    <NavigationMap v-if="dimension === '3d'" :map="navigation" />
    <img v-else-if="src" :src="src" alt="地图预览" />
    <p>{{ createdAt }}</p>
    <p v-if="engineVersion">引擎 {{ engineVersion }}</p>
    <button v-if="dimension === '3d'" type="button" @click="emit('edit')">编辑导航图</button>
    <button v-if="showPublish" type="button" data-testid="result-publish-map" @click="emit('publish')">发布到车端地图</button>
    <button type="button" data-testid="result-export-runtime" @click="emit('export-runtime')">导出运行图</button>
    <button type="button" @click="emit('export')">导出 ZIP</button>
    <button type="button" @click="emit('home')">返回建图首页</button>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { http } from '@/api/http'
import { editorDocument } from '@/api/mapping'
import NavigationMap from '@/components/mapping/NavigationMap.vue'

const props = defineProps<{ projectId: string; name: string; createdAt?: string; engineVersion?: string; showPublish?: boolean; dimension?: string }>()
const emit = defineEmits<{ publish: []; export: []; 'export-runtime': []; home: []; edit: [] }>()
const src = ref('')
const navigation = ref<Record<string, any> | null>(null)

async function loadPreview(projectId: string) {
  if (src.value) URL.revokeObjectURL(src.value)
  src.value = ''
  try {
    const response = await http.get(`/mapping/maps/${projectId}/preview.png`, { responseType: 'blob' })
    src.value = URL.createObjectURL(response.data)
  } catch {
    src.value = ''
  }
}
async function loadNavigation(projectId: string) {
  navigation.value = null
  if (props.dimension !== '3d') return
  try {
    navigation.value = (await editorDocument(projectId)).map
  } catch {
    navigation.value = null
  }
}
watch(() => props.projectId, (projectId) => {
  void loadPreview(projectId)
  void loadNavigation(projectId)
}, { immediate: true })
onBeforeUnmount(() => { if (src.value) URL.revokeObjectURL(src.value) })
</script>

<style scoped>
.result { padding: 16px; display: flex; flex-direction: column; gap: 12px; min-height: 0; height: 100%; }
.caption { margin: 0; color: var(--hud-muted, #7f8f84); }
img { max-width: 100%; background: #101712; }
button { width: fit-content; background: #101712; color: inherit; border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.22)); min-height: 36px; }
</style>
