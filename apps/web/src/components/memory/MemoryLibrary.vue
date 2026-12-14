<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import AppIcon from '@/components/AppIcon.vue'

type Statement = { text: string; kind: string; confidence: number }
type Entity = { key: string; label: string; kind: string; occurred_at?: string | null }
type Memory = {
  id: string
  title: string
  status: 'approved' | 'revoked' | 'superseded'
  memory_type: string
  content: { summary: string; statements: Statement[]; entities: Entity[]; event_at?: string | null }
  source_refs: Array<{ artifact_type: string; artifact_id: string; artifact_version?: number | null }>
  approved_by: string
  approved_at: string
  revoke_reason?: string
  retrieval_score?: number
  graph_sync?: { status: string; attempts?: number; error_message?: string | null }
}
type Proposal = {
  id: string
  title: string
  status: string
  content: Memory['content']
  review_required: boolean
  source: { artifact_id: string; artifact_version?: number | null }
  created_at: string
  deduplication: { semantic_candidates: Array<{ memory_id: string; title: string; score: number }> }
}
type Graph = {
  communities: Array<{ community_id: string; memory_ids: string[]; size: number }>
  timeline: Array<{ entity_key: string; label: string; occurred_at: string; memory_id: string }>
}

const workspace = useWorkspaceStore()
const { selected, runs } = storeToRefs(workspace)
const memories = ref<Memory[]>([])
const proposals = ref<Proposal[]>([])
const graph = ref<Graph | null>(null)
const tab = ref<'approved' | 'drafts' | 'graph'>('approved')
const loading = ref(false)
const submitting = ref(false)
const error = ref('')
const notice = ref('')
const createOpen = ref(false)
const reviewer = ref('本地研究者')
const form = ref({
  run_id: '',
  title: '',
  summary: '',
  statement: '',
  statement_kind: 'workflow_lesson',
  event_at: '',
})
const completedRuns = computed(() => runs.value.filter((item) => item.status === 'completed'))

const statementTypes: Record<string, string> = {
  workflow_lesson: '流程经验',
  method_lesson: '方法经验',
  result_lesson: '结果经验',
  safety_constraint: '安全边界',
  limitation: '局限性',
}
const syncStates: Record<string, string> = {
  queued: '等待同步',
  pending: '等待同步',
  running: '同步中',
  synced: '已同步',
  completed: '已同步',
  failed: '同步失败',
  retrying: '重试中',
}
function displayTime(value?: string | null) {
  return value ? value.replace('T', ' ').slice(0, 16) : '—'
}
function sourceLabel(item: Memory['source_refs'][number]) {
  return `${item.artifact_type} · ${item.artifact_id.slice(0, 8)}${item.artifact_version ? ` · v${item.artifact_version}` : ''}`
}

async function load() {
  if (!selected.value) return
  loading.value = true
  error.value = ''
  try {
    const [memoryData, proposalData, graphData] = await Promise.all([
      request<{ memories: Memory[] }>(`/api/projects/${selected.value.id}/memories?include_revoked=true`),
      request<{ proposals: Proposal[] }>(
        `/api/projects/${selected.value.id}/memory/proposals?status_filter=draft`,
      ),
      request<{ graph: Graph }>(`/api/projects/${selected.value.id}/memory/graph`),
    ])
    memories.value = memoryData.memories
    proposals.value = proposalData.proposals
    graph.value = graphData.graph
    if (!form.value.run_id && completedRuns.value[0]) form.value.run_id = completedRuns.value[0].id
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '无法读取记忆库'
  } finally {
    loading.value = false
  }
}

async function createProposal() {
  if (!selected.value || submitting.value) return
  if (
    !form.value.run_id ||
    !form.value.title.trim() ||
    !form.value.summary.trim() ||
    !form.value.statement.trim()
  ) {
    error.value = '请选择已完成运行，并填写标题、摘要与至少一条可审阅陈述。'
    return
  }
  submitting.value = true
  error.value = ''
  notice.value = ''
  try {
    await request(`/api/projects/${selected.value.id}/memory/proposals`, {
      method: 'POST',
      body: JSON.stringify({
        run_id: form.value.run_id,
        title: form.value.title,
        summary: form.value.summary,
        statements: [{ text: form.value.statement, kind: form.value.statement_kind, confidence: 0.8 }],
        entities: [],
        event_at: form.value.event_at || null,
        created_by: 'researcher',
      }),
    })
    createOpen.value = false
    form.value.title = ''
    form.value.summary = ''
    form.value.statement = ''
    form.value.event_at = ''
    tab.value = 'drafts'
    notice.value = '已生成待审阅草稿；批准前不会进入 Agent 的长期记忆。'
    await load()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '创建记忆草稿失败'
  } finally {
    submitting.value = false
  }
}

async function review(proposal: Proposal, decision: 'approve' | 'reject') {
  if (!selected.value || submitting.value || !reviewer.value.trim()) {
    error.value = '请填写审阅人。'
    return
  }
  submitting.value = true
  error.value = ''
  try {
    await request(`/api/projects/${selected.value.id}/memory/proposals/${proposal.id}/${decision}`, {
      method: 'POST',
      body: JSON.stringify({
        reviewed_by: reviewer.value,
        comment: decision === 'approve' ? '已核对来源与可复用边界' : '暂不纳入长期记忆',
      }),
    })
    notice.value =
      decision === 'approve' ? '已批准记忆，并已进入图谱/检索同步队列。' : '草稿已拒绝，未进入长期记忆。'
    await load()
    tab.value = decision === 'approve' ? 'approved' : 'drafts'
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '审阅操作失败'
  } finally {
    submitting.value = false
  }
}

async function revoke(memory: Memory) {
  if (!selected.value || submitting.value || !reviewer.value.trim()) {
    error.value = '请填写审阅人。'
    return
  }
  if (!window.confirm(`撤销“${memory.title}”后，Agent 不再召回该经验。确定继续？`)) return
  submitting.value = true
  error.value = ''
  try {
    await request(`/api/projects/${selected.value.id}/memories/${memory.id}/revoke`, {
      method: 'POST',
      body: JSON.stringify({ reviewed_by: reviewer.value, reason: '研究者手动撤销，等待后续修订。' }),
    })
    notice.value = '长期记忆已撤销，图谱与检索索引将异步移除。'
    await load()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '撤销失败'
  } finally {
    submitting.value = false
  }
}

watch(
  () => selected.value?.id,
  () => {
    void load()
  },
  { immediate: true },
)
watch(
  completedRuns,
  (items) => {
    if (!form.value.run_id && items[0]) form.value.run_id = items[0].id
  },
  { immediate: true },
)
</script>

<template>
  <section class="content-workspace memory-workspace">
    <header class="page-actions">
      <button type="button" class="secondary" :disabled="loading" @click="load">
        <AppIcon name="refresh" :size="16" />刷新</button
      ><button type="button" class="primary" v-if="completedRuns.length" @click="createOpen = !createOpen">
        <AppIcon name="add" :size="17" />新建记忆
      </button>
    </header>
    <p v-if="error" class="memory-alert error"><AppIcon name="failure" :size="16" />{{ error }}</p>
    <p v-if="notice" class="memory-alert success"><AppIcon name="success" :size="16" />{{ notice }}</p>

    <section v-if="createOpen" class="memory-create-card">
      <div class="memory-card-heading">
        <div>
          <h4>从已完成运行创建记忆草稿</h4>
          <p>研究助手只会使用已批准的记忆。</p>
        </div>
        <button type="button" class="icon-action" aria-label="关闭" @click="createOpen = false">
          <AppIcon name="close" :size="17" />
        </button>
      </div>
      <div class="memory-form-grid">
        <label
          >来源运行<select v-model="form.run_id">
            <option value="" disabled>选择已完成运行</option>
            <option v-for="run in completedRuns" :key="run.id" :value="run.id">
              {{ run.id.slice(0, 8) }} · {{ run.message.slice(0, 34) }}
            </option>
          </select></label
        ><label
          >记忆标题<input
            v-model="form.title"
            maxlength="255"
            placeholder="例如：网络分析报告的审阅经验" /></label
        ><label class="wide"
          >可复用摘要<textarea
            v-model="form.summary"
            maxlength="2000"
            placeholder="说明适用范围、前提和不可替代的研究者判断。"
          ></textarea></label
        ><label
          >陈述类型<select v-model="form.statement_kind">
            <option v-for="(label, key) in statementTypes" :value="key" :key="key">{{ label }}</option>
          </select></label
        ><label>事件时间（可选）<input v-model="form.event_at" type="datetime-local" /></label
        ><label class="wide"
          >可审阅陈述<textarea
            v-model="form.statement"
            maxlength="800"
            placeholder="只能写入可核对的聚合经验；不要粘贴患者级数据、全文或隐藏推理。"
          ></textarea>
        </label>
      </div>
      <div class="memory-create-actions">
        <button type="button" class="primary" :disabled="submitting" @click="createProposal">
          <AppIcon name="save" :size="16" />{{ submitting ? '正在创建…' : '创建待审阅草稿' }}
        </button>
      </div>
    </section>

    <nav class="memory-tabs" aria-label="记忆分类">
      <button :aria-pressed="tab === 'approved'" type="button" @click="tab = 'approved'">
        已批准 <span>{{ memories.filter((item) => item.status === 'approved').length }}</span></button
      ><button :aria-pressed="tab === 'drafts'" type="button" @click="tab = 'drafts'">
        待审阅 <span>{{ proposals.length }}</span></button
      ><button :aria-pressed="tab === 'graph'" type="button" @click="tab = 'graph'">知识脉络</button>
    </nav>

    <section v-if="tab === 'approved'" class="memory-list">
      <article
        v-for="memory in memories.filter((item) => item.status === 'approved')"
        :key="memory.id"
        class="memory-card"
      >
        <div class="memory-card-heading">
          <div>
            <h4>{{ memory.title }}</h4>
            <p>{{ memory.content.summary }}</p>
          </div>
          <button
            type="button"
            class="icon-action danger"
            title="撤销长期记忆"
            :disabled="submitting"
            @click="revoke(memory)"
          >
            <AppIcon name="delete" :size="17" />
          </button>
        </div>
        <div class="memory-statements">
          <strong>可复用陈述</strong>
          <ul>
            <li v-for="statement in memory.content.statements" :key="statement.text">
              {{ statement.text
              }}<small
                >{{ statementTypes[statement.kind] || statement.kind }} · 置信度
                {{ Math.round(statement.confidence * 100) }}%</small
              >
            </li>
          </ul>
        </div>
        <div class="memory-meta">
          <span v-for="source in memory.source_refs" :key="source.artifact_id"
            ><AppIcon name="version" :size="14" />{{ sourceLabel(source) }}</span
          ><span
            ><AppIcon name="review" :size="14" />{{ memory.approved_by }} ·
            {{ displayTime(memory.approved_at) }}</span
          ><span :class="`sync-${memory.graph_sync?.status || 'queued'}`"
            ><AppIcon name="trace" :size="14" />图谱
            {{ syncStates[memory.graph_sync?.status || 'queued'] || memory.graph_sync?.status }}</span
          >
        </div>
      </article>
      <div v-if="!memories.some((item) => item.status === 'approved')" class="memory-empty">
        <AppIcon name="version" :size="28" />
        <h4>暂无已批准的记忆</h4>
        <p>
          {{
            completedRuns.length
              ? '从已完成的运行创建草稿，经审阅批准后即可复用。'
              : '完成一次统计分析后，就可以在这里保存研究经验。'
          }}
        </p>
      </div>
    </section>

    <section v-else-if="tab === 'drafts'" class="memory-list">
      <article v-for="proposal in proposals" :key="proposal.id" class="memory-card proposal">
        <div class="memory-card-heading">
          <div>
            <h4>{{ proposal.title }}</h4>
            <p>{{ proposal.content.summary }}</p>
          </div>
          <span class="memory-source-badge">运行 · {{ proposal.source.artifact_id.slice(0, 8) }}</span>
        </div>
        <div class="memory-statements">
          <strong>待确认陈述</strong>
          <ul>
            <li v-for="statement in proposal.content.statements" :key="statement.text">
              {{ statement.text
              }}<small
                >{{ statementTypes[statement.kind] || statement.kind }} · 置信度
                {{ Math.round(statement.confidence * 100) }}%</small
              >
            </li>
          </ul>
        </div>
        <div v-if="proposal.deduplication.semantic_candidates.length" class="memory-similarity">
          <AppIcon name="warning" :size="15" />发现
          {{ proposal.deduplication.semantic_candidates.length }}
          条相似已批准记忆，审阅时请确认是否应保留为独立经验。
        </div>
        <div class="memory-review-actions">
          <label>审阅人<input v-model="reviewer" maxlength="120" /></label>
          <div>
            <button
              type="button"
              class="secondary"
              :disabled="submitting"
              @click="review(proposal, 'reject')"
            >
              拒绝</button
            ><button
              type="button"
              class="primary"
              :disabled="submitting"
              @click="review(proposal, 'approve')"
            >
              <AppIcon name="review" :size="16" />批准进入长期记忆
            </button>
          </div>
        </div>
      </article>
      <div v-if="!proposals.length" class="memory-empty">
        <AppIcon name="review" :size="28" />
        <h4>没有待审阅草稿</h4>
        <p>Agent 和研究者创建的记忆候选都会先出现在这里。</p>
      </div>
    </section>

    <section v-else class="memory-graph-layout">
      <article class="memory-graph-card">
        <div class="memory-card-heading">
          <div>
            <h4>来源 → 片段 → 陈述 → 实体</h4>
            <p>图谱仅包含已批准的记忆，不包含原始数据和文献全文。</p>
          </div>
          <span>{{ graph?.communities.length || 0 }} 个社区</span>
        </div>
        <div class="community-list">
          <div v-for="community in graph?.communities || []" :key="community.community_id">
            <span>{{ community.community_id }}</span
            ><strong>{{ community.size }} 条记忆</strong
            ><small>{{ community.memory_ids.map((item) => item.slice(0, 8)).join(' · ') }}</small>
          </div>
          <p v-if="!graph?.communities.length">批准记忆后，这里会按共享实体形成可解释的连接社区。</p>
        </div>
      </article>
      <article class="memory-graph-card">
        <div class="memory-card-heading">
          <div><h4>事件时间线</h4></div>
        </div>
        <ol class="memory-timeline">
          <li v-for="event in graph?.timeline || []" :key="`${event.memory_id}-${event.entity_key}`">
            <time>{{ displayTime(event.occurred_at) }}</time
            ><span>{{ event.label }}</span
            ><small>记忆 · {{ event.memory_id.slice(0, 8) }}</small>
          </li>
          <p v-if="!graph?.timeline.length">没有带时间的事件实体。</p>
        </ol>
      </article>
    </section>
  </section>
</template>
