<script setup lang="ts">
import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import AppIcon from '@/components/AppIcon.vue'
const workspace = useWorkspaceStore(); const { selected, datasets } = storeToRefs(workspace); const input = ref<HTMLInputElement | null>(null); const busy = ref(false)
async function upload(event: Event) { const file = (event.target as HTMLInputElement).files?.[0]; if (!file || !selected.value) return; busy.value = true; try { const form = new FormData(); form.append('file', file); await request(`/api/projects/${selected.value.id}/datasets/upload`, { method: 'POST', headers: {}, body: form }); await workspace.refreshCurrentProject(); workspace.notice = '数据已私有保存并规范化；此页面仅显示聚合盘点。' } catch (error) { workspace.notice = error instanceof Error ? error.message : '数据上传失败' } finally { busy.value = false; if (input.value) input.value.value = '' } }
</script>

<template>
  <section class="content-workspace"><header class="view-intro"><p class="panel-eyebrow">DATA EXPLORATION AGENT</p><h3>数据盘点</h3><p>先读取变量、缺失情况与样本量等聚合信息，再由研究者审阅统计方案。</p></header><section class="data-upload"><input ref="input" type="file" accept=".csv,.tsv,.txt,.dat,.xlsx,.json,.jsonl" @change="upload"><button type="button" @click="input?.click()"><AppIcon name="upload" :size="17" />上传研究数据</button><span><AppIcon name="validation" :size="16" />{{ busy ? '正在解析并生成数据盘点…' : '支持 CSV、TSV、TXT、DAT、XLSX、JSON、JSONL；数据不会逐行暴露给模型。' }}</span></section><div v-if="!datasets.length" class="blank-library"><AppIcon name="data" :size="22" />尚未上传数据。上传后可创建统计方案并调用 inspect / recommend。</div><article v-for="dataset in datasets" :key="dataset.id" class="dataset-card"><div><span class="file-type">{{ String(dataset.profile.source_format || 'csv').toUpperCase() }}</span><strong>{{ dataset.name }}</strong><small>{{ dataset.profile.rows }} 行 · {{ dataset.profile.columns }} 列 · 已规范化为内部 CSV</small></div><dl><div v-for="(value, key) in dataset.profile" :key="key"><dt>{{ key }}</dt><dd>{{ typeof value === 'object' ? '已盘点' : value }}</dd></div></dl></article></section>
</template>
