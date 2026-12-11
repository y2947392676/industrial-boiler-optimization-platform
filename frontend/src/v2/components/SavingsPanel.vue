<script setup lang="ts">
import { chartColor } from '../chart-colors'
// Measured energy-saving accounting against an adjusted baseline (stage 3.2 core, 2026-11-20). Kept apart from the
// advice log's model estimates: this panel only reports savings that metered data can support, and says
// "cannot tell" when the difference is inside the uncertainty. Example data: Dryad building 127 (public, metered).
import { computed, defineAsyncComponent, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Explain from './Explain.vue'
import { request } from '../../workbench'
import { value as fmt } from '../format'
import { errorText } from '../errors'

const TrendChart = defineAsyncComponent(() => import('../../components/TrendChart.vue'))
type Quality = { calendar_days: number; days_used: number; days_missing: number; days_out_of_domain?: number
  excluded: { incomplete_day: number; missing_value: number; nonpositive_fuel: number } }
type Day = { date: string; actual: number; adjusted_baseline: number; saving: number; cumulative_saving: number; in_domain: boolean }
type Result = {
  verdict: 'saving' | 'increase' | 'indeterminate' | 'baseline_not_qualified' | 'insufficient_reporting_data'
  qualification: string[]; synthetic_reduction: number; variables: string[]
  thresholds: { max_cv_rmse_pct: number; max_abs_nmbe_pct: number; min_baseline_days: number; min_domain_coverage_pct: number }
  quality: { baseline: Quality; reporting: Quality }
  baseline_model: { n: number; r2: number; cv_rmse_pct: number; nmbe_pct: number; lag1_autocorrelation: number } | null
  result: { days: number; actual_fuel: number; adjusted_baseline_fuel: number; saving: number; saving_pct: number; uncertainty: number
    uncertainty_pct: number; domain_coverage_pct: number; partial_coverage: boolean } | null
  days?: Day[]
  metadata: { building_tag?: number; medium?: string; metering_boundary?: string } | null
}

const { t, locale } = useI18n()
const form = ref({ baseline_start: '2019-01-01', baseline_end: '2019-12-31', reporting_start: '2020-01-01', reporting_end: '2020-12-31',
  model: 'service_outdoor', synthetic: 0 })
const data = ref<Result | null>(null), loading = ref(false), failure = ref('')

async function calculate() {
  loading.value = true; failure.value = ''
  const f = form.value
  const query = new URLSearchParams({ baseline_start: f.baseline_start, baseline_end: f.baseline_end, reporting_start: f.reporting_start,
    reporting_end: f.reporting_end, model: f.model, synthetic_reduction: String((Number(f.synthetic) || 0) / 100) })
  try {
    data.value = await request<Result>('optimization/accounting/example/?' + query, undefined, { timeoutMs: 30000 })
  } catch (error) {
    data.value = null
    const e = error as { code?: string; detail?: string[] }
    failure.value = e.code === 'invalid_request' ? 'invalid' : e.code ?? 'calculation_failed'
  } finally { loading.value = false }
}

const unit = 'kWh'
const r = computed(() => data.value?.result ?? null)
const qualified = computed(() => !!data.value?.baseline_model && !data.value.qualification.length)
const chart = computed(() => {
  const days = data.value?.days ?? []
  if (!days.length) return null
  const inside = days.map(d => d.in_domain)
  return {
    labels: days.map(d => d.date),
    daily: [
      { name: t('savings.adjusted'), values: days.map((d, i) => inside[i] ? d.adjusted_baseline : null), color: chartColor.ref, dashed: true },
      { name: t('savings.actual'), values: days.map((d, i) => inside[i] ? d.actual : null), color: chartColor.model },
    ],
    cumulative: [{ name: t('savings.cumulative'), values: days.map(d => d.cumulative_saving), color: chartColor.main }],
    bounds: r.value ? [-r.value.uncertainty, r.value.uncertainty] : [],
  }
})
const excludedText = (q: Quality) => t('savings.excluded', { used: q.days_used, total: q.calendar_days, incomplete: q.excluded.incomplete_day,
  missing: q.excluded.missing_value + q.days_missing, other: q.excluded.nonpositive_fuel })
const pass = (ok: boolean) => ok ? t('savings.pass') : t('savings.fail')

onMounted(calculate)
</script>

<template>
  <section class="panel" aria-labelledby="savings-title" data-v2-savings>
    <div class="panel-head"><h2 id="savings-title">{{ t('savings.title') }}</h2></div>
    <div class="panel-body grid-body">
      <form class="inline" @submit.prevent="calculate">
        <fieldset>
          <legend>{{ t('savings.baseline') }}</legend>
          <label>{{ t('savings.from') }}<input v-model="form.baseline_start" class="field" type="date" min="2019-01-01" max="2021-01-01" /></label>
          <label>{{ t('savings.to') }}<input v-model="form.baseline_end" class="field" type="date" min="2019-01-01" max="2021-01-01" /></label>
        </fieldset>
        <fieldset>
          <legend>{{ t('savings.reporting') }}</legend>
          <label>{{ t('savings.from') }}<input v-model="form.reporting_start" class="field" type="date" min="2019-01-01" max="2021-01-01" /></label>
          <label>{{ t('savings.to') }}<input v-model="form.reporting_end" class="field" type="date" min="2019-01-01" max="2021-01-01" /></label>
        </fieldset>
        <label>{{ t('savings.model') }}
          <select v-model="form.model" class="field">
            <option value="service_outdoor">{{ t('savings.models.service_outdoor') }}</option>
            <option value="service">{{ t('savings.models.service') }}</option>
          </select>
        </label>
        <label>{{ t('savings.synthetic') }}<input v-model.number="form.synthetic" class="field num" type="number" min="0" max="30" step="1" /></label>
        <button type="submit" class="btn primary" :disabled="loading">{{ t('savings.calculate') }}</button>
      </form>
      <p v-if="loading" class="meta" role="status">{{ t('common.loading') }}</p>
      <p v-if="failure" class="meta warn" role="alert">{{ failure === 'invalid' ? t('savings.invalid') : errorText(failure, locale) }}</p>

      <template v-if="data && !loading">
        <p v-if="data.synthetic_reduction > 0" class="check short" data-v2-savings-synthetic>{{ t('savings.syntheticOn', { p: fmt(data.synthetic_reduction * 100, locale, 0) }) }}</p>
        <p class="verdict" :class="data.verdict" role="status" data-v2-savings-verdict>
          <strong>{{ t('savings.verdict.' + data.verdict) }}</strong>
          <template v-if="r"> {{ t('savings.figure', { s: fmt(r.saving_pct, locale, 2), u: fmt(r.uncertainty_pct, locale, 2),
            kwh: fmt(r.saving, locale, 0), ukwh: fmt(r.uncertainty, locale, 0), unit, days: r.days }) }}</template>
        </p>
        <p v-if="data.verdict === 'indeterminate' && r" class="meta">{{ t('savings.detectable', { u: fmt(r.uncertainty_pct, locale, 2) }) }}</p>
        <p v-if="data.qualification.length" class="meta warn">{{ t('savings.notQualified') }} {{ data.qualification.map(q => t('savings.reasons.' + q)).join(locale === 'zh' ? '；' : '; ') }}</p>
        <p v-if="r?.partial_coverage" class="check short">{{ t('savings.partial', { c: fmt(r.domain_coverage_pct, locale, 0), min: data.thresholds.min_domain_coverage_pct }) }}</p>

        <div v-if="data.baseline_model" class="table-wrap">
          <table>
            <caption class="sr">{{ t('savings.quality') }}</caption>
            <thead><tr><th scope="col">{{ t('savings.check') }}</th><th scope="col">{{ t('savings.value') }}</th><th scope="col">{{ t('savings.threshold') }}</th><th scope="col">{{ t('savings.result') }}</th></tr></thead>
            <tbody>
              <tr><th scope="row">{{ t('savings.baselineDays') }}</th><td class="num">{{ data.baseline_model.n }}</td><td class="num">≥ {{ data.thresholds.min_baseline_days }}</td><td>{{ pass(data.baseline_model.n >= data.thresholds.min_baseline_days) }}</td></tr>
              <tr><th scope="row">CV(RMSE)</th><td class="num">{{ fmt(data.baseline_model.cv_rmse_pct, locale, 2) }}%</td><td class="num">≤ {{ data.thresholds.max_cv_rmse_pct }}%</td><td>{{ pass(data.baseline_model.cv_rmse_pct <= data.thresholds.max_cv_rmse_pct) }}</td></tr>
              <tr><th scope="row">NMBE</th><td class="num">{{ fmt(data.baseline_model.nmbe_pct, locale, 2) }}%</td><td class="num">±{{ data.thresholds.max_abs_nmbe_pct }}%</td><td>{{ pass(Math.abs(data.baseline_model.nmbe_pct) <= data.thresholds.max_abs_nmbe_pct) }}</td></tr>
              <tr><th scope="row">R²</th><td class="num">{{ fmt(data.baseline_model.r2, locale, 4) }}</td><td>—</td><td>—</td></tr>
              <tr><th scope="row">{{ t('savings.autocorrelation') }}</th><td class="num">{{ fmt(data.baseline_model.lag1_autocorrelation, locale, 2) }}</td><td>—</td><td>{{ t('savings.autocorrelationNote') }}</td></tr>
            </tbody>
          </table>
        </div>
        <p class="meta">{{ t('savings.baselineLine', { text: excludedText(data.quality.baseline) }) }}</p>
        <p class="meta">{{ t('savings.reportingLine', { text: excludedText(data.quality.reporting) }) }}<template v-if="data.quality.reporting.days_out_of_domain"> {{ t('savings.outOfDomain', { n: data.quality.reporting.days_out_of_domain }) }}</template></p>

        <div v-if="chart && qualified" class="charts">
          <div><h3>{{ t('savings.cumulativeTitle') }}</h3>
            <TrendChart :series="chart.cumulative" :labels="chart.labels" :bounds="chart.bounds" :unit="unit" :locale="locale" :height="240" /></div>
          <div><h3>{{ t('savings.dailyTitle') }}</h3>
            <TrendChart :series="chart.daily" :labels="chart.labels" :unit="unit" :locale="locale" :height="240" /></div>
        </div>
        <p v-if="chart && qualified" class="meta">{{ t('savings.chartNote') }}</p>
      </template>
      <Explain>
        <p>{{ t('savings.note') }}</p>
        <p>{{ t('savings.data') }}</p>
        <p>{{ t('savings.syntheticNote') }}</p>
        <p>{{ t('savings.method') }}</p>
        <p>{{ t('savings.limits') }}</p>
      </Explain>
    </div>
  </section>
</template>

<style scoped>
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.warn { color: var(--alarm-medium); }
.grid-body { display: grid; gap: 12px; }
.inline { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
.inline label { display: grid; gap: 4px; font-size: var(--fs-meta); color: var(--text-2); }
.inline input.num { width: 100px; }
fieldset { display: flex; gap: 8px; border: 1px solid var(--line); border-radius: var(--radius); padding: 4px 8px 8px; margin: 0; }
legend { font-size: var(--fs-meta); color: var(--text-2); padding: 0 4px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 480px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
h3 { font-size: var(--fs-body); }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(320px, 100%), 1fr)); gap: 16px; }
.verdict { margin: 0; padding: 10px 12px; border-left: 4px solid var(--line-strong); background: var(--surface-2); border-radius: var(--radius); }
.verdict.saving { border-left-color: var(--accent); }
.verdict.increase, .verdict.baseline_not_qualified, .verdict.insufficient_reporting_data { border-left-color: var(--alarm-medium); }
.check { margin: 0; padding: 6px 10px; border-left: 3px solid var(--accent); background: var(--surface-2); border-radius: var(--radius); }
.check.short { border-left-color: var(--alarm-medium); }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
