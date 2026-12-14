<script setup lang="ts">
import { computed, ref } from 'vue'
import { useWorkspaceStore } from '@/stores/workspace'
import type { Project } from '@/types/workspace'
import AppIcon from './AppIcon.vue'
import SheetDialog from './SheetDialog.vue'

const workspace = useWorkspaceStore()
const emit = defineEmits<{ close: [] }>()
const query = ref('')
const name = ref('')
const creating = ref(!workspace.projects.length)
const busy = ref(false)
const error = ref('')
const filtered = computed(() =>
  workspace.projects.filter((project) =>
    project.name.toLowerCase().includes(query.value.trim().toLowerCase()),
  ),
)
async function choose(project?: Project) {
  if (busy.value || (!project && !name.value.trim())) return
  busy.value = true
  error.value = ''
  try {
    if (!project) await workspace.createProject(name.value)
    else if (project.id !== workspace.selected?.id) await workspace.selectProject(project)
    emit('close')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '项目打开失败'
  } finally {
    busy.value = false
  }
}
function startProject() {
  creating.value = true
  error.value = ''
}
</script>
<template>
  <SheetDialog :title="creating ? '新建研究项目' : '切换项目'" :busy="busy" @close="emit('close')">
    <form v-if="creating" class="project-create" @submit.prevent="choose()">
      <label
        >项目名称<input v-model="name" placeholder="输入研究项目名称" maxlength="120" autofocus required
      /></label>
      <footer>
        <button
          class="secondary"
          type="button"
          :disabled="busy"
          @click="workspace.projects.length ? (creating = false) : emit('close')"
        >
          取消
        </button>
        <button class="primary" :disabled="busy || !name.trim()">
          {{ busy ? '正在创建…' : '创建项目' }}
        </button>
      </footer>
    </form>
    <template v-else>
      <label class="search-field"
        ><AppIcon name="search" :size="17" /><input
          v-model="query"
          autofocus
          type="search"
          placeholder="搜索项目"
          aria-label="搜索项目"
          @keydown.enter.prevent="filtered[0] && choose(filtered[0])"
      /></label>
      <div class="project-options">
        <button
          v-for="project in filtered"
          :key="project.id"
          type="button"
          :disabled="busy"
          :aria-current="project.id === workspace.selected?.id"
          @click="choose(project)"
        >
          <AppIcon name="project" :size="18" /><span>{{ project.name }}</span
          ><AppIcon v-if="project.id === workspace.selected?.id" name="check" :size="17" />
        </button>
        <p v-if="!filtered.length">没有匹配的项目</p>
      </div>
      <button class="create-project-action" :disabled="busy" @click="startProject">
        <AppIcon name="folderPlus" :size="18" />新建项目
      </button>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
  </SheetDialog>
</template>
