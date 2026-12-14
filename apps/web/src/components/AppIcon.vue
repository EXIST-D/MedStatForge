<script setup lang="ts">
import { appIcons, type AppIconName } from '@/utils/icons'

withDefaults(defineProps<{ name: AppIconName; size?: number | string; label?: string }>(), { size: 20 })
</script>

<template>
  <component
    :is="appIcons[name]"
    class="app-icon"
    :size="size"
    :stroke-width="1.8"
    :aria-hidden="label ? undefined : 'true'"
    :aria-label="label"
    :role="label ? 'img' : undefined"
  />
</template>
