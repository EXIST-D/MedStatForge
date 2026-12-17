<script setup lang="ts">
import { computed } from 'vue'
import type { Resource } from '@/types/workspace'
import AppIcon from '@/components/AppIcon.vue'
const props = defineProps<{ resource: Resource }>()
const emit = defineEmits<{ inspect: [resource: Resource]; remove: [resource: Resource] }>()
const type = computed(() =>
  props.resource.mime_type?.includes('pdf')
    ? 'PDF'
    : props.resource.mime_type?.includes('word')
      ? 'Word'
      : props.resource.mime_type?.includes('sheet')
        ? 'Excel'
        : props.resource.name.match(/\.([a-z0-9]{1,6})$/i)?.[1]?.toUpperCase() || '文档',
)
const indexed = computed(() => props.resource.index_status === 'indexed')
const failed = computed(() => props.resource.parse_status === 'failed')
const chunks = computed(() => props.resource.chunk_counts?.l3 || 0)
</script>

<template>
  <article class="document-row">
    <button type="button" class="document-info" @click="emit('inspect', resource)">
      <span :class="['document-icon', type.toLowerCase()]"><AppIcon name="document" :size="21" /></span>
      <span class="document-details"
        ><strong>{{ resource.name }}</strong
        ><small
          >{{ type }} · {{ resource.page_count ? resource.page_count + (['XML', 'NXML'].includes(type) ? ' 节 · ' : ' 页 · ') : ''
          }}{{ chunks.toLocaleString() }} 个片段</small
        ></span
      >
      <span class="document-status" :class="{ success: indexed, error: failed }"
        ><AppIcon :name="indexed ? 'success' : failed ? 'failure' : 'pending'" :size="15" />{{
          indexed ? '可检索' : failed ? '解析失败' : resource.index_status === 'retrying' ? '索引重试中' : '待索引'
        }}</span
      >
    </button>
    <button
      type="button"
      class="document-trash"
      :aria-label="'移入回收站 ' + resource.name"
      title="移入回收站"
      @click="emit('remove', resource)"
    >
      <AppIcon name="delete" :size="16" />
    </button>
  </article>
</template>
