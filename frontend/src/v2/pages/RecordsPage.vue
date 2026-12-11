<script setup lang="ts">
// Saved simulation experiments (pick two to compare, with a check that the conditions match) and calculation jobs.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { siteDateTime, value as fmt } from '../format'
import { errorText } from '../errors'

type Experiment = { id: number; created_at: string; configuration: Record<string, any>; kpis: Record<string, any> }
type Job = { id: string; kind: string; status: string; created_at: string; finished_at: string | null; experiment_id: number | null; error: { code?: string } | null }
type Page = { page: number; total_pages: number; has_next: boolean; has_previous: boolean; total: number }

const { t, te, locale } = useI18n()
const experiments = ref<Experiment[]>([]), expPage = ref<Page | null>(null), jobs = ref<Job[]>([]), jobPage = ref<Page | null>(null)
const picked = ref<number[]>([]), pickedRows = ref<Record<number, Experiment>>({}), failed = ref(false)
const CONDITIONS = ['scenario', 'strategy', 'demand_scale', 'horizon', 'seed']

async function loadExperiments(page = 1) {
  try {
    const data = await request<{ experiments: Experiment[] } & Page>('experiments/?' + new URLSearchParams({ page: String(page), page_size: '15' }))
    experiments.value = data.experiments; expPage.value = data; failed.value = false
  } catch { failed.value = true }
}
async function loadJobs(page = 1) {
  try {
    const data = await request<{ jobs: Job[] } & Page>('jobs/?' + new URLSearchParams({ page: String(page), page_size: '10' }))
    jobs.value = data.jobs; jobPage.value = data
  } catch { failed.value = true }
}
function toggle(row: Experiment) {
  if (picked.value.includes(row.id)) { picked.value = picked.value.filter(id => id !== row.id); return }
  // A third pick replaces the older one, matching the previous interface.
  picked.value = [...picked.value, row.id].slice(-2)
  pickedRows.value = { ...pickedRows.value, [row.id]: row }
}
const fuel = (k: Record<string, any>) => k?.fuel_equivalent_kg ?? k?.fuel_kg
const label = (group: string, key: unknown) => te(`${group}.${key}`) ? t(`${group}.${key}`) : String(key ?? '—')
const comparison = computed(() => {
  if (picked.value.length !== 2) return null
  const [a, b] = picked.value.map(id => pickedRows.value[id])
  if (!a || !b) return null
  const different = CONDITIONS.filter(key => JSON.stringify(a.configuration?.[key]) !== JSON.stringify(b.configuration?.[key]))
  const rows = [
    [t('control.kpi.fuel'), fuel(a.kpis), fuel(b.kpis), 1], [t('control.kpi.delivered'), a.kpis?.delivered_t, b.kpis?.delivered_t, 2],
    [t('control.kpi.unserved'), a.kpis?.unserved_t, b.kpis?.unserved_t, 3], [t('control.kpi.tracking'), a.kpis?.tracking_mae, b.kpis?.tracking_mae, 3],
    [t('control.kpi.violations'), a.kpis?.constraint_violations, b.kpis?.constraint_violations, 0],
  ] as [string, number, number, number][]
  return { a, b, different, rows }
})
const conditionNames: Record<string, string> = { scenario: 'control.dynamic.scenario', strategy: 'control.dynamic.strategy', demand_scale: 'control.dynamic.scale', horizon: 'control.dynamic.horizon', seed: 'control.dynamic.seed' }

onMounted(() => { void loadExperiments(); void loadJobs() })
</script>

<template>
  <div class="records">
    <header class="page-head"><h1>{{ t('records.title') }}</h1></header>
    <p v-if="failed" class="meta warn" role="status">{{ t('overview.loadFailed') }}</p>

    <section v-if="comparison" class="panel" aria-live="polite">
      <div class="panel-head"><h2>{{ t('records.compare') }} · #{{ comparison.a.id }} / #{{ comparison.b.id }}</h2><button type="button" class="btn ghost" @click="picked = []">{{ t('records.clear') }}</button></div>
      <p class="panel-body meta" :class="{ warn: comparison.different.length }">
        {{ comparison.different.length ? t('records.differentConditions', { fields: comparison.different.map(key => t(conditionNames[key])).join(locale === 'zh' ? '、' : ', ') }) : t('records.sameConditions') }}
      </p>
      <div class="table-wrap">
        <table>
          <thead><tr><th scope="col">{{ t('control.kpi.metric') }}</th><th scope="col">#{{ comparison.a.id }}</th><th scope="col">#{{ comparison.b.id }}</th></tr></thead>
          <tbody><tr v-for="[name, a, b, digits] in comparison.rows" :key="name"><th scope="row">{{ name }}</th><td class="num">{{ fmt(a, locale, digits) }}</td><td class="num">{{ fmt(b, locale, digits) }}</td></tr></tbody>
        </table>
      </div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>{{ t('records.experiments') }}</h2><span class="meta">{{ t('records.selectTwo') }}</span></div>
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th scope="col">{{ t('records.columns.pick') }}</th><th scope="col">{{ t('records.columns.id') }}</th><th scope="col">{{ t('records.columns.time') }}</th>
            <th scope="col">{{ t('records.columns.scenario') }}</th><th scope="col">{{ t('records.columns.strategy') }}</th>
            <th scope="col">{{ t('records.columns.fuel') }}</th><th scope="col">{{ t('records.columns.unserved') }}</th><th scope="col">{{ t('records.columns.violations') }}</th>
          </tr></thead>
          <tbody>
            <tr v-for="row in experiments" :key="row.id" :class="{ on: picked.includes(row.id) }">
              <td><input type="checkbox" :checked="picked.includes(row.id)" :aria-label="`#${row.id}`" @change="toggle(row)" /></td>
              <td class="num">#{{ row.id }}</td><td class="num meta">{{ siteDateTime(row.created_at, locale) }}</td>
              <td>{{ label('control.scenarios', row.configuration?.scenario) }}</td><td>{{ label('control.strategies', row.configuration?.strategy) }}</td>
              <td class="num">{{ fmt(fuel(row.kpis), locale, 1) }}</td><td class="num">{{ fmt(row.kpis?.unserved_t, locale, 3) }}</td><td class="num">{{ fmt(row.kpis?.constraint_violations, locale, 0) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!experiments.length" class="panel-body meta">{{ t('records.empty') }}</p>
      <div v-if="expPage && expPage.total_pages > 1" class="pager">
        <button type="button" class="btn" :disabled="!expPage.has_previous" @click="loadExperiments(expPage.page - 1)">{{ t('records.prev') }}</button>
        <span class="meta">{{ t('records.page', { n: expPage.page }) }} / {{ expPage.total_pages }}</span>
        <button type="button" class="btn" :disabled="!expPage.has_next" @click="loadExperiments(expPage.page + 1)">{{ t('records.next') }}</button>
      </div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>{{ t('records.jobs') }}</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th scope="col">{{ t('records.columns.kind') }}</th><th scope="col">{{ t('records.columns.status') }}</th><th scope="col">{{ t('records.columns.time') }}</th><th scope="col">{{ t('records.columns.finished') }}</th><th scope="col">{{ t('records.columns.id') }}</th></tr></thead>
          <tbody>
            <tr v-for="job in jobs" :key="job.id">
              <td>{{ label('records.jobKind', job.kind) }}</td>
              <td :class="{ warn: job.status === 'failed' }">{{ label('records.jobStatus', job.status) }}<template v-if="job.status === 'failed'"> · {{ errorText(job.error?.code, locale) }}</template></td>
              <td class="num meta">{{ siteDateTime(job.created_at, locale) }}</td><td class="num meta">{{ siteDateTime(job.finished_at, locale) }}</td>
              <td class="num">{{ job.experiment_id ? '#' + job.experiment_id : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!jobs.length" class="panel-body meta">{{ t('records.empty') }}</p>
      <div v-if="jobPage && jobPage.total_pages > 1" class="pager">
        <button type="button" class="btn" :disabled="!jobPage.has_previous" @click="loadJobs(jobPage.page - 1)">{{ t('records.prev') }}</button>
        <span class="meta">{{ t('records.page', { n: jobPage.page }) }} / {{ jobPage.total_pages }}</span>
        <button type="button" class="btn" :disabled="!jobPage.has_next" @click="loadJobs(jobPage.page + 1)">{{ t('records.next') }}</button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.records { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; max-width: 1400px; }
.warn { color: var(--alarm-medium); }
.table-wrap { overflow-x: auto; position: relative; }
table { width: 100%; border-collapse: collapse; min-width: 640px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
tr.on td { background: var(--surface-2); }
input[type="checkbox"] { width: 18px; height: 18px; accent-color: var(--accent); }
.pager { display: flex; align-items: center; gap: 12px; padding: 12px 16px; }
@media (max-width: 900px) { input[type="checkbox"] { width: 24px; height: 24px; } }
</style>
