<script setup lang="ts">
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import AppIcon from '@/components/AppIcon.vue'
import DataBundleWorkspace from './DataBundleWorkspace.vue'
import { datasetInventoryDetails, datasetInventoryType, nextExpandedDatasetId } from './dataInventoryModel'
import { datasetFolderGroups } from './dataFolderModel'
import type { DatasetFolder } from '@/types/workspace'

const workspace = useWorkspaceStore()
const { selected, datasets, datasetFolders } = storeToRefs(workspace)
const input = ref<HTMLInputElement | null>(null)
const busy = ref(false)
const selectedFile = ref<File | null>(null)
const sourceName = ref('')
const uploadError = ref('')
const viewMode = ref<'datasets' | 'bundles'>('datasets')
const expandedDatasetId = ref('')
const activeFolderId = ref('__all__')
const draggingDatasetId = ref('')
const dropTargetFolderId = ref<string | null>(null)
const folderEditor = ref<'create' | 'rename' | null>(null)
const folderName = ref('')
const folderError = ref('')
const folderBusy = ref(false)
const acceptedDatasetTypes =
  '.csv,.tsv,.tab,.txt,.dat,.psv,.json,.jsonl,.ndjson,.xlsx,.xls,.xlsm,.xlsb,.ods,.parquet,.pq,.feather,.arrow,.ipc,.orc,.sav,.zsav,.por,.dta,.sas7bdat,.s7bdat,.xpt,.rds,.rda,.rdata,.arff,.sqlite,.sqlite3,.db,.html,.htm,.xml,.avro,.gz'

const folderGroups = computed(() => datasetFolderGroups(datasetFolders.value, datasets.value))
const activeFolder = computed(
  () => datasetFolders.value.find((folder) => folder.id === activeFolderId.value) || null,
)
const activeGroup = computed(
  () => folderGroups.value.find((group) => group.id === activeFolderId.value) || folderGroups.value[0],
)
const query = ref('')
const visibleDatasets = computed(() => {
  const matches = datasets.value.filter((d) =>
    d.name.toLowerCase().includes(query.value.trim().toLowerCase()),
  )
  if (activeFolderId.value === '__all__') return matches
  const ids = new Set(activeGroup.value?.datasetIds || [])
  return matches.filter((dataset) => ids.has(dataset.id))
})

function chooseFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  selectedFile.value = file
  sourceName.value = ''
  uploadError.value = ''
  void uploadSelectedFile()
}

async function uploadSelectedFile() {
  const file = selectedFile.value
  if (!file || !selected.value || busy.value) return
  busy.value = true
  uploadError.value = ''
  try {
    const form = new FormData()
    form.append('file', file)
    if (sourceName.value.trim()) form.append('source_name', sourceName.value.trim())
    if (activeFolder.value) form.append('folder_id', activeFolder.value.id)
    await request(`/api/projects/${selected.value.id}/datasets/upload`, {
      method: 'POST',
      headers: {},
      body: form,
    })
    await workspace.refreshCurrentProject()
    workspace.notice = activeFolder.value
      ? `数据已保存至“${activeFolder.value.name}”。`
      : '数据已保存至当前项目。'
    selectedFile.value = null
    sourceName.value = ''
  } catch (error) {
    uploadError.value = error instanceof Error ? error.message : '数据上传失败'
    workspace.notice = uploadError.value
  } finally {
    busy.value = false
    if (input.value) input.value.value = ''
  }
}

function toggleDataset(datasetId: string) {
  expandedDatasetId.value = nextExpandedDatasetId(expandedDatasetId.value, datasetId)
}

function selectFolder(folderId: string) {
  activeFolderId.value = folderId
  query.value = ''
  expandedDatasetId.value = ''
}

function beginFolderCreate() {
  folderEditor.value = 'create'
  folderName.value = ''
  folderError.value = ''
}

function beginFolderRename() {
  if (!activeFolder.value) return
  folderEditor.value = 'rename'
  folderName.value = activeFolder.value.name
  folderError.value = ''
}

async function deleteActiveFolder() {
  const folder = activeFolder.value
  if (!selected.value || !folder || folderBusy.value) return
  const warning =
    folder.dataset_count > 0
      ? `将“${folder.name}”移入回收站？其中 ${folder.dataset_count} 个数据集会保持在项目中并暂时显示为“未分类”；恢复文件夹后会回到原分类。`
      : `将空文件夹“${folder.name}”移入回收站？`
  if (!window.confirm(warning)) return
  folderBusy.value = true
  try {
    await request(`/api/projects/${selected.value.id}/dataset-folders/${folder.id}`, { method: 'DELETE' })
    await workspace.refreshCurrentProject()
    selectFolder('__all__')
    workspace.notice = `“${folder.name}”已移入回收站；数据文件没有被删除。`
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '无法删除数据文件夹'
  } finally {
    folderBusy.value = false
  }
}

async function deleteDataset(datasetId: string) {
  const dataset = datasets.value.find((item) => item.id === datasetId)
  if (!selected.value || !dataset || busy.value) return
  if (
    !window.confirm(
      `将“${dataset.name}”移入项目回收站？它会立即退出 Agent、数据包和统计执行范围，之后可以恢复。`,
    )
  )
    return
  busy.value = true
  try {
    await request(`/api/projects/${selected.value.id}/datasets/${dataset.id}`, { method: 'DELETE' })
    if (expandedDatasetId.value === dataset.id) expandedDatasetId.value = ''
    await workspace.refreshCurrentProject()
    workspace.notice = `数据集“${dataset.name}”已移入回收站。`
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '移入回收站失败'
  } finally {
    busy.value = false
  }
}

function cancelFolderEditor() {
  folderEditor.value = null
  folderName.value = ''
  folderError.value = ''
}

async function saveFolder() {
  if (!selected.value || !folderName.value.trim() || !folderEditor.value || folderBusy.value) return
  folderBusy.value = true
  folderError.value = ''
  try {
    if (folderEditor.value === 'create') {
      const response = await request<{ folder: DatasetFolder }>(
        `/api/projects/${selected.value.id}/dataset-folders`,
        {
          method: 'POST',
          body: JSON.stringify({ name: folderName.value.trim() }),
        },
      )
      await workspace.refreshCurrentProject()
      selectFolder(response.folder.id)
      workspace.notice = `已创建数据文件夹“${response.folder.name}”。`
    } else if (activeFolder.value) {
      const response = await request<{ folder: DatasetFolder }>(
        `/api/projects/${selected.value.id}/dataset-folders/${activeFolder.value.id}`,
        {
          method: 'PATCH',
          body: JSON.stringify({ name: folderName.value.trim() }),
        },
      )
      await workspace.refreshCurrentProject()
      workspace.notice = `文件夹已重命名为“${response.folder.name}”。`
    }
    cancelFolderEditor()
  } catch (error) {
    folderError.value = error instanceof Error ? error.message : '无法保存文件夹'
  } finally {
    folderBusy.value = false
  }
}

function startDatasetDrag(event: DragEvent, datasetId: string) {
  draggingDatasetId.value = datasetId
  event.dataTransfer?.setData('text/plain', datasetId)
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move'
}

function endDatasetDrag() {
  draggingDatasetId.value = ''
  dropTargetFolderId.value = null
}

function dragOverFolder(event: DragEvent, folderId: string) {
  if (!draggingDatasetId.value) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  dropTargetFolderId.value = folderId
}

async function dropDataset(event: DragEvent, folderId: string) {
  event.preventDefault()
  const datasetId = event.dataTransfer?.getData('text/plain') || draggingDatasetId.value
  endDatasetDrag()
  if (!datasetId || !selected.value) return
  const dataset = datasets.value.find((item) => item.id === datasetId)
  if (!dataset || (dataset.folder_id || '') === folderId) return
  try {
    await request(`/api/projects/${selected.value.id}/datasets/${datasetId}/folder`, {
      method: 'PUT',
      body: JSON.stringify({ folder_id: folderId || null }),
    })
    await workspace.refreshCurrentProject()
    const destination = datasetFolders.value.find((folder) => folder.id === folderId)?.name || '未分类'
    workspace.notice = `“${dataset.name}”已归入“${destination}”。`
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '无法移动数据集'
  }
}

async function assignDatasetFolder(datasetId: string, folderId: string) {
  if (!selected.value) return
  const dataset = datasets.value.find((item) => item.id === datasetId)
  if (!dataset || (dataset.folder_id || '') === folderId) return
  try {
    await request(`/api/projects/${selected.value.id}/datasets/${datasetId}/folder`, {
      method: 'PUT',
      body: JSON.stringify({ folder_id: folderId || null }),
    })
    await workspace.refreshCurrentProject()
    workspace.notice = `“${dataset.name}”已更新归类。`
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '无法更新数据集归类'
  }
}
</script>

<template>
  <section class="content-workspace data-inventory-workspace">
    <header class="data-workspace-toolbar">
      <nav class="data-workspace-tabs" aria-label="数据工作区">
        <button type="button" :aria-pressed="viewMode === 'datasets'" @click="viewMode = 'datasets'">
          <AppIcon name="data" :size="16" />数据集
        </button>
        <button type="button" :aria-pressed="viewMode === 'bundles'" @click="viewMode = 'bundles'">
          <AppIcon name="workflow" :size="16" />数据包与组合
        </button>
      </nav>

      <div class="page-actions">
        <input ref="input" hidden type="file" :accept="acceptedDatasetTypes" @change="chooseFile" />
        <button type="button" class="dataset-upload-button" :disabled="busy" @click="input?.click()">
          <AppIcon :name="busy ? 'running' : 'upload'" :size="17" />{{ busy ? '正在入库…' : '上传研究数据' }}
        </button>
      </div>
    </header>

    <DataBundleWorkspace v-if="viewMode === 'bundles'" />

    <template v-else>
      <section v-if="selectedFile && uploadError" class="source-selection" aria-live="polite">
        <div>
          <AppIcon name="review" :size="17" /><strong>需要确认数据表</strong>
          <p>{{ uploadError }}</p>
        </div>
        <label
          >工作表 / 数据表名称（仅多表文件需要）<input
            v-model="sourceName"
            type="text"
            placeholder="例如 follow_up"
        /></label>
        <button type="button" :disabled="busy || !sourceName.trim()" @click="uploadSelectedFile">
          按此名称重新解析
        </button>
      </section>

      <div
        v-if="!datasets.length && !datasetFolders.length && !folderEditor && !uploadError"
        class="data-inventory-empty"
      >
        <AppIcon name="data" :size="34" />
        <h3>上传第一份研究数据</h3>
        <p>支持 CSV、Excel、SPSS、R 等格式。盘点只展示汇总信息。</p>
        <button class="text-action" @click="beginFolderCreate">
          <AppIcon name="folderPlus" :size="16" />新建文件夹
        </button>
      </div>
      <section v-else class="dataset-organizer">
        <aside class="dataset-folder-rail" aria-label="数据文件夹">
          <div class="dataset-folder-rail-heading">
            <span>数据文件夹</span
            ><button type="button" class="folder-create-button" @click="beginFolderCreate">
              <AppIcon name="add" :size="16" />新建
            </button>
          </div>
          <button
            type="button"
            :class="['dataset-folder-item', { active: activeFolderId === '__all__' }]"
            @click="selectFolder('__all__')"
          >
            <span class="dataset-folder-marker"><AppIcon name="data" :size="15" /></span
            ><strong>全部数据</strong><small>{{ datasets.length }}</small>
          </button>
          <button
            v-for="group in folderGroups"
            :key="group.id || 'unclassified'"
            type="button"
            :class="[
              'dataset-folder-item',
              { active: activeFolderId === group.id, 'is-drop-target': dropTargetFolderId === group.id },
            ]"
            @click="selectFolder(group.id)"
            @dragover="dragOverFolder($event, group.id)"
            @dragleave="dropTargetFolderId = null"
            @drop="dropDataset($event, group.id)"
          >
            <span class="dataset-folder-marker"
              ><AppIcon :name="group.id ? 'project' : 'data'" :size="15"
            /></span>
            <strong>{{ group.name }}</strong
            ><small>{{ group.datasetIds.length }}</small>
          </button>
          <form v-if="folderEditor" class="folder-name-editor" @submit.prevent="saveFolder">
            <label
              >{{ folderEditor === 'create' ? '文件夹名称' : '新名称'
              }}<input v-model="folderName" maxlength="120" autofocus
            /></label>
            <p v-if="folderError" role="alert">{{ folderError }}</p>
            <div>
              <button type="submit" :disabled="folderBusy || !folderName.trim()">
                {{ folderBusy ? '保存中…' : '保存' }}</button
              ><button type="button" @click="cancelFolderEditor">取消</button>
            </div>
          </form>
        </aside>

        <section class="dataset-inventory-panel">
          <header class="dataset-panel-heading">
            <div>
              <h3>{{ activeFolder?.name || (activeFolderId === '__all__' ? '全部数据' : '未分类数据') }}</h3>
              <p>{{ visibleDatasets.length }} 个数据集</p>
            </div>
            <label v-if="datasets.length" class="search-field"
              ><AppIcon name="search" :size="16" /><input
                type="search"
                v-model="query"
                aria-label="搜索数据集"
                placeholder="搜索数据集"
            /></label>
            <div v-if="activeFolder" class="folder-actions">
              <button type="button" class="folder-rename-button" @click="beginFolderRename">
                <AppIcon name="settings" :size="15" />重命名</button
              ><button
                type="button"
                class="folder-delete-button"
                :disabled="folderBusy"
                @click="deleteActiveFolder"
              >
                <AppIcon name="delete" :size="15" />移入回收站
              </button>
            </div>
          </header>
          <div v-if="!visibleDatasets.length" class="data-inventory-empty">
            <AppIcon name="data" :size="25" />
            <p>
              {{
                query
                  ? '没有匹配的数据集'
                  : activeFolder
                    ? '此文件夹尚无数据集'
                    : activeFolderId === '__all__'
                      ? '尚未上传研究数据'
                      : '尚未上传未分类数据'
              }}
            </p>
          </div>
          <section v-else class="dataset-inventory" aria-label="已上传数据集">
            <div class="dataset-inventory-heading" aria-hidden="true">
              <span>类型</span><span>数据集</span><span>查看详情</span>
            </div>
            <article
              v-for="dataset in visibleDatasets"
              :key="dataset.id"
              :class="[
                'dataset-inventory-row',
                {
                  expanded: expandedDatasetId === dataset.id,
                  'is-dragging': draggingDatasetId === dataset.id,
                },
              ]"
            >
              <button
                type="button"
                class="dataset-inventory-summary"
                draggable="true"
                :aria-expanded="expandedDatasetId === dataset.id"
                :aria-controls="`dataset-details-${dataset.id}`"
                @click="toggleDataset(dataset.id)"
                @dragstart="startDatasetDrag($event, dataset.id)"
                @dragend="endDatasetDrag"
              >
                <span class="dataset-format-badge">{{ datasetInventoryType(dataset.profile) }}</span>
                <strong
                  >{{ dataset.name
                  }}<small
                    >{{ dataset.profile.rows.toLocaleString() }} 行 · {{ dataset.profile.columns }} 列</small
                  ></strong
                >
                <span class="dataset-disclosure"
                  >{{ expandedDatasetId === dataset.id ? '收起' : '展开' }}
                  <span aria-hidden="true">{{ expandedDatasetId === dataset.id ? '−' : '+' }}</span></span
                >
              </button>

              <div
                v-if="expandedDatasetId === dataset.id"
                :id="`dataset-details-${dataset.id}`"
                class="dataset-inventory-details"
              >
                <dl>
                  <div v-for="detail in datasetInventoryDetails(dataset.profile)" :key="detail.label">
                    <dt>{{ detail.label }}</dt>
                    <dd>{{ detail.value }}</dd>
                  </div>
                </dl>
                <div class="dataset-detail-side">
                  <label class="dataset-folder-assignment"
                    >所在文件夹<select
                      :value="dataset.folder_id || ''"
                      @change="assignDatasetFolder(dataset.id, ($event.target as HTMLSelectElement).value)"
                    >
                      <option value="">未分类</option>
                      <option v-for="folder in datasetFolders" :key="folder.id" :value="folder.id">
                        {{ folder.name }}
                      </option>
                    </select></label
                  >
                  <div v-if="dataset.profile.variables?.length" class="dataset-variable-summary">
                    <span>变量概览</span>
                    <p>
                      {{
                        dataset.profile.variables
                          .slice(0, 8)
                          .map((variable) => variable.name)
                          .join(' · ')
                      }}<template v-if="dataset.profile.variables.length > 8">
                        · 等 {{ dataset.profile.variables.length }} 个变量</template
                      >
                    </p>
                  </div>
                  <button
                    type="button"
                    class="dataset-trash-button"
                    :disabled="busy"
                    @click="deleteDataset(dataset.id)"
                  >
                    <AppIcon name="delete" :size="15" />移入回收站
                  </button>
                </div>
              </div>
            </article>
          </section>
        </section>
      </section>
    </template>
  </section>
</template>
