<script setup lang="ts">
import { computed } from 'vue'
import type { Resource } from '@/types/workspace'
const props = defineProps<{ resource: Resource }>()
const emit = defineEmits<{ inspect: [resource: Resource] }>()
const type = computed(() => props.resource.mime_type?.includes('pdf') ? 'PDF' : props.resource.mime_type?.includes('word') ? 'Word' : props.resource.mime_type?.includes('sheet') ? 'Excel' : props.resource.name.split('.').at(-1)?.toUpperCase() || 'DOC')
const chunks = computed(() => (props.resource.chunk_counts?.l1 || 0) + (props.resource.chunk_counts?.l2 || 0) + (props.resource.chunk_counts?.l3 || 0))
</script>
<template><article class="document-item"><button type="button" class="document-row" @click="emit('inspect', resource)"><span :class="['document-icon', type.toLowerCase()]">{{ type }}</span><span class="document-details"><strong>{{ resource.name }}</strong><small>{{ type }} · {{ resource.index_status === 'indexed' ? '已建立混合索引' : '等待索引' }}</small></span><span class="document-chunks">{{ chunks.toLocaleString() }}</span><span class="document-status"><i>●</i>{{ resource.index_status === 'indexed' ? '可检索' : '处理中' }}</span><b>›</b></button></article></template>
