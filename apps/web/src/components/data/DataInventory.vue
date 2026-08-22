<script setup lang="ts">
import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import AppIcon from '@/components/AppIcon.vue'
import DataBundleWorkspace from './DataBundleWorkspace.vue'

const workspace = useWorkspaceStore()
const { selected, datasets } = storeToRefs(workspace)
const input = ref<HTMLInputElement | null>(null)
const busy = ref(false)
const selectedFile = ref<File | null>(null)
const sourceName = ref('')
const uploadError = ref('')
const viewMode = ref<'datasets' | 'bundles'>('datasets')
const acceptedDatasetTypes = '.csv,.tsv,.tab,.txt,.dat,.psv,.json,.jsonl,.ndjson,.xlsx,.xls,.xlsm,.xlsb,.ods,.parquet,.pq,.feather,.arrow,.ipc,.orc,.sav,.zsav,.por,.dta,.sas7bdat,.s7bdat,.xpt,.rds,.rda,.rdata,.arff,.sqlite,.sqlite3,.db,.html,.htm,.xml,.avro,.gz'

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
    await request(`/api/projects/${selected.value.id}/datasets/upload`, { method: 'POST', headers: {}, body: form })
    await workspace.refreshCurrentProject()
    workspace.notice = '数据已私有保存并规范化；此页面仅显示聚合盘点。'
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
</script>

<template>
  <section class="content-workspace">
    <header class="view-intro">
      <p class="panel-eyebrow">DATA EXPLORATION AGENT</p>
      <h3>数据盘点</h3>
      <p>先读取变量、缺失情况与样本量等聚合信息，再由研究者审阅统计方案。</p>
    </header>

    <nav class="data-workspace-tabs" aria-label="数据工作区">
      <button type="button" :class="{ active: viewMode === 'datasets' }" @click="viewMode = 'datasets'"><AppIcon name="data" :size="16" />原子数据集</button>
      <button type="button" :class="{ active: viewMode === 'bundles' }" @click="viewMode = 'bundles'"><AppIcon name="workflow" :size="16" />数据包与组合方案</button>
    </nav>

    <DataBundleWorkspace v-if="viewMode === 'bundles'" />

    <template v-else>
    <section class="data-upload">
      <input ref="input" type="file" :accept="acceptedDatasetTypes" @change="chooseFile">
      <button type="button" :disabled="busy" @click="input?.click()"><AppIcon name="upload" :size="17" />上传研究数据</button>
      <span><AppIcon name="validation" :size="16" />{{ busy ? '正在安全解析、规范化并生成数据盘点…' : 'Excel、SPSS、Stata、SAS、R、Parquet 等常见表格均可上传；数据不会逐行暴露给模型。' }}</span>
    </section>

    <section v-if="selectedFile && uploadError" class="source-selection" aria-live="polite">
      <div><AppIcon name="review" :size="17" /><strong>需要确认数据表</strong><p>{{ uploadError }}</p></div>
      <label>工作表 / 数据表名称（仅多表 Excel、R、SQLite、HTML 文件需要）<input v-model="sourceName" type="text" placeholder="例如 follow_up"></label>
      <button type="button" :disabled="busy || !sourceName.trim()" @click="uploadSelectedFile">按此名称重新解析</button>
    </section>

    <p class="format-catalog">文本：CSV / TSV / DAT / JSON；表格：XLSX / XLS / XLSB / ODS；统计软件：SPSS / Stata / SAS / R；列式：Parquet / Feather / Arrow / ORC / Avro；另支持 ARFF、SQLite、HTML/XML 与 CSV.GZ。</p>

    <div v-if="!datasets.length" class="blank-library"><AppIcon name="data" :size="22" />尚未上传数据。上传后可创建统计方案并调用 inspect / recommend。</div>
    <article v-for="dataset in datasets" :key="dataset.id" class="dataset-card">
      <div>
        <span class="file-type">{{ String(dataset.profile.source_format || 'csv').toUpperCase() }}</span>
        <strong>{{ dataset.name }}</strong>
        <small>{{ dataset.profile.rows }} 行 · {{ dataset.profile.columns }} 列 · 已规范化为内部 CSV<span v-if="dataset.profile.source_name"> · {{ dataset.profile.source_name }}</span></small>
      </div>
      <dl><div v-for="(value, key) in dataset.profile" :key="key"><dt>{{ key }}</dt><dd>{{ typeof value === 'object' ? '已盘点' : value }}</dd></div></dl>
    </article>
    </template>
  </section>
</template>
