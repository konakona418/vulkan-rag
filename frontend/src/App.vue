<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { NConfigProvider, NMessageProvider, darkTheme, zhCN } from 'naive-ui'
import ChatWorkspace from './ChatWorkspace.vue'

type Theme = 'system' | 'light' | 'dark'
const preference = ref<Theme>((localStorage.getItem('vulkan-theme') as Theme) || 'system')
const media = window.matchMedia('(prefers-color-scheme: dark)')
const systemDark = ref(media.matches)
const isDark = computed(() => preference.value === 'dark' || (preference.value === 'system' && systemDark.value))
function changed(e: MediaQueryListEvent) { systemDark.value = e.matches }
onMounted(() => media.addEventListener('change', changed))
onUnmounted(() => media.removeEventListener('change', changed))
watch([isDark, preference], () => {
  document.documentElement.dataset.theme = isDark.value ? 'dark' : 'light'
  localStorage.setItem('vulkan-theme', preference.value)
}, { immediate: true })
const overrides = computed(() => ({ common: {
  primaryColor: isDark.value ? '#ededed' : '#252525',
  primaryColorHover: isDark.value ? '#ffffff' : '#484848',
  primaryColorPressed: isDark.value ? '#cccccc' : '#111111',
  successColor: isDark.value ? '#ededed' : '#252525', borderRadius: '8px',
  fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans SC", sans-serif',
} }))
</script>

<template>
  <NConfigProvider :theme="isDark ? darkTheme : null" :theme-overrides="overrides" :locale="zhCN">
    <NMessageProvider placement="top-right">
      <ChatWorkspace v-model:theme="preference" />
    </NMessageProvider>
  </NConfigProvider>
</template>
