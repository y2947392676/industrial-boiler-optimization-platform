<script setup lang="ts">
// Alarm priority: colour plus shape plus text, so it reads without colour vision.
defineProps<{ priority: 'high' | 'medium' | 'low' }>()
</script>

<template>
  <span class="priority" :class="priority">
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
      <path v-if="priority === 'high'" d="M6 1 L11 10.5 H1 Z" />
      <rect v-else-if="priority === 'medium'" x="2" y="2" width="8" height="8" transform="rotate(45 6 6)" />
      <circle v-else cx="6" cy="6" r="4.2" />
    </svg>
    {{ $t('priority.' + priority) }}
  </span>
</template>

<style scoped>
.priority { display: inline-flex; align-items: center; gap: 6px; font-size: var(--fs-meta); font-weight: 600; padding: 2px 8px; border-radius: var(--radius-sm); white-space: nowrap; }
.priority svg { fill: currentColor; }
.high { color: var(--alarm-high); background: var(--alarm-high-soft); }
.medium { color: var(--alarm-medium); background: var(--alarm-medium-soft); }
.low { color: var(--alarm-low); background: var(--alarm-low-soft); }
</style>
