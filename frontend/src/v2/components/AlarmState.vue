<script setup lang="ts">
// ISA-18.2 style state: active/cleared crossed with acknowledged. Unacknowledged is bold rather than blinking.
import { computed } from 'vue'
const props = defineProps<{ active: boolean; acknowledged: boolean | null }>()
const key = computed(() => (props.active ? 'active' : 'cleared') + (props.acknowledged === null ? '' : props.acknowledged ? '_acknowledged' : '_unacknowledged'))
</script>

<template>
  <span class="state" :class="{ active, unack: acknowledged === false }">
    <span class="dot" aria-hidden="true"></span>{{ $t('state.' + key) }}
  </span>
</template>

<style scoped>
.state { display: inline-flex; align-items: center; gap: 6px; font-size: var(--fs-meta); color: var(--text-2); white-space: nowrap; }
.dot { width: 8px; height: 8px; border-radius: 50%; border: 1.5px solid var(--muted); }
.active .dot { background: var(--text); border-color: var(--text); }
.unack { color: var(--text); font-weight: 600; }
</style>
