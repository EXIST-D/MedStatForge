<script setup lang="ts">
import { computed } from 'vue'
import { appIcons, type AppIconName } from '@/utils/icons'
import iconSet from '@/assets/iconsax-free.json'

const props = withDefaults(defineProps<{
  name: AppIconName
  size?: number | string
  variant?: 'linear' | 'bulk'
  label?: string
}>(), { size: 20, variant: 'linear', label: '' })

const iconName = computed(() => appIcons[props.name])
const svg = computed(() => {
  const variants = iconSet[iconName.value as keyof typeof iconSet]
  const source = variants?.[props.variant] || variants?.linear || ''
  // The JSON is mechanically extracted from the pinned official Iconsax
  // package at build time. It is static project data, never user input.
  return source
    .replace(/<svg([^>]*)>/, (_match, attrs) => `<svg${attrs.replace(/\s(width|height)="[^"]*"/g, '')} width="${props.size}" height="${props.size}" focusable="false">`)
    .replace(/(fill|stroke)="(?!none)[^"]*"/g, '$1="currentColor"')
})
</script>

<template>
  <span class="app-icon" :aria-hidden="label ? undefined : 'true'" :aria-label="label || undefined" :role="label ? 'img' : undefined" v-html="svg" />
</template>
