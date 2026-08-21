<script setup lang="ts">
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import type { Plan } from '@/types/workspace'
import AppIcon from '@/components/AppIcon.vue'
import ResearcherReviewDialog from '@/components/plans/ResearcherReviewDialog.vue'

const workspace = useWorkspaceStore()
const { plans, runs, selected } = storeToRefs(workspace)
const busy = ref('')
const reviewing = ref<Plan | null>(null)
const completedCount = computed(() => runs.value.filter((run) => run.status === 'completed' && run.job_type === 'execute').length)

async function recommend(plan: Plan) {
  try {
    busy.value = plan.id
    await request(`/api/plans/${plan.id}/recommend`, { method: 'POST' })
    await workspace.refreshCurrentProject(); workspace.notice = '已提交数据盘点与方法建议任务。'
  } catch (error) { workspace.notice = error instanceof Error ? error.message : '任务提交失败' }
  finally { busy.value = '' }
}
async function submitConfirmed(plan: Plan) {
  try {
    busy.value = plan.id
    await request(`/api/plans/${plan.id}/runs`, { method: 'POST' })
    reviewing.value = null
    await workspace.refreshCurrentProject()
    workspace.notice = '审阅记录已锁定，统计执行任务已提交 Redis Worker。'
  } catch (error) { workspace.notice = error instanceof Error ? error.message : '无法提交统计执行' }
  finally { busy.value = '' }
}
</script>

<template>
  <section class="content-workspace">
    <header class="view-intro"><div><p class="panel-eyebrow">AUDITABLE WORKER PIPELINE</p><h3>运行与审阅</h3><p>先生成完整研究审阅包，再由研究者确认当前哈希；Agent 与网页均不能绕过该确认门直接执行统计模型。</p></div><button v-if="completedCount" type="button" class="delivery-export-button" @click="workspace.active = 'results'"><AppIcon name="interpretation" :size="17" />查看 {{ completedCount }} 项结果</button></header>
    <section class="run-actions"><article v-for="plan in plans" :key="plan.id"><div><strong>{{ plan.research_question }}</strong><small><AppIcon :name="plan.status === 'confirmed' ? 'success' : 'review'" :size="14" />{{ plan.status === 'confirmed' ? '已锁定确认' : '待研究者审阅' }}</small></div><div class="run-action-buttons"><button type="button" class="secondary" :disabled="!!busy || plan.status === 'confirmed'" @click="recommend(plan)"><AppIcon name="dataExplorer" :size="16" />盘点并建议</button><button type="button" :disabled="!!busy || plan.status === 'confirmed'" @click="reviewing = plan"><AppIcon name="review" :size="16" />{{ plan.status === 'confirmed' ? '已确认' : '打开审阅包' }}</button></div></article><p v-if="!plans.length" class="blank-library"><AppIcon name="plan" :size="20" />先在分析方案页创建并审阅方案。</p></section>
    <section class="run-history"><div class="section-heading"><div><p class="panel-eyebrow">WORKER HISTORY</p><h3>任务与审计状态</h3></div><button v-if="completedCount" type="button" class="secondary" @click="workspace.active = 'results'">结果与交付</button></div><article v-for="run in runs" :key="run.id" class="run-row"><span :class="['run-dot', run.status]"></span><div><strong>{{ run.job_type === 'recommend' ? '方法建议' : '统计执行' }}</strong><p>{{ run.message.length > 180 ? `${run.message.slice(0, 180)}…` : run.message }}</p><small>{{ run.created_at?.replace('T', ' ').slice(0, 16) }} · {{ run.artifacts?.length || 0 }} 个审计产物</small></div><div class="run-row-state"><b>{{ run.status }}</b><button v-if="run.status === 'completed' && run.job_type === 'execute'" type="button" class="text-action" @click="workspace.active = 'results'">查看结果</button></div></article><p v-if="!runs.length" class="blank-library"><AppIcon name="runs" :size="20" />尚未提交运行任务。</p></section>
  </section>
  <ResearcherReviewDialog v-if="reviewing && selected" :project-id="selected.id" :plan="reviewing" @close="reviewing = null" @confirmed="submitConfirmed" />
</template>
