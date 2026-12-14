<script setup lang="ts">
import { useWorkspaceStore } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import { navigation, pages } from '@/utils/navigation'
import type { View } from '@/types/workspace'
import AppIcon from './AppIcon.vue'

const workspace = useWorkspaceStore()
const chat = useChatStore()
const emit = defineEmits<{ navigate: [page: View]; compose: []; settings: []; close: [] }>()
</script>
<template>
  <aside class="sidebar" aria-label="工作台侧栏">
    <div class="brand">
      <img src="/favicon.svg" width="33" height="33" alt="" />MedStatForge
      <button class="icon-button mobile-only" aria-label="关闭导航" @click="emit('close')">
        <AppIcon name="close" />
      </button>
    </div>
    <button
      class="new-chat"
      :disabled="!workspace.selected || chat.streaming"
      @click="emit('compose')"
      aria-keyshortcuts="Alt+n"
    >
      <AppIcon name="compose" :size="18" />新建对话<kbd>Alt N</kbd>
    </button>
    <nav class="navigation" aria-label="主导航">
      <section v-for="group in navigation" :key="group.label">
        <h2>{{ group.label }}</h2>
        <button
          v-for="page in group.items"
          :key="page"
          :aria-current="workspace.active === page ? 'page' : undefined"
          :disabled="!workspace.selected"
          @click="emit('navigate', page)"
        >
          <AppIcon :name="pages[page].icon" :size="19" />{{ pages[page].title }}
          <i
            v-if="page === 'runs' && workspace.runs.some((run) => run.status === 'running')"
            class="status-dot"
            title="有任务正在运行"
          />
        </button>
      </section>
    </nav>
    <div class="sidebar-end">
      <button
        class="trash-link"
        :aria-current="workspace.active === 'trash' ? 'page' : undefined"
        :disabled="!workspace.selected"
        @click="emit('navigate', 'trash')"
      >
        <AppIcon name="trash" :size="19" />回收站
      </button>
      <button class="preferences" aria-label="工作台设置" title="工作台设置" @click="emit('settings')">
        <span class="user-portrait" aria-hidden="true">研</span>
        <strong>本地研究者</strong><AppIcon name="settings" :size="18" />
      </button>
    </div>
  </aside>
</template>
