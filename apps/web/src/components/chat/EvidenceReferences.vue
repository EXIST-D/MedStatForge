<script setup lang="ts">
const props = defineProps<{ sources?: any[] }>()
const emit = defineEmits<{ open: [resourceId: string] }>()
</script>

<template>
  <div v-if="props.sources?.length" class="message-sources"><span>证据引用</span><button v-for="source in props.sources.slice(0, 4)" :key="source.chunk_id || source.resource_id" type="button" @click="emit('open', source.resource_id)">{{ source.resource_name || source.filename || '知识资源' }}<small v-if="source.citation?.section"> · {{ source.citation.section }}</small></button></div>
</template>
