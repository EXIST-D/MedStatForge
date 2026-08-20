<script setup lang="ts">
import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import type { Plan, Run } from '@/types/workspace'
import AppIcon from '@/components/AppIcon.vue'
const workspace = useWorkspaceStore(); const { plans, runs } = storeToRefs(workspace); const busy = ref('')
async function queue(plan: Plan, kind: 'recommend' | 'execute') { try { busy.value = plan.id; if (kind === 'recommend') await request(`/api/plans/${plan.id}/recommend`, { method: 'POST' }); else { await request(`/api/plans/${plan.id}/confirm`, { method: 'POST', body: JSON.stringify({ confirmed_by: 'local-researcher' }) }); await request(`/api/plans/${plan.id}/runs`, { method: 'POST' }) }; await workspace.refreshCurrentProject(); workspace.notice = kind === 'recommend' ? '已提交数据盘点与方法建议任务。' : '方案已确认，执行任务已提交 Redis Worker。' } catch (error) { workspace.notice = error instanceof Error ? error.message : '任务提交失败' } finally { busy.value = '' } }
</script>

<template>
  <section class="content-workspace"><header class="view-intro"><p class="panel-eyebrow">AUDITABLE WORKER PIPELINE</p><h3>运行记录</h3><p>Agent 不可直接执行统计模型；所有任务都经方案确认与 Redis Worker 留下审计产物。</p></header><section class="run-actions"><article v-for="plan in plans" :key="plan.id"><div><strong>{{ plan.research_question }}</strong><small><AppIcon :name="plan.status === 'confirmed' ? 'success' : 'review'" :size="14" />{{ plan.status === 'confirmed' ? '已确认方案' : '待审阅草案' }}</small></div><button type="button" class="secondary" :disabled="!!busy" @click="queue(plan, 'recommend')"><AppIcon name="dataExplorer" :size="16" />盘点并建议</button><button type="button" :disabled="!!busy" @click="queue(plan, 'execute')"><AppIcon name="execution" :size="16" />确认并执行</button></article><p v-if="!plans.length" class="blank-library"><AppIcon name="plan" :size="20" />先在分析方案页创建并审阅方案。</p></section><section class="run-history"><div class="section-heading"><div><p class="panel-eyebrow">WORKER HISTORY</p><h3>任务与审计产物</h3></div></div><article v-for="run in runs" :key="run.id" class="run-row"><span :class="['run-dot', run.status]"></span><div><strong>{{ run.job_type === 'recommend' ? '方法建议' : '统计执行' }}</strong><p>{{ run.message }}</p><small>{{ run.created_at?.replace('T', ' ').slice(0, 16) }} · {{ run.artifacts?.length || 0 }} 个产物</small></div><b>{{ run.status }}</b></article><p v-if="!runs.length" class="blank-library"><AppIcon name="runs" :size="20" />尚未提交运行任务。</p></section></section>
</template>
