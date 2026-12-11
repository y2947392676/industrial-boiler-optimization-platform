<script setup lang="ts">
// Shift handover summary: counts from platform records and a template draft the operator can copy.
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'

type Summary = { facts: Record<string, number>; draft: string; model_used: boolean; advice: Record<string, number> | null }
const props = defineProps<{ source: string }>()
const { t, locale } = useI18n()
const open = ref(false), hours = ref(8), summary = ref<Summary | null>(null), failed = ref(false), copied = ref(false)

async function load() {
  failed.value = false; copied.value = false
  const query = new URLSearchParams({ hours: String(hours.value), lang: locale.value })
  if (props.source) query.set('source', props.source)
  try { summary.value = await request<Summary>('alerts/shift-summary/?' + query) } catch { failed.value = true; summary.value = null }
}
async function copy() {
  if (!summary.value) return
  try { await navigator.clipboard.writeText(summary.value.draft); copied.value = true } catch { copied.value = false }
}
watch([open, hours, locale, () => props.source], () => { if (open.value) void load() })
</script>

<template>
  <details class="panel shift" :open="open" @toggle="open = ($event.target as HTMLDetailsElement).open">
    <summary class="panel-body"><strong>{{ t('shift.title') }}</strong> <span class="meta">{{ t('shift.hint') }}</span></summary>
    <div class="panel-body body">
      <label>{{ t('shift.period') }}
        <select v-model.number="hours" class="field"><option v-for="h in [8, 12, 24]" :key="h" :value="h">{{ t('shift.hours', { n: h }) }}</option></select>
      </label>
      <p v-if="failed" class="meta">{{ t('shift.failed') }}</p>
      <template v-if="summary">
        <dl class="facts">
          <div v-for="key in ['new', 'critical', 'active', 'unack', 'shelved', 'acked', 'notes', 'recovered']" :key="key"><dt>{{ t('shift.facts.' + key) }}</dt><dd class="num">{{ summary.facts[key] }}</dd></div>
        </dl>
        <label class="draft">{{ t('shift.draft') }}<textarea class="field" readonly rows="8" :value="summary.draft" /></label>
        <div class="row"><button type="button" class="btn" @click="copy">{{ copied ? t('shift.copied') : t('shift.copy') }}</button>
          <span class="meta">{{ t('shift.template') }}</span></div>
      </template>
    </div>
  </details>
</template>

<style scoped>
.shift summary { cursor: pointer; list-style: revert; }
.body { display: grid; gap: 12px; border-top: 1px solid var(--line); }
label { display: grid; gap: 4px; font-size: var(--fs-meta); color: var(--text-2); max-width: 220px; }
.draft { max-width: none; }
textarea { width: 100%; font-family: var(--font); font-size: var(--fs-body); color: var(--text); resize: vertical; padding: 8px 10px; border-radius: var(--radius); border: 1px solid var(--line-strong); background: var(--bg); }
.facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 8px 16px; margin: 0; }
.facts dt { font-size: var(--fs-meta); color: var(--text-2); }
.facts dd { margin: 0; font-size: var(--fs-h3); }
.row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
</style>
