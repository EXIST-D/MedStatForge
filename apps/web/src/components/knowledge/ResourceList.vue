<script setup lang="ts">
import { ref, watch } from 'vue'
import { request } from '@/utils/api'
import type { Resource } from '@/types/workspace'
import ImageEvidencePanel from './ImageEvidencePanel.vue'

const props = defineProps<{ resources: Resource[]; focusedId?: string }>()
const opened = ref('')
const chunks = ref<any[]>([])
const loading = ref(false)
const assertions = ref<any[]>([])
const assertionDetails = ref<Record<string, any[]>>({})
const evidenceBusy = ref(false)
const evidenceError = ref('')

async function inspect(resource: Resource) {
  if (opened.value === resource.id) { opened.value = ''; return }
  opened.value = resource.id; loading.value = true; assertions.value = []; assertionDetails.value = {}; evidenceError.value = ''
  try { chunks.value = (await request<{ chunks: any[] }>(`/api/resources/${resource.id}/chunks`)).chunks } finally { loading.value = false }
}
async function loadAssertions(resource: Resource) {
  if (!resource.project_id || evidenceBusy.value) return
  evidenceBusy.value = true; evidenceError.value = ''
  try {
    // This explicit researcher action uses a parse-version cache. Excerpts
    // remain in the resource store and never enter a versioned artifact.
    await request(`/api/resources/${resource.id}/method-profile`, { method: 'POST' })
    assertions.value = (await request<{ assertions: any[] }>(`/api/projects/${resource.project_id}/evidence-assertions?resource_id=${encodeURIComponent(resource.id)}`)).assertions
  } catch (error) { evidenceError.value = error instanceof Error ? error.message : '无法生成断言级证据校验' } finally { evidenceBusy.value = false }
}
async function toggleAssertion(resource: Resource, assertionId: string) {
  if (!resource.project_id) return
  if (assertionDetails.value[assertionId]) {
    const { [assertionId]: _, ...remaining } = assertionDetails.value
    assertionDetails.value = remaining
    return
  }
  try {
    const detail = await request<{ evidence: any[] }>(`/api/projects/${resource.project_id}/evidence-assertions/${assertionId}`)
    assertionDetails.value = { ...assertionDetails.value, [assertionId]: detail.evidence }
  } catch (error) { evidenceError.value = error instanceof Error ? error.message : '无法读取证据片段' }
}
watch(() => props.focusedId, (id) => { const item = props.resources.find((resource) => resource.id === id); if (item) void inspect(item) }, { immediate: true })
</script>

<template>
  <section class="resource-list">
    <div class="section-heading"><div><p class="panel-eyebrow">PROJECT KNOWLEDGE</p><h3>已入库资源</h3></div><span>{{ resources.length }} 份</span></div>
    <div v-if="!resources.length" class="blank-library">还没有知识资源。上传文献、代码或量表说明后，可在研究对话中被检索和引用。</div>
    <article v-for="resource in resources" :key="resource.id" :class="['resource-row', { focused: resource.id === focusedId }]">
      <button type="button" class="resource-main" @click="inspect(resource)"><span class="file-type">{{ resource.resource_type === 'paper' ? 'PDF' : 'DOC' }}</span><span><strong>{{ resource.name }}</strong><small>{{ resource.page_count || 0 }} 页 · L1 {{ resource.chunk_counts?.l1 || 0 }} / L2 {{ resource.chunk_counts?.l2 || 0 }} / L3 {{ resource.chunk_counts?.l3 || 0 }}</small></span><em>{{ resource.index_status === 'indexed' ? 'Hybrid 已索引' : '等待索引' }}</em><b>{{ opened === resource.id ? '⌃' : '⌄' }}</b></button>
      <div v-if="opened === resource.id" class="chunk-preview">
        <p v-if="loading">正在读取可引用的分层块…</p>
        <article v-for="chunk in chunks.filter((item) => item.chunk_level === 3).slice(0, 4)" :key="chunk.id"><span>页 {{ chunk.page_number || '—' }} · {{ chunk.section }}</span><p>{{ chunk.text }}</p></article>
        <p v-if="!loading && !chunks.length">此资源暂无可展示文本块。</p>
        <section class="resource-quality"><div><strong>解析版本与方法证据</strong><small>质量 {{ Math.round(resource.parse_quality?.mean_quality_score || 0) }} · {{ resource.parse_quality?.ocr_status || '原生文本' }}<template v-if="resource.parse_quality?.ocr_required_pages?.length"> · {{ resource.parse_quality.ocr_required_pages.length }} 页待 OCR 复核</template></small></div><button type="button" :disabled="evidenceBusy" @click="loadAssertions(resource)">{{ evidenceBusy ? '正在校验…' : '生成 / 刷新断言证据' }}</button></section>
        <p v-if="evidenceError" class="evidence-error">{{ evidenceError }}</p>
        <ImageEvidencePanel :resource="resource" />
        <section v-if="assertions.length" class="assertion-list"><article v-for="assertion in assertions" :key="assertion.assertion_id" :class="['assertion-row', assertion.status]"><button type="button" @click="toggleAssertion(resource, assertion.assertion_id)"><span :class="['assertion-status', assertion.status]">{{ ({ supported: '已支持', contradicted: '有冲突', insufficient: '证据不足', unknown: '未知' } as Record<string, string>)[assertion.status] || assertion.status }}</span><strong>{{ assertion.statement }}</strong><small>{{ assertion.evidence_links?.length || 0 }} 个来源 · 置信度 {{ Math.round((assertion.confidence || 0) * 100) }}%</small></button><div v-if="assertionDetails[assertion.assertion_id]" class="assertion-evidence"><article v-for="evidence in assertionDetails[assertion.assertion_id]" :key="`${evidence.chunk_id}-${evidence.stance}`"><span>{{ evidence.stance === 'contradicts' ? '反证' : '支持' }} · 页 {{ evidence.page || '—' }} · {{ evidence.section || '未分节' }}</span><p>{{ evidence.excerpt }}</p></article></div></article></section>
      </div>
    </article>
  </section>
</template>
