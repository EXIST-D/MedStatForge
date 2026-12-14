<script setup lang="ts">
import SheetDialog from '../SheetDialog.vue'
/**
 * Project recycle bin.  It is intentionally a lifecycle console rather than
 * a second knowledge/data browser: rows contain audit metadata only and no
 * source document text, previews, data rows or private filesystem paths.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { request } from '@/utils/api'
import AppIcon from '@/components/AppIcon.vue'
import type { TrashEntry, TrashPolicy } from '@/types/workspace'

type TrashResponse = { entries: TrashEntry[]; policy: TrashPolicy }

const workspace = useWorkspaceStore()
const { selected } = storeToRefs(workspace)
const entries = ref<TrashEntry[]>([])
const policy = ref<TrashPolicy>({
  permanent_confirmation: 'PERMANENTLY_DELETE',
  auto_purge_days: 0,
  automatic_purge_enabled: false,
})
const loading = ref(false)
const busyEntryId = ref('')
const showHistory = ref(false)
const confirmationTarget = ref<TrashEntry | 'all' | null>(null)
const confirmationText = ref('')
const removeDownstreamArtifacts = ref(false)
const error = ref('')

const visibleEntries = computed(() =>
  entries.value.filter((entry) => showHistory.value || !['purged', 'restored'].includes(entry.status)),
)
const pendingEntries = computed(() => entries.value.filter((entry) => entry.status === 'trashed'))
const canConfirmPurge = computed(() => confirmationText.value.trim() === policy.value.permanent_confirmation)

function objectLabel(type: TrashEntry['object_type']): string {
  return (
    {
      knowledge_resource: '知识资源',
      dataset: '数据集',
      dataset_folder: '数据文件夹',
      data_bundle: '数据包',
      composite_analysis_plan: '组合方案',
      analysis_plan: '统计方案',
    } as const
  )[type]
}
function objectIcon(type: TrashEntry['object_type']) {
  return (
    {
      knowledge_resource: 'knowledge',
      dataset: 'data',
      dataset_folder: 'project',
      data_bundle: 'workflow',
      composite_analysis_plan: 'workflow',
      analysis_plan: 'plan',
    } as const
  )[type]
}
function stateLabel(state: TrashEntry['status']): string {
  return (
    {
      trashed: '可恢复',
      restoring: '恢复中',
      restored: '已恢复',
      purging: '正在永久清除',
      purged: '已永久清除',
    } as const
  )[state]
}
function operationLabel(operation: string): string {
  return (
    ({ deindex: '移除检索投影', reindex: '恢复检索投影', purge: '清除私有存储' } as Record<string, string>)[
      operation
    ] || operation
  )
}
function formatTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', { hour12: false })
}
function dependencySummary(entry: TrashEntry): string[] {
  return Object.entries(entry.dependencies)
    .filter(([, count]) => count > 0)
    .map(
      ([key, count]) =>
        `${({ chunk_count: '分块', image_asset_count: '图像证据', data_bundle_count: '数据包引用', analysis_plan_count: '统计方案', reproduction_plan_count: '复现映射', dataset_count: '数据集', member_count: '成员', composite_plan_count: '组合方案', run_count: '运行' } as Record<string, string>)[key] || key} ${count}`,
    )
}

async function load() {
  if (!selected.value) return
  loading.value = true
  error.value = ''
  try {
    const result = await request<TrashResponse>(
      `/api/projects/${selected.value.id}/trash?include_history=${showHistory.value}`,
    )
    entries.value = result.entries
    policy.value = result.policy
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '无法读取回收站'
  } finally {
    loading.value = false
  }
}

async function restore(entry: TrashEntry) {
  if (!selected.value || busyEntryId.value) return
  busyEntryId.value = entry.id
  error.value = ''
  try {
    await request(`/api/projects/${selected.value.id}/trash/${entry.id}/restore`, { method: 'POST' })
    await Promise.all([load(), workspace.refreshCurrentProject()])
    workspace.notice = `已恢复“${entry.display_name}”。${entry.object_type === 'knowledge_resource' ? '检索投影将由 Worker 异步恢复。' : ''}`
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '恢复失败'
  } finally {
    busyEntryId.value = ''
  }
}

function openPurge(target: TrashEntry | 'all') {
  confirmationTarget.value = target
  confirmationText.value = ''
  removeDownstreamArtifacts.value = false
  error.value = ''
}
function closePurge() {
  confirmationTarget.value = null
  confirmationText.value = ''
  removeDownstreamArtifacts.value = false
}
async function confirmPurge() {
  if (!selected.value || !confirmationTarget.value || !canConfirmPurge.value || busyEntryId.value) return
  const target = confirmationTarget.value
  busyEntryId.value = target === 'all' ? '__all__' : target.id
  try {
    const body = JSON.stringify({
      confirmation: policy.value.permanent_confirmation,
      remove_downstream_artifacts: removeDownstreamArtifacts.value,
    })
    if (target === 'all') {
      await request(`/api/projects/${selected.value.id}/trash/empty`, { method: 'POST', body })
    } else {
      await request(`/api/projects/${selected.value.id}/trash/${target.id}/purge`, { method: 'POST', body })
    }
    closePurge()
    await Promise.all([load(), workspace.refreshCurrentProject()])
    workspace.notice =
      target === 'all'
        ? '已请求永久清空当前回收站；Worker 正在执行私有存储清理。'
        : `已请求永久清除“${target.display_name}”；Worker 正在执行清理。`
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '永久清除请求失败'
  } finally {
    busyEntryId.value = ''
  }
}

watch(
  () => selected.value?.id,
  () => {
    entries.value = []
    void load()
  },
)
watch(showHistory, () => {
  void load()
})
onMounted(() => {
  void load()
})
</script>

<template>
  <section class="content-workspace trash-workspace">
    <header class="page-actions">
      <button type="button" class="secondary" :disabled="loading" @click="load">
        <AppIcon name="refresh" :size="16" />{{ loading ? '刷新中…' : '刷新' }}
      </button>
      <button
        type="button"
        class="trash-empty-button"
        :disabled="!pendingEntries.length || !!busyEntryId"
        @click="openPurge('all')"
      >
        <AppIcon name="delete" :size="16" />永久清空
      </button>
    </header>

    <section class="trash-policy" aria-label="回收站规则">
      <AppIcon name="shield" :size="18" />
      <p>
        移入回收站后可恢复。{{
          policy.automatic_purge_enabled
            ? `系统会在 ${policy.auto_purge_days} 天后自动请求清理。`
            : '当前未开启自动清除。'
        }}
      </p>
    </section>

    <div class="trash-toolbar">
      <span>{{ pendingEntries.length }} 项可恢复对象</span>
      <label class="trash-history-toggle"
        ><input v-model="showHistory" type="checkbox" />显示已恢复 / 已清除记录</label
      >
    </div>
    <p v-if="error" class="trash-error" role="alert"><AppIcon name="warning" :size="16" />{{ error }}</p>

    <section v-if="!visibleEntries.length && !loading" class="trash-empty-state">
      <AppIcon name="delete" :size="28" />
      <h3>回收站为空</h3>
      <p>删除知识资源、数据集、数据包或统计方案后，可以在这里恢复或永久清除。</p>
    </section>
    <section v-else class="trash-list" aria-label="回收站对象列表">
      <article v-for="entry in visibleEntries" :key="entry.id" class="trash-entry">
        <div class="trash-entry-icon"><AppIcon :name="objectIcon(entry.object_type)" :size="18" /></div>
        <div class="trash-entry-main">
          <div class="trash-entry-title">
            <span>{{ objectLabel(entry.object_type) }}</span
            ><strong>{{ entry.display_name }}</strong
            ><em :class="entry.status">{{ stateLabel(entry.status) }}</em>
          </div>
          <p>
            移入时间：{{ formatTime(entry.deleted_at)
            }}<template v-if="entry.purge_after"> · 自动清除：{{ formatTime(entry.purge_after) }}</template>
          </p>
          <div v-if="dependencySummary(entry).length" class="trash-dependencies">
            <span v-for="item in dependencySummary(entry)" :key="item">{{ item }}</span>
          </div>
          <div v-if="entry.operations.length" class="trash-operations">
            <span
              v-for="operation in entry.operations"
              :key="`${operation.operation}-${operation.status}`"
              :class="operation.status"
              >{{ operationLabel(operation.operation) }} ·
              {{
                operation.status === 'completed'
                  ? '完成'
                  : operation.status === 'deferred'
                    ? '等待索引服务'
                    : operation.status === 'failed'
                      ? '失败'
                      : '处理中'
              }}</span
            >
          </div>
        </div>
        <div class="trash-entry-actions">
          <button
            v-if="entry.status === 'trashed'"
            type="button"
            class="secondary"
            :disabled="Boolean(busyEntryId)"
            @click="restore(entry)"
          >
            <AppIcon name="refresh" :size="15" />恢复
          </button>
          <button
            v-if="entry.status === 'trashed'"
            type="button"
            class="trash-purge-button"
            :disabled="Boolean(busyEntryId)"
            @click="openPurge(entry)"
          >
            <AppIcon name="delete" :size="15" />永久清除
          </button>
        </div>
      </article>
    </section>

    <SheetDialog
      v-if="confirmationTarget"
      class="trash-confirmation"
      :busy="!!busyEntryId"
      :title="confirmationTarget === 'all' ? '永久清空回收站' : '永久清除对象'"
      @close="closePurge"
    >
      <p v-if="error" role="alert">{{ error }}</p>
      <p>
        项目文件和相关索引将被永久删除，操作无法撤销。{{
          confirmationTarget !== 'all'
            ? `目标：${confirmationTarget.display_name}`
            : `当前将处理 ${pendingEntries.length} 项可恢复对象。`
        }}
      </p>
      <label
        ><span
          >输入 <code>{{ policy.permanent_confirmation }}</code> 以确认</span
        ><input v-model="confirmationText" autocomplete="off" :placeholder="policy.permanent_confirmation"
      /></label>
      <label class="trash-downstream-option"
        ><input v-model="removeDownstreamArtifacts" type="checkbox" /><span
          >同时清除由相关数据集 / 方案派生的结果制品与长期记忆投影（不可恢复）</span
        ></label
      >
      <div class="trash-confirmation-actions">
        <button type="button" class="secondary" :disabled="Boolean(busyEntryId)" @click="closePurge">
          取消</button
        ><button
          type="button"
          class="trash-purge-button"
          :disabled="!canConfirmPurge || Boolean(busyEntryId)"
          @click="confirmPurge"
        >
          {{ busyEntryId ? '正在提交…' : '确认永久清除' }}
        </button>
      </div>
    </SheetDialog>
  </section>
</template>
