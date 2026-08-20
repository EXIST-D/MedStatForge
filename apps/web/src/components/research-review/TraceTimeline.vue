<script setup lang="ts">
import AppIcon from '@/components/AppIcon.vue'
import type { ReviewTraceItem } from '@/types/research-review'
defineProps<{ trace: ReviewTraceItem[] }>()
function stamp(value?: string) { return value ? new Date(value).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '实时' }
</script>
<template>
  <section v-if="!trace.length" class="review-empty"><AppIcon name="trace" :size="25" /><h3>尚无过程记录</h3><p>任务开始后，这里会保存不含正文和敏感数据的操作时间线。</p></section>
  <ol v-else class="trace-timeline"><li v-for="item in [...trace].reverse()" :key="item.id"><time>{{ stamp(item.occurredAt) }}</time><span class="trace-node"><AppIcon name="trace" :size="14" /></span><div><strong>{{ item.label }}</strong><small>{{ item.type }}<template v-if="item.agentType"> · {{ item.agentType }}</template></small></div></li></ol>
</template>
