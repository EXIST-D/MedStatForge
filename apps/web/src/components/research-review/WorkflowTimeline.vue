<script setup lang="ts">
import AppIcon from '@/components/AppIcon.vue'
import type { ReviewStage } from '@/types/research-review'

defineProps<{ stages: ReviewStage[] }>()

const stateLabel: Record<ReviewStage['status'], string> = {
  pending: '尚未开始',
  running: '进行中',
  completed: '已完成',
  needs_review: '等待审阅',
  failed: '需要处理',
  cancelled: '已取消',
}
</script>

<template>
  <ol class="workflow-timeline" aria-label="研究工作流阶段">
    <li
      v-for="stage in stages"
      :key="stage.id"
      :class="['workflow-stage', `is-${stage.status}`, { parallel: stage.parallel }]"
    >
      <span class="workflow-connector" aria-hidden="true"></span>
      <div class="workflow-stage-button">
        <span class="workflow-stage-icon"><AppIcon :name="stage.icon" :size="18" /></span>
        <span class="workflow-stage-copy"
          ><strong>{{ stage.title }}</strong
          ><small>{{ stage.detail || stage.description }}</small></span
        >
        <span class="workflow-stage-meta"
          ><em>{{ stateLabel[stage.status] }}</em
          ><small v-if="stage.elapsedMs">{{ (stage.elapsedMs / 1000).toFixed(1) }}s</small></span
        >
      </div>
    </li>
  </ol>
</template>
