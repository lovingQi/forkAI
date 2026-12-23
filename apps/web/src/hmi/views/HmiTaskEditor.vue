<template>
  <div class="hmi-flow-page" data-testid="hmi-task-editor">
    <FlowWorkspace ref="workspaceRef" variant="hmi" :initial-flow-id="initialFlowId" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { onBeforeRouteLeave, useRoute } from 'vue-router'
import FlowWorkspace from '@/components/flow/FlowWorkspace.vue'

const route = useRoute()
const workspaceRef = ref<InstanceType<typeof FlowWorkspace> | null>(null)
const initialFlowId = computed(() => String(route.params.id || ''))

onBeforeRouteLeave(async () => {
  if (!workspaceRef.value) return true
  return await workspaceRef.value.confirmDiscardIfDirty()
})
</script>

<style scoped>
.hmi-flow-page {
  height: 100%;
  min-height: 0;
  overflow: hidden;
}
</style>
