<script setup lang="ts">
/**
 * Researcher-controlled multi-file workbench.
 *
 * This surface only transmits relationship declarations and receives aggregate
 * audits. It intentionally has no preview, merge or raw identifier affordance.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { request } from '@/utils/api'
import AppIcon from '@/components/AppIcon.vue'
import type {
  CompositeAnalysisPlan,
  CompositePlanItem,
  CompositeRun,
  DataBundle,
  DataBundleLink,
  DataBundleMember,
  DataBundleMemberRole,
  VariableConcept,
} from '@/types/workspace'

type DraftMember = DataBundleMember
type DraftConcept = VariableConcept
type ReviewChecks = { members: boolean; links: boolean; mappings: boolean; risks: boolean }

const workspace = useWorkspaceStore()
const { selected, datasets, plans } = storeToRefs(workspace)
const bundles = ref<DataBundle[]>([])
const compositePlans = ref<CompositeAnalysisPlan[]>([])
const compositeRuns = ref<CompositeRun[]>([])
const selectedBundleId = ref('')
const loading = ref(false)
const actionBusy = ref(false)
const error = ref('')
const reviewer = ref('研究者')
const confirmComment = ref('')
const checks = ref<ReviewChecks>({ members: false, links: false, mappings: false, risks: false })
const compositeChecks = ref({ data_bundle: false, child_plans: false, dependencies: false, risks: false })

const draftName = ref('')
const draftQuestion = ref('')
const draftMembers = ref<DraftMember[]>([])
const draftLinks = ref<DataBundleLink[]>([])
const draftConcepts = ref<DraftConcept[]>([])
const planItems = ref<CompositePlanItem[]>([])

const roles: Array<{ value: DataBundleMemberRole; label: string }> = [
  { value: 'primary_analysis', label: '主分析' },
  { value: 'follow_up', label: '随访' },
  { value: 'outcomes', label: '结局' },
  { value: 'covariates', label: '协变量' },
  { value: 'measurements', label: '量表 / 测量' },
  { value: 'codebook', label: '编码字典' },
  { value: 'auxiliary', label: '辅助' },
]
const activeBundle = computed(
  () => bundles.value.find((item) => item.data_bundle_id === selectedBundleId.value) || null,
)
const dataById = computed(() => new Map(datasets.value.map((item) => [item.id, item])))
const memberDatasetIds = computed(() => new Set(draftMembers.value.map((item) => item.dataset_id)))
const eligibleDatasets = computed(() => datasets.value.filter((item) => !memberDatasetIds.value.has(item.id)))
const validBundleReview = computed(
  () => Object.values(checks.value).every(Boolean) && Boolean(reviewer.value.trim()),
)
const validCompositeReview = computed(
  () => Object.values(compositeChecks.value).every(Boolean) && Boolean(reviewer.value.trim()),
)
const activeComposite = ref<CompositeAnalysisPlan | null>(null)

function datasetColumns(datasetId: string): string[] {
  return dataById.value.get(datasetId)?.profile.variables?.map((item) => item.name) || []
}
function dataName(datasetId: string): string {
  return dataById.value.get(datasetId)?.name || '已删除的数据集'
}
function resetDraft() {
  draftName.value = ''
  draftQuestion.value = ''
  draftMembers.value = datasets.value.length
    ? [{ dataset_id: datasets.value[0].id, role: 'primary_analysis', label: '', ordinal: 0 }]
    : []
  draftLinks.value = []
  draftConcepts.value = []
  checks.value = { members: false, links: false, mappings: false, risks: false }
  confirmComment.value = ''
}
function editBundle(bundle: DataBundle) {
  selectedBundleId.value = bundle.data_bundle_id
  draftName.value = bundle.name
  draftQuestion.value = bundle.research_question
  draftMembers.value = bundle.members.map((item, index) => ({ ...item, ordinal: index }))
  draftLinks.value = bundle.links.map((item) => ({ ...item }))
  draftConcepts.value = bundle.variable_concepts.map((item) => ({
    ...item,
    bindings: item.bindings.map((binding) => ({ ...binding })),
  }))
  checks.value = { members: false, links: false, mappings: false, risks: false }
  confirmComment.value = ''
}
function addMember(datasetId?: string) {
  const id = datasetId || eligibleDatasets.value[0]?.id
  if (!id) return
  draftMembers.value.push({
    dataset_id: id,
    role: draftMembers.value.length ? 'auxiliary' : 'primary_analysis',
    label: '',
    ordinal: draftMembers.value.length,
  })
}
function removeMember(index: number) {
  const removed = draftMembers.value[index]
  draftMembers.value.splice(index, 1)
  draftMembers.value = draftMembers.value.map((item, ordinal) => ({ ...item, ordinal }))
  draftLinks.value = draftLinks.value.filter(
    (item) => item.left_dataset_id !== removed.dataset_id && item.right_dataset_id !== removed.dataset_id,
  )
  draftConcepts.value = draftConcepts.value.map((item) => ({
    ...item,
    bindings: item.bindings.filter((binding) => binding.dataset_id !== removed.dataset_id),
  }))
}
function addLink() {
  if (draftMembers.value.length < 2) return
  const [left, right] = draftMembers.value
  draftLinks.value.push({
    left_dataset_id: left.dataset_id,
    right_dataset_id: right.dataset_id,
    left_key: datasetColumns(left.dataset_id)[0] || '',
    right_key: datasetColumns(right.dataset_id)[0] || '',
    cardinality: 'one_to_one',
    join_type: 'inner',
    time_alignment: '',
    notes: '',
  })
}
function addConcept() {
  draftConcepts.value.push({ name: '', description: '', bindings: [] })
}
function addBinding(concept: DraftConcept) {
  const member = draftMembers.value[0]
  if (!member) return
  concept.bindings.push({
    dataset_id: member.dataset_id,
    column: datasetColumns(member.dataset_id)[0] || '',
    role: '',
  })
}
function addPlanItem(planId?: string) {
  const candidate =
    planId ||
    plans.value.find((plan) => !planItems.value.some((item) => item.analysis_plan_id === plan.id))?.id
  if (!candidate) return
  const itemId =
    typeof crypto?.randomUUID === 'function'
      ? crypto.randomUUID()
      : `draft-item-${Date.now()}-${planItems.value.length}`
  planItems.value.push({
    item_id: itemId,
    analysis_plan_id: candidate,
    input_mode: 'parallel_bundle',
    required_roles: ['primary_analysis'],
    depends_on_item_ids: [],
    label: plans.value.find((plan) => plan.id === candidate)?.research_question || '',
    ordinal: planItems.value.length,
  })
}
function removePlanItem(index: number) {
  planItems.value.splice(index, 1)
  planItems.value = planItems.value.map((item, ordinal) => ({ ...item, ordinal }))
}

function payload() {
  return {
    name: draftName.value.trim(),
    research_question: draftQuestion.value.trim(),
    members: draftMembers.value.map((item, ordinal) => ({ ...item, label: item.label.trim(), ordinal })),
    links: draftLinks.value.map(({ link_id, ...item }) => ({
      ...(link_id ? { link_id } : {}),
      ...item,
      time_alignment: item.time_alignment || null,
      notes: item.notes.trim(),
    })),
    variable_concepts: draftConcepts.value
      .filter((item) => item.name.trim())
      .map(({ concept_id, ...item }) => ({
        ...(concept_id ? { concept_id } : {}),
        name: item.name.trim(),
        description: item.description.trim(),
        bindings: item.bindings.filter((binding) => binding.dataset_id && binding.column),
      })),
  }
}
async function load() {
  if (!selected.value) return
  loading.value = true
  error.value = ''
  try {
    const [bundleResponse, compositeResponse, runResponse] = await Promise.all([
      request<{ data_bundles: DataBundle[] }>(`/api/projects/${selected.value.id}/data-bundles`),
      request<{ composite_plans: CompositeAnalysisPlan[] }>(
        `/api/projects/${selected.value.id}/composite-plans`,
      ),
      request<{ composite_runs: CompositeRun[] }>(`/api/projects/${selected.value.id}/composite-runs`),
    ])
    bundles.value = bundleResponse.data_bundles
    compositePlans.value = compositeResponse.composite_plans
    compositeRuns.value = runResponse.composite_runs
    if (!selectedBundleId.value && bundles.value[0]) editBundle(bundles.value[0])
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '无法读取数据包工作区'
  } finally {
    loading.value = false
  }
}
async function saveBundle() {
  if (!selected.value || !draftName.value.trim()) {
    error.value = '请先填写数据包名称。'
    return
  }
  if (draftMembers.value.filter((item) => item.role === 'primary_analysis').length !== 1) {
    error.value = '每个数据包必须且只能指定一个主分析数据集。'
    return
  }
  actionBusy.value = true
  error.value = ''
  try {
    const endpoint =
      activeBundle.value && activeBundle.value.status !== 'reviewed' && activeBundle.value.status !== 'locked'
        ? `/api/projects/${selected.value.id}/data-bundles/${activeBundle.value.data_bundle_id}`
        : `/api/projects/${selected.value.id}/data-bundles`
    const result = await request<{ data_bundle: DataBundle }>(endpoint, {
      method:
        activeBundle.value &&
        activeBundle.value.status !== 'reviewed' &&
        activeBundle.value.status !== 'locked'
          ? 'PUT'
          : 'POST',
      body: JSON.stringify(payload()),
    })
    await load()
    editBundle(result.data_bundle)
    workspace.notice = '数据包已保存。文件关联尚未执行，等待审计与研究者确认。'
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '保存数据包失败'
  } finally {
    actionBusy.value = false
  }
}
async function validateBundle() {
  if (!selected.value || !activeBundle.value) return
  actionBusy.value = true
  error.value = ''
  try {
    const result = await request<{ data_bundle: DataBundle }>(
      `/api/projects/${selected.value.id}/data-bundles/${activeBundle.value.data_bundle_id}/validate`,
      { method: 'POST' },
    )
    await load()
    editBundle(result.data_bundle)
    workspace.notice = '跨文件审计已完成：仅显示覆盖率、重复率与风险，不显示原始 ID。'
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '数据包审计失败'
  } finally {
    actionBusy.value = false
  }
}
async function confirmBundle() {
  if (!selected.value || !activeBundle.value?.validation_report || !validBundleReview.value) return
  actionBusy.value = true
  error.value = ''
  try {
    const result = await request<{ data_bundle: DataBundle }>(
      `/api/projects/${selected.value.id}/data-bundles/${activeBundle.value.data_bundle_id}/confirmations`,
      {
        method: 'POST',
        body: JSON.stringify({
          reviewed_by: reviewer.value.trim(),
          validation_report_id: activeBundle.value.validation_report.report_id,
          acknowledged_sections: Object.keys(checks.value).filter(
            (key) => checks.value[key as keyof ReviewChecks],
          ),
          comment: confirmComment.value.trim(),
        }),
      },
    )
    await load()
    editBundle(result.data_bundle)
    workspace.notice = '数据包已锁定为可供复现映射和组合方案引用的审阅版本。'
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '确认数据包失败'
  } finally {
    actionBusy.value = false
  }
}
async function createComposite() {
  if (!selected.value || !activeBundle.value || !planItems.value.length) {
    error.value = '请选择已校验的子方案后再创建组合方案。'
    return
  }
  actionBusy.value = true
  error.value = ''
  try {
    const items = planItems.value.map((item, ordinal) => ({
      ...item,
      ordinal,
      // Never let a temporary editor selection create a self-dependency.
      depends_on_item_ids: item.depends_on_item_ids.filter(
        (dependency) => dependency && dependency !== item.item_id,
      ),
    }))
    const result = await request<{ composite_plan: CompositeAnalysisPlan }>(
      `/api/projects/${selected.value.id}/composite-plans`,
      {
        method: 'POST',
        body: JSON.stringify({
          data_bundle_id: activeBundle.value.data_bundle_id,
          research_question: draftQuestion.value.trim(),
          items,
        }),
      },
    )
    activeComposite.value = result.composite_plan
    planItems.value = result.composite_plan.items.map((item) => ({ ...item }))
    await load()
    workspace.notice = '组合方案草案已创建。子方案仍需逐一完成正式审阅后才能确认。'
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '创建组合方案失败'
  } finally {
    actionBusy.value = false
  }
}
async function confirmComposite(plan: CompositeAnalysisPlan) {
  if (!selected.value || !validCompositeReview.value) return
  actionBusy.value = true
  error.value = ''
  try {
    await request(
      `/api/projects/${selected.value.id}/composite-plans/${plan.composite_plan_id}/confirmations`,
      {
        method: 'POST',
        body: JSON.stringify({
          reviewed_by: reviewer.value.trim(),
          composite_plan_hash: plan.content_sha256,
          acknowledged_sections: Object.keys(compositeChecks.value).filter(
            (key) => compositeChecks.value[key as keyof typeof compositeChecks.value],
          ),
          comment: confirmComment.value.trim(),
        }),
      },
    )
    await load()
    workspace.notice = '组合方案已确认；只有 Redis Worker 可以按依赖顺序派发子运行。'
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '确认组合方案失败'
  } finally {
    actionBusy.value = false
  }
}
async function queueComposite(plan: CompositeAnalysisPlan) {
  if (!selected.value) return
  actionBusy.value = true
  error.value = ''
  try {
    await request(`/api/projects/${selected.value.id}/composite-plans/${plan.composite_plan_id}/runs`, {
      method: 'POST',
    })
    await load()
    workspace.notice = '组合运行已提交给私有 Worker；任何子运行失败都会被显式标记为部分完成。'
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '提交组合运行失败'
  } finally {
    actionBusy.value = false
  }
}
async function trashBundle() {
  const bundle = activeBundle.value
  if (!selected.value || !bundle || actionBusy.value) return
  if (
    !window.confirm(`将数据包“${bundle.name}”移入回收站？它会立即退出组合方案与复现映射范围，之后可以恢复。`)
  )
    return
  actionBusy.value = true
  error.value = ''
  try {
    await request(`/api/projects/${selected.value.id}/data-bundles/${bundle.data_bundle_id}`, {
      method: 'DELETE',
    })
    selectedBundleId.value = ''
    resetDraft()
    await load()
    await workspace.refreshCurrentProject()
    workspace.notice = `数据包“${bundle.name}”已移入回收站。`
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '移入回收站失败'
  } finally {
    actionBusy.value = false
  }
}
async function trashComposite(plan: CompositeAnalysisPlan) {
  if (!selected.value || actionBusy.value) return
  if (!window.confirm(`将组合方案移入回收站？它会立即退出 Worker 编排范围，之后可以恢复。`)) return
  actionBusy.value = true
  error.value = ''
  try {
    await request(`/api/projects/${selected.value.id}/composite-plans/${plan.composite_plan_id}`, {
      method: 'DELETE',
    })
    if (activeComposite.value?.composite_plan_id === plan.composite_plan_id) activeComposite.value = null
    await load()
    await workspace.refreshCurrentProject()
    workspace.notice = '组合方案已移入回收站。'
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '移入回收站失败'
  } finally {
    actionBusy.value = false
  }
}

watch(
  () => selected.value?.id,
  () => {
    resetDraft()
    void load()
  },
)
onMounted(() => {
  resetDraft()
  void load()
})
const bundleLabels: Record<string, string> = {
  members: '成员角色与主分析范围',
  links: '连接键、基数与时间对齐',
  mappings: '变量概念映射',
  risks: '覆盖率、重复与限制',
}
const compositeLabels: Record<string, string> = {
  data_bundle: '数据包审阅范围',
  child_plans: '全部子方案与确认哈希',
  dependencies: '依赖顺序',
  risks: '部分失败与可比性限制',
}
function newBundle() {
  resetDraft()
  selectedBundleId.value = ''
}
</script>

<template>
  <section class="bundle-workspace">
    <div
      v-if="!datasets.length && !bundles.length && !compositePlans.length && !compositeRuns.length && !error"
      class="bundle-empty"
    >
      <AppIcon name="workflow" :size="34" />
      <h3>{{ loading ? '正在读取数据包…' : '先上传研究数据' }}</h3>
      <p>将多个文件组成数据包，定义变量关系和分析顺序。</p>
    </div>
    <template v-else>
      <div class="bundle-tools">
        <button type="button" class="secondary bundle-refresh" :disabled="loading" @click="load">
          <AppIcon name="refresh" :size="16" />{{ loading ? '刷新中…' : '刷新状态' }}
        </button>
        <button
          v-if="activeBundle"
          type="button"
          class="secondary danger-action"
          :disabled="actionBusy"
          @click="trashBundle"
        >
          <AppIcon name="delete" :size="16" />移入回收站
        </button>
      </div>
      <p v-if="error" class="bundle-alert error"><AppIcon name="close" :size="16" />{{ error }}</p>

      <div class="bundle-layout">
        <aside class="bundle-list" aria-label="数据包列表">
          <div class="bundle-list-head">
            <strong>数据包</strong><button type="button" class="text-action" @click="newBundle">新建</button>
          </div>
          <button
            v-for="bundle in bundles"
            :key="bundle.data_bundle_id"
            type="button"
            :class="['bundle-list-item', { active: bundle.data_bundle_id === selectedBundleId }]"
            @click="editBundle(bundle)"
          >
            <span :class="['bundle-status', bundle.status]">{{
              bundle.status === 'reviewed' || bundle.status === 'locked'
                ? '已审阅'
                : bundle.status === 'needs_human_review'
                  ? '待审阅'
                  : '草案'
            }}</span>
            <strong>{{ bundle.name }}</strong
            ><small>{{ bundle.members.length }} 个文件 · {{ bundle.links.length }} 条连接</small>
          </button>
          <p v-if="!bundles.length" class="bundle-empty">暂无数据包</p>
        </aside>

        <div class="bundle-editor">
          <section class="bundle-card bundle-basics">
            <div class="bundle-card-head">
              <div>
                <h4>{{ activeBundle ? '编辑数据包声明' : '创建研究数据包' }}</h4>
              </div>
              <small v-if="activeBundle">版本哈希 {{ activeBundle.content_sha256.slice(0, 10) }}…</small>
            </div>
            <div class="bundle-field-grid">
              <label
                >数据包名称<input
                  v-model="draftName"
                  maxlength="255"
                  placeholder="例如：基线与随访研究数据"
                  :disabled="
                    activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'
                  " /></label
              ><label
                >研究问题<textarea
                  v-model="draftQuestion"
                  rows="2"
                  maxlength="5000"
                  placeholder="说明该多文件数据包支持的研究目标"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                ></textarea>
              </label>
            </div>
          </section>

          <section class="bundle-card">
            <div class="bundle-card-head">
              <div>
                <h4>数据集</h4>
                <p>为每个文件指定用途。</p>
              </div>
              <button
                type="button"
                class="secondary"
                :disabled="
                  !eligibleDatasets.length ||
                  activeBundle?.status === 'reviewed' ||
                  activeBundle?.status === 'locked'
                "
                @click="addMember()"
              >
                <AppIcon name="add" :size="15" />添加文件
              </button>
            </div>
            <div v-if="!draftMembers.length" class="bundle-empty">
              尚未上传数据集。请先回到上方的数据盘点上传文件。
            </div>
            <div v-for="(member, index) in draftMembers" :key="member.dataset_id" class="bundle-member-row">
              <span class="member-index">{{ index + 1 }}</span>
              <div>
                <strong>{{ dataName(member.dataset_id) }}</strong
                ><small>{{ datasetColumns(member.dataset_id).length }} 个已盘点变量</small>
              </div>
              <label
                >角色<select
                  v-model="member.role"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option v-for="role in roles" :key="role.value" :value="role.value">
                    {{ role.label }}
                  </option>
                </select></label
              ><label
                >审阅标签<input
                  v-model="member.label"
                  placeholder="可选，例如 T0 基线"
                  :disabled="
                    activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'
                  " /></label
              ><button
                type="button"
                class="icon-action danger"
                title="移除成员"
                :disabled="
                  draftMembers.length === 1 ||
                  activeBundle?.status === 'reviewed' ||
                  activeBundle?.status === 'locked'
                "
                @click="removeMember(index)"
              >
                <AppIcon name="trash" :size="16" />
              </button>
            </div>
          </section>

          <section v-if="draftMembers.length > 1 || draftLinks.length" class="bundle-card">
            <div class="bundle-card-head">
              <div>
                <h4>键、基数与时间对齐</h4>
                <p>仅审计汇总信息，不显示合并记录。</p>
              </div>
              <button
                type="button"
                class="secondary"
                :disabled="
                  draftMembers.length < 2 ||
                  activeBundle?.status === 'reviewed' ||
                  activeBundle?.status === 'locked'
                "
                @click="addLink"
              >
                <AppIcon name="add" :size="15" />添加连接
              </button>
            </div>
            <p v-if="draftMembers.length > 1 && !draftLinks.length" class="bundle-inline-warning">
              多个文件尚未声明连接关系：它们只能作为并行输入，不能被假定为可拼接。
            </p>
            <div v-for="(link, index) in draftLinks" :key="link.link_id || index" class="bundle-link-grid">
              <label
                >左侧文件<select
                  v-model="link.left_dataset_id"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option v-for="member in draftMembers" :key="member.dataset_id" :value="member.dataset_id">
                    {{ dataName(member.dataset_id) }}
                  </option>
                </select></label
              ><label
                >左侧键<select
                  v-model="link.left_key"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option
                    v-for="column in datasetColumns(link.left_dataset_id)"
                    :key="column"
                    :value="column"
                  >
                    {{ column }}
                  </option>
                </select></label
              ><label
                >右侧文件<select
                  v-model="link.right_dataset_id"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option
                    v-for="member in draftMembers.filter((item) => item.dataset_id !== link.left_dataset_id)"
                    :key="member.dataset_id"
                    :value="member.dataset_id"
                  >
                    {{ dataName(member.dataset_id) }}
                  </option>
                </select></label
              ><label
                >右侧键<select
                  v-model="link.right_key"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option
                    v-for="column in datasetColumns(link.right_dataset_id)"
                    :key="column"
                    :value="column"
                  >
                    {{ column }}
                  </option>
                </select></label
              ><label
                >基数<select
                  v-model="link.cardinality"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option value="one_to_one">一对一</option>
                  <option value="one_to_many">一对多</option>
                  <option value="many_to_one">多对一</option>
                  <option value="many_to_many">多对多</option>
                </select></label
              ><label
                >目标范围<select
                  v-model="link.join_type"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option value="inner">共同记录</option>
                  <option value="left">保留左侧</option>
                  <option value="right">保留右侧</option>
                  <option value="full">保留全部</option>
                </select></label
              ><label
                >时间对齐<input
                  v-model="link.time_alignment"
                  placeholder="可选，例如 T0 → T1"
                  :disabled="
                    activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'
                  " /></label
              ><label
                >备注<input
                  v-model="link.notes"
                  placeholder="需人工说明的编码或单位"
                  :disabled="
                    activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'
                  " /></label
              ><button
                type="button"
                class="icon-action danger"
                title="移除连接"
                :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                @click="draftLinks.splice(index, 1)"
              >
                <AppIcon name="trash" :size="16" />
              </button>
            </div>
          </section>

          <section class="bundle-card">
            <div class="bundle-card-head">
              <div>
                <h4>跨文件变量语义</h4>
                <p>将“主要结局”“随访时间”等概念显式映射到各个文件字段。</p>
              </div>
              <button
                type="button"
                class="secondary"
                :disabled="
                  !draftMembers.length ||
                  activeBundle?.status === 'reviewed' ||
                  activeBundle?.status === 'locked'
                "
                @click="addConcept"
              >
                <AppIcon name="add" :size="15" />添加概念
              </button>
            </div>
            <div
              v-for="(concept, conceptIndex) in draftConcepts"
              :key="concept.concept_id || conceptIndex"
              class="concept-card"
            >
              <div class="concept-heading">
                <label
                  >概念名称<input
                    v-model="concept.name"
                    placeholder="例如主要结局"
                    :disabled="
                      activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'
                    " /></label
                ><label
                  >说明<input
                    v-model="concept.description"
                    placeholder="可选的口径说明"
                    :disabled="
                      activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'
                    " /></label
                ><button
                  type="button"
                  class="icon-action danger"
                  title="移除概念"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                  @click="draftConcepts.splice(conceptIndex, 1)"
                >
                  <AppIcon name="trash" :size="16" />
                </button>
              </div>
              <div v-for="(binding, bindIndex) in concept.bindings" :key="bindIndex" class="concept-binding">
                <select
                  v-model="binding.dataset_id"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option v-for="member in draftMembers" :key="member.dataset_id" :value="member.dataset_id">
                    {{ dataName(member.dataset_id) }}
                  </option></select
                ><select
                  v-model="binding.column"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                >
                  <option v-for="column in datasetColumns(binding.dataset_id)" :key="column" :value="column">
                    {{ column }}
                  </option></select
                ><input
                  v-model="binding.role"
                  placeholder="角色：outcome / time 等"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                /><button
                  type="button"
                  class="icon-action danger"
                  title="移除映射"
                  :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                  @click="concept.bindings.splice(bindIndex, 1)"
                >
                  <AppIcon name="close" :size="15" />
                </button>
              </div>
              <button
                type="button"
                class="text-action"
                :disabled="activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'"
                @click="addBinding(concept)"
              >
                + 添加字段映射
              </button>
            </div>
          </section>

          <div class="bundle-actions">
            <button
              type="button"
              class="secondary"
              :disabled="
                actionBusy || activeBundle?.status === 'reviewed' || activeBundle?.status === 'locked'
              "
              @click="saveBundle"
            >
              <AppIcon name="save" :size="16" />保存声明</button
            ><button
              type="button"
              class="primary"
              :disabled="
                actionBusy ||
                !activeBundle ||
                activeBundle.status === 'reviewed' ||
                activeBundle.status === 'locked'
              "
              @click="validateBundle"
            >
              <AppIcon name="validation" :size="16" />运行安全连接审计
            </button>
          </div>

          <section v-if="activeBundle?.validation_report" class="bundle-card bundle-audit">
            <div class="bundle-card-head">
              <div>
                <h4>跨文件安全聚合报告</h4>
                <p>
                  报告版本 {{ activeBundle.validation_report.version }} ·
                  {{ activeBundle.validation_report.status }}
                </p>
              </div>
              <span class="privacy-pill"><AppIcon name="shield" :size="14" />无原始 ID / 行</span>
            </div>
            <div
              v-for="audit in activeBundle.validation_report.links"
              :key="audit.link_id"
              class="audit-link"
            >
              <div>
                <strong>{{ dataName(audit.left_dataset_id) }} → {{ dataName(audit.right_dataset_id) }}</strong
                ><small>{{ audit.cardinality_valid ? '基数与声明一致' : '基数冲突，需要修订' }}</small>
              </div>
              <dl>
                <div>
                  <dt>匹配</dt>
                  <dd>{{ audit.matched_rows }}</dd>
                </div>
                <div>
                  <dt>左覆盖</dt>
                  <dd>{{ Math.round(audit.left_coverage_rate * 100) }}%</dd>
                </div>
                <div>
                  <dt>右覆盖</dt>
                  <dd>{{ Math.round(audit.right_coverage_rate * 100) }}%</dd>
                </div>
                <div>
                  <dt>重复键</dt>
                  <dd>{{ audit.left_duplicate_keys + audit.right_duplicate_keys }}</dd>
                </div>
              </dl>
              <p v-for="warning in audit.warnings" :key="warning" class="bundle-inline-warning">
                {{ warning }}
              </p>
            </div>
            <ul v-if="activeBundle.validation_report.decisions_required.length" class="bundle-decisions">
              <li v-for="decision in activeBundle.validation_report.decisions_required" :key="decision">
                {{ decision }}
              </li>
            </ul>
            <div v-if="activeBundle.status === 'needs_human_review'" class="bundle-confirm">
              <strong>研究者确认</strong>
              <p>确认不会执行分析；它只锁定数据包、连接审计和变量映射的当前版本。</p>
              <label>审阅者<input v-model="reviewer" maxlength="120" /></label
              ><label
                >备注<textarea
                  v-model="confirmComment"
                  rows="2"
                  maxlength="2000"
                  placeholder="记录目标人群、编码方向或限制"
                ></textarea></label
              ><label v-for="(_, key) in checks" :key="key" class="review-check"
                ><input v-model="checks[key]" type="checkbox" /><span>{{ bundleLabels[key] }}</span></label
              ><button
                type="button"
                class="primary"
                :disabled="actionBusy || !validBundleReview"
                @click="confirmBundle"
              >
                正式确认数据包
              </button>
            </div>
          </section>

          <section
            v-if="activeBundle || compositePlans.length || compositeRuns.length"
            class="bundle-card composite-builder"
          >
            <div class="bundle-card-head">
              <div>
                <h4>组合分析方案</h4>
                <p>引用已经存在的子方案；执行顺序由依赖关系与私有 Worker 决定。</p>
              </div>
              <button type="button" class="secondary" :disabled="!plans.length" @click="addPlanItem()">
                <AppIcon name="add" :size="15" />添加子方案
              </button>
            </div>
            <p v-if="!planItems.length" class="bundle-empty">
              请选择已创建的分析方案。若方案尚未完成确定性校验，服务端会拒绝将其纳入父方案。
            </p>
            <div
              v-for="(item, index) in planItems"
              :key="item.item_id || `${item.analysis_plan_id}-${index}`"
              class="composite-item"
            >
              <span>{{ index + 1 }}</span
              ><label
                >子方案<select v-model="item.analysis_plan_id">
                  <option v-for="plan in plans" :key="plan.id" :value="plan.id">
                    {{ plan.research_question }} · {{ plan.status }}
                  </option>
                </select></label
              ><label
                >输入模式<select v-model="item.input_mode">
                  <option value="single_dataset">单数据集</option>
                  <option value="parallel_bundle">并行数据包</option>
                  <option value="linked_bundle">关联数据包</option>
                  <option value="longitudinal_bundle">纵向数据包</option>
                </select></label
              ><label>显示名称<input v-model="item.label" /></label
              ><label
                >依赖子项<select v-model="item.depends_on_item_ids" multiple>
                  <option
                    v-for="(dependency, dependencyIndex) in planItems.filter(
                      (candidate) => candidate.item_id !== item.item_id,
                    )"
                    :key="dependency.item_id"
                    :value="dependency.item_id"
                  >
                    {{ dependency.label || `子项 ${dependencyIndex + 1}` }}
                  </option>
                </select></label
              ><button type="button" class="icon-action danger" @click="removePlanItem(index)">
                <AppIcon name="trash" :size="16" />
              </button>
            </div>
            <button
              type="button"
              class="primary"
              :disabled="actionBusy || !activeBundle || !planItems.length"
              @click="createComposite"
            >
              创建组合方案草案
            </button>
            <div v-for="plan in compositePlans" :key="plan.composite_plan_id" class="composite-summary">
              <div>
                <span :class="['bundle-status', plan.status]">{{
                  plan.status === 'confirmed' ? '已确认' : '待审阅'
                }}</span
                ><strong>{{ plan.research_question || '未命名组合研究' }}</strong
                ><small>{{ plan.items.length }} 个子方案 · {{ plan.content_sha256.slice(0, 10) }}…</small>
              </div>
              <div class="composite-actions">
                <button
                  v-if="plan.status === 'needs_human_review'"
                  type="button"
                  class="secondary"
                  @click="activeComposite = plan"
                >
                  审阅</button
                ><button
                  v-if="plan.status === 'confirmed'"
                  type="button"
                  class="primary"
                  :disabled="actionBusy"
                  @click="queueComposite(plan)"
                >
                  交由 Worker 运行</button
                ><button
                  type="button"
                  class="secondary danger-action"
                  :disabled="actionBusy"
                  @click="trashComposite(plan)"
                >
                  <AppIcon name="delete" :size="15" />移入回收站
                </button>
              </div>
            </div>
            <div
              v-if="activeComposite?.status === 'needs_human_review'"
              class="bundle-confirm composite-confirm"
            >
              <strong>确认组合方案</strong>
              <p>必须先完成每个子方案的正式研究者审阅和哈希确认；父确认将锁定当前数据包版本。</p>
              <label v-for="(_, key) in compositeChecks" :key="key" class="review-check"
                ><input v-model="compositeChecks[key]" type="checkbox" /><span>{{
                  compositeLabels[key]
                }}</span></label
              ><button
                type="button"
                class="primary"
                :disabled="actionBusy || !validCompositeReview"
                @click="confirmComposite(activeComposite)"
              >
                正式确认组合方案
              </button>
            </div>
            <div v-for="run in compositeRuns" :key="run.composite_run_id" class="composite-run">
              <div>
                <strong>运行 {{ run.composite_run_id.slice(0, 8) }}</strong
                ><small>{{ run.status }} · {{ run.message }}</small>
              </div>
              <ul>
                <li v-for="item in run.items" :key="item.item_id">
                  <span :class="['run-dot', item.status]"></span>{{ item.status }} ·
                  {{ item.message || item.analysis_plan_id }}
                </li>
              </ul>
              <p v-for="warning in run.warnings" :key="warning" class="bundle-inline-warning">
                {{ warning }}
              </p>
            </div>
          </section>
        </div>
      </div></template
    >
  </section>
</template>
