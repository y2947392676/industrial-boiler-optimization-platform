<script setup lang="ts">
// Data freshness from the backend. Only "fresh" may read as live; stale and unknown look dimmed with a dashed edge.
import { computed } from 'vue'
const props = defineProps<{ status?: string | null }>()
const known = ['fresh', 'stale', 'historical', 'simulated', 'paused', 'no_data', 'clock_skew', 'replaying']
const key = computed(() => known.includes(props.status ?? '') ? props.status! : 'unknown')
const dim = computed(() => ['stale', 'no_data', 'clock_skew', 'unknown', 'paused'].includes(key.value))
</script>

<template>
  <span class="fresh" :class="{ dim }">{{ $t('freshness.' + key) }}</span>
</template>

<style scoped>
.fresh { font-size: var(--fs-caption); color: var(--text-2); border: 1px solid var(--line-strong); border-radius: var(--radius-sm); padding: 1px 6px; white-space: nowrap; }
.dim { color: var(--stale); border-style: dashed; }
</style>
