<script setup lang="ts">
import { computed, ref } from 'vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import AppIcon from '@/components/AppIcon.vue'
const props = defineProps<{ disabled?: boolean }>()
const emit = defineEmits<{ upload: [] }>()
const knowledge = useKnowledgeStore()
const input = ref<HTMLInputElement | null>(null)
const collapsed = ref(false)
const completed = computed(() => knowledge.activeJob?.steps.filter((step) => step.status === 'completed').length || 0)
const activeStep = computed(() => knowledge.activeJob?.steps.find((step) => step.status === 'running'))
function select(file?: File) { if (file) knowledge.selectFile(file) }
function drop(event: DragEvent) { select(event.dataTransfer?.files?.[0]) }
function size(value?: number) { if (!value) return ''; return value < 1024 * 1024 ? `${Math.max(1, Math.round(value / 1024))} KB` : `${(value / 1024 / 1024).toFixed(1)} MB` }
</script>


<template>
  <section class="upload-section"><div class="upload-section-head"><span class="upload-title-icon"><AppIcon name="upload" :size="21" /></span><div><h2>快速入库</h2><p>解析结构、三级分块并写入混合索引。</p></div></div><input ref="input" hidden type="file" accept=".pdf,.doc,.docx,.xls,.xlsx,.html,.htm,.txt,.md,.csv,.py,.r" @change="select(($event.target as HTMLInputElement).files?.[0])"><button type="button" class="upload-dropzone" @click="input?.click()" @dragover.prevent @drop.prevent="drop"><span class="dropzone-icon"><AppIcon name="upload" :size="23" /></span><strong>{{ knowledge.selectedFile?.name || '拖放文件到这里' }}</strong><span>{{ knowledge.selectedFile ? size(knowledge.selectedFile.size) : '或点击选择 PDF、Word、Excel、HTML 文件' }}</span></button><div v-if="knowledge.selectedFile" class="selected-file"><span class="selected-file-icon"><AppIcon name="document" :size="18" /></span><span class="selected-file-copy"><strong>{{ knowledge.selectedFile.name }}</strong><small>{{ size(knowledge.selectedFile.size) }} · {{ knowledge.isUploading ? '正在处理' : knowledge.activeJob?.status === 'failed' ? '上传失败，请查看下方原因' : '等待上传' }}</small></span><button type="button" class="btn-primary" :disabled="disabled || knowledge.isUploading" @click="emit('upload')"><AppIcon name="upload" :size="16" />{{ knowledge.isUploading ? '处理中' : '开始上传' }}</button></div><div v-if="knowledge.activeJob" :class="['upload-progress', { collapsed, failed: knowledge.activeJob.status === 'failed' }]" :key="`${knowledge.activeJob.job_id}-${knowledge.activeJob.updated_at || knowledge.activeJob.status}`"><button type="button" class="upload-progress-header" @click="collapsed = !collapsed"><span><strong>{{ knowledge.activeJob.status === 'completed' ? `成功上传并处理 ${knowledge.activeJob.filename}` : activeStep?.message || knowledge.activeJob.message || '上传进度' }}</strong><small>{{ completed }} / {{ knowledge.activeJob.steps.length }} 个阶段完成</small></span><span class="upload-toggle">{{ collapsed ? '展开' : '收起' }} <AppIcon :name="collapsed ? 'expand' : 'collapse'" :size="14" /></span></button><div v-show="!collapsed" class="upload-step-list"><div v-for="step in knowledge.activeJob.steps" :key="step.key" :class="['upload-step', `upload-step-${step.status}`]"><div class="upload-step-header"><span class="upload-step-label"><i><AppIcon :name="step.status === 'completed' ? 'success' : step.status === 'running' ? 'running' : step.status === 'failed' ? 'failure' : 'pending'" :size="14" /></i>{{ step.label }}</span><b class="upload-step-percent">{{ step.percent }}%</b></div><div class="upload-step-bar"><div :style="{ width: `${step.percent}%` }"></div></div><small v-if="step.message" class="upload-step-message">{{ step.message }}</small></div></div></div><div class="upload-pipeline-note"><div><span>01</span><p><strong>结构解析</strong><small>识别章节、表格与页面</small></p></div><div><span>02</span><p><strong>三级分块</strong><small>保留父子上下文关系</small></p></div><div><span>03</span><p><strong>混合索引</strong><small>Dense + BM25 同步写入</small></p></div></div></section>
</template>
