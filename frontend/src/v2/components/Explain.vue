<script setup lang="ts">
// Collapsed "about this" block (2026-11-25 clean-up): method notes, limitations and caveats that used to open every
// panel now sit closed at the bottom of it, so the panel starts with its title, inputs and results. Text is unchanged.
import { useI18n } from 'vue-i18n'

defineProps<{ title?: string }>()
const { t } = useI18n()
</script>

<template>
  <details class="explain" data-v2-explain>
    <summary><span class="mark" aria-hidden="true">i</span>{{ title || t('common.explain') }}</summary>
    <div class="explain-body"><slot /></div>
  </details>
</template>

<style scoped>
.explain { border-top: 1px dashed var(--line); padding-top: 8px; font-size: var(--fs-meta); color: var(--text-2); }
.explain summary { display: inline-flex; align-items: center; gap: 6px; min-height: 32px; cursor: pointer; color: var(--text-2); list-style: none; }
.explain summary::-webkit-details-marker { display: none; }
.explain summary::after { content: '▸'; font-size: var(--fs-tiny); color: var(--muted); transition: transform .15s ease; }
.explain[open] summary::after { transform: rotate(90deg); }
.explain summary:hover { color: var(--text); }
.explain summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--radius-sm); }
.mark { display: inline-grid; place-items: center; width: 16px; height: 16px; border: 1px solid var(--line-strong); border-radius: 50%; font-size: var(--fs-tiny); font-style: italic; font-weight: 600; }
.explain-body { display: grid; gap: 6px; padding: 6px 0 2px 22px; }
.explain-body :slotted(p) { margin: 0; line-height: 1.6; }
@media (prefers-reduced-motion: reduce) { .explain summary::after { transition: none; } }
</style>
