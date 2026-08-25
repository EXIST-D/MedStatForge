<script setup lang="ts">
import { computed } from 'vue'
import type { Resource } from '@/types/workspace'
import AppIcon from '@/components/AppIcon.vue'
const props = defineProps<{ resource: Resource }>()
const emit = defineEmits<{ inspect: [resource: Resource]; remove: [resource: Resource] }>()
const type = computed(() => props.resource.mime_type?.includes('pdf') ? 'PDF' : props.resource.mime_type?.includes('word') ? 'Word' : props.resource.mime_type?.includes('sheet') ? 'Excel' : props.resource.name.split('.').at(-1)?.toUpperCase() || 'DOC')
const chunks = computed(() => props.resource.chunk_counts?.l3 || 0)
</script>

<template>
  <article class="document-item"><div class="document-row"><button type="button" class="document-info" @click="emit('inspect', resource)"><span :class="['document-icon', type.toLowerCase()]"><AppIcon :name="type === 'PDF' ? 'pdf' : 'document'" :size="18" /><b>{{ type }}</b></span><span class="document-details"><strong class="document-name">{{ resource.name }}</strong><small>{{ type }} · {{ resource.index_status === 'indexed' ? '已建立混合索引' : '等待索引' }}</small></span></button><span class="document-chunks">{{ chunks.toLocaleString() }}</span><span :class="['document-status', { failed: resource.index_status !== 'indexed' }] "><AppIcon :name="resource.index_status === 'indexed' ? 'success' : 'running'" :size="14" />{{ resource.index_status === 'indexed' ? '可检索' : '处理中' }}</span><button type="button" class="document-trash" aria-label="移入回收站" title="移入回收站；可恢复" @click.stop="emit('remove', resource)"><AppIcon name="delete" :size="16" /><em>移入回收站</em></button></div></article>
</template>
