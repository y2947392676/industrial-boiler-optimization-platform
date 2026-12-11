<script setup lang="ts">
import { computed } from 'vue'
import katex from 'katex'
import 'katex/dist/katex.min.css'

const props = withDefaults(defineProps<{ formula: string; label?: string; inline?: boolean }>(), { inline: false })
const rendered = computed(() => katex.renderToString(props.formula, {
  displayMode: !props.inline,
  throwOnError: false,
  trust: false,
  output: 'htmlAndMathml',
  strict: 'warn',
}))
</script>

<template>
  <div :class="['method-formula', { 'method-formula-inline': inline }]" :aria-label="label || undefined" v-html="rendered" />
</template>

<style scoped>
.method-formula{max-width:100%;overflow-x:auto;overflow-y:hidden;padding:13px 16px;border:1px solid #393b3f;border-radius:9px;background:#131518;color:#e5e6e9;font-size:15px;scrollbar-width:thin;scrollbar-color:#3e5475 transparent}
.method-formula :deep(.katex-display){margin:0;text-align:left}.method-formula :deep(.katex-display>.katex){text-align:left}.method-formula-inline{display:inline-block;vertical-align:middle;padding:0;border:0;background:none;font-size:14px}
</style>
