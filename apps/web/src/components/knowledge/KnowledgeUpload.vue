<script setup lang="ts">
import { ref } from 'vue'
import { useKnowledgeStore } from '@/stores/knowledge'
const props = defineProps<{ disabled?: boolean }>(); const emit = defineEmits<{ upload: [] }>()
const knowledge = useKnowledgeStore(); const input = ref<HTMLInputElement | null>(null); const dragging = ref(false)
function pick(file?: File) { if (file) knowledge.selectFile(file) }
function drop(event: DragEvent) { dragging.value = false; pick(event.dataTransfer?.files?.[0]) }
function change(event: Event) { pick((event.target as HTMLInputElement).files?.[0]) }
</script>

<template>
  <section class="upload-card"><div :class="['drop-zone', { dragging, selected: knowledge.selectedFile }]" @dragover.prevent="dragging = true" @dragleave.prevent="dragging = false" @drop.prevent="drop"><input ref="input" type="file" accept=".pdf,.docx,.xlsx,.xls,.html,.htm,.txt,.md,.csv,.py,.r" @change="change"><span class="upload-icon">↥</span><div><strong>{{ knowledge.selectedFile?.name || '拖放知识文件到这里' }}</strong><p>{{ knowledge.selectedFile ? `${Math.ceil(knowledge.selectedFile.size / 1024)} KB · 等待入库` : '支持 PDF、Word、Excel、HTML、文本、代码与量表说明' }}</p></div><button type="button" class="secondary" @click="input?.click()">选择文件</button></div><div class="upload-actions"><span>文件仅保存于当前项目，不会与其它项目共享。</span><button type="button" :disabled="disabled || !knowledge.selectedFile || knowledge.isUploading" @click="emit('upload')">{{ knowledge.isUploading ? '正在入库…' : '开始入库' }}</button></div></section>
</template>
