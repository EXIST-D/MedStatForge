<script setup lang="ts">
import { computed, onMounted, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import { useKnowledgeStore } from '@/stores/knowledge'
import { request } from '@/utils/api'
import AppSidebar from '@/components/AppSidebar.vue'
import ResearchChat from '@/components/chat/ResearchChat.vue'
import KnowledgeLibrary from '@/components/knowledge/KnowledgeLibrary.vue'
import DataInventory from '@/components/data/DataInventory.vue'
import AnalysisPlans from '@/components/plans/AnalysisPlans.vue'
import RunHistory from '@/components/runs/RunHistory.vue'
import ResultsDelivery from '@/components/results/ResultsDelivery.vue'
import MemoryLibrary from '@/components/memory/MemoryLibrary.vue'
import TrashCenter from '@/components/trash/TrashCenter.vue'
import ResearchReviewDock from '@/components/research-review/ResearchReviewDock.vue'
import AppIcon from '@/components/AppIcon.vue'

const workspace = useWorkspaceStore(); const chat = useChatStore(); const knowledge = useKnowledgeStore()
const { active, selected, notice, theme, latestRun, historyOpen } = storeToRefs(workspace)
const title = computed(() => ({ assistant: '研究对话', knowledge: '知识库', data: '数据盘点', plan: '分析方案', runs: '运行与审阅', results: '结果与交付', memory: '记忆库', trash: '回收站' }[active.value]))
const status = computed(() => latestRun.value?.status === 'running' ? '统计任务运行中' : '研究助手在线')
function openKnowledge(resourceId: string) { knowledge.focusedResourceId = resourceId; active.value = 'knowledge' }
async function createPlan(question: string) { if (!selected.value || question.trim().length < 5) { workspace.notice = '请先补充至少 5 个字符的研究问题。'; return }; try { await request(`/api/projects/${selected.value.id}/plans`, { method: 'POST', body: JSON.stringify({ research_question: question.trim(), dataset_id: workspace.datasets[0]?.id || null }) }); await workspace.refreshCurrentProject(); active.value = 'plan'; workspace.notice = '已从研究助手创建可审阅方案草案。' } catch (error) { workspace.notice = error instanceof Error ? error.message : '创建方案草案失败。' } }
watch(theme, (value) => { document.documentElement.dataset.theme = value; document.documentElement.style.colorScheme = value }, { immediate: true })
onMounted(async () => { try { await workspace.loadProjects(); if (workspace.selected) await chat.loadSessions(workspace.selected.id) } catch (error) { workspace.notice = error instanceof Error ? error.message : '无法连接 MedStatForge API' } })
</script>

<template>
  <div class="app-page"><div class="aurora-orb aurora-orb-one"></div><div class="aurora-orb aurora-orb-two"></div><main class="app-wrapper"><AppSidebar /><section class="main-content"><p v-if="notice" class="notice"><AppIcon name="success" :size="17" />{{ notice }}<button type="button" aria-label="关闭提示" @click="notice = ''"><AppIcon name="close" :size="16" /></button></p><section v-if="!selected" class="empty-state"><div class="empty-emblem"><AppIcon name="workflow" :size="27" /></div><span class="panel-eyebrow">PRIVATE BY DESIGN</span><h3>开始一个可复现的医学研究</h3><p>创建研究项目后，知识资源、数据、会话与统计产物都会保持项目私有。</p></section><ResearchChat v-else-if="active === 'assistant'" @open-knowledge="openKnowledge" @create-plan="createPlan" /><section v-else class="main-pane"><header v-if="active !== 'knowledge'" class="topbar"><div><p class="panel-eyebrow">MEDSTATFORGE WORKBENCH</p><h2>{{ selected?.name || title }}</h2><p class="topbar-status"><span></span>{{ status }} · {{ title }}</p></div><div class="topbar-actions"><button type="button" title="研究助手" aria-label="研究助手" @click="active = 'assistant'"><AppIcon name="assistant" :size="18" /></button><button type="button" title="运行记录" aria-label="运行记录" @click="active = 'runs'"><AppIcon name="runs" :size="18" /></button><button type="button" title="历史会话" aria-label="历史会话" @click="historyOpen = true"><AppIcon name="history" :size="18" /></button></div></header><KnowledgeLibrary v-if="active === 'knowledge'" /><DataInventory v-else-if="active === 'data'" /><AnalysisPlans v-else-if="active === 'plan'" /><RunHistory v-else-if="active === 'runs'" /><ResultsDelivery v-else-if="active === 'results'" /><MemoryLibrary v-else-if="active === 'memory'" /><TrashCenter v-else-if="active === 'trash'" /></section></section><ResearchReviewDock v-if="selected" @open-source="openKnowledge" /></main></div>
</template>
