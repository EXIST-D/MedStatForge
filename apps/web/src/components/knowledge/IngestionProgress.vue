<script setup lang="ts">
import type { IngestionJob } from '@/types/workspace'
defineProps<{ job: IngestionJob | null }>()
</script>

<template>
  <section v-if="job" class="ingestion-progress"><div class="ingestion-head"><div><span class="status-chip" :class="job.status">{{ job.status === 'completed' ? '已完成' : job.status === 'failed' ? '失败' : '处理中' }}</span><strong>{{ job.filename }}</strong></div><small>{{ job.message }}</small></div><ol><li v-for="step in job.steps" :key="step.key" :class="step.status"><span>{{ step.status === 'completed' ? '✓' : step.status === 'failed' ? '!' : step.status === 'running' ? '…' : '○' }}</span><div><strong>{{ step.label }}</strong><small>{{ step.message || '等待此阶段开始' }}</small><i><b :style="{ width: `${step.percent}%` }"></b></i></div></li></ol><p v-if="job.error_message" class="error-text">{{ job.error_message }}</p></section>
</template>
