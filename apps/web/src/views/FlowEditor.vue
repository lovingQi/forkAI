<template>
  <FlowWorkspace variant="web" :initial-flow-id="initialFlowId" />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import FlowWorkspace from '@/components/flow/FlowWorkspace.vue'

const route = useRoute()
const initialFlowId = computed(() => (typeof route.query.flowId === 'string' ? route.query.flowId : ''))
</script>
