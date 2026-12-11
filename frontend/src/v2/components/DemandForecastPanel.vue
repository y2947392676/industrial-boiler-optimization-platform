<script setup lang="ts">
import { chartColor } from '../chart-colors'
// Steam demand forecast, 1-24 hours ahead (2026-11-11). Each horizon uses whichever of persistence,
// same-hour-yesterday, ridge regression or the small neural network won on validation and calibration;
// the test block is only reported. The scaled curve can be handed to the unit-commitment planner below.
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { value as fmt } from '../format'
import { errorText } from '../errors'
import { handOff } from '../demand-handoff'
import { go } from '../router'
import Explain from './Explain.vue'

const TrendChart = defineAsyncComponent(() => import('../../components/TrendChart.vue'))
type Series = { key: string; kind: string; unit: string; nature: string; license: string; available: boolean }
type Candidate = { validation_mae: number; calibration_mae: number; test_mae: number; test_mae_h: Record<string, number> }
type Card = {
  choice_h: string[]; choice_counts: Record<string, number>; test_mae: number; test_mae_h: Record<string, number>
  candidates: Record<string, Candidate>; skill: Record<string, number | null>
  coverage: { all: number; h1: number; h24: number }; blocks: Record<string, { origins: number; first: string; last: string }>
}
type Row = { time: string; value: number; low: number; high: number; actual: number | null }
type Forecast = {
  series: Series; origin: string; origins: { time: string; kind: 'test_day' | 'latest' }[]; time_basis: string
  history: { time: string; value: number | null }[]; forecast: Row[]; model: Card
  planning: { config_key: string; capacity_tph: number; factor: number; peak_share: number; demand: number[]; upper: number[]; actual: number[] | null }
}

const { t, locale } = useI18n()
const series = ref<Series[]>([]), selected = ref(''), origin = ref('')
const data = ref<Forecast | null>(null), loading = ref(false), failure = ref(''), used = ref(false)
const MODELS = ['persistence', 'seasonal_daily', 'ridge', 'mlp'] as const
const HORIZONS = ['1', '6', '12', '24']

async function loadSeries() {
  try {
    series.value = (await request<{ series: Series[] }>('optimization/demand/')).series
    selected.value = series.value.find(s => s.available)?.key ?? ''
  } catch { failure.value = 'calculation_failed' }
}
async function load() {
  if (!selected.value) return
  loading.value = true; failure.value = ''; used.value = false
  try {
    const query = new URLSearchParams(origin.value ? { origin: origin.value } : {})
    data.value = await request<Forecast>(`optimization/demand/${selected.value}/?` + query, undefined, { timeoutMs: 60000 })
    origin.value = data.value.origin
  } catch (error) {
    data.value = null; failure.value = (error as { code?: string }).code ?? 'calculation_failed'
  } finally { loading.value = false }
}
watch(selected, () => { origin.value = ''; void load() })
onMounted(async () => { await loadSeries(); if (selected.value) await load() })

const unit = computed(() => data.value?.series.unit ?? '')
const label = (time: string) => time.slice(5, 16).replace('T', ' ')
const chart = computed(() => {
  const d = data.value
  if (!d) return null
  const times = [...d.history.map(r => r.time), ...d.forecast.map(r => r.time)]
  const pad = (n: number) => Array<number | null>(n).fill(null)
  const h = d.history.length
  const last = d.history[h - 1]?.value ?? null
  return {
    labels: times.map(label), x: times.map((_, i) => i),
    series: [
      { name: t('optim.demand.chart.history'), values: [...d.history.map(r => r.value), ...pad(d.forecast.length)], color: chartColor.main },
      // The actual curve exists only for a past origin; it starts at the origin so it joins the measured line.
      { name: t('optim.demand.chart.actual'), values: d.forecast.some(r => r.actual !== null) ? [...pad(h - 1), last, ...d.forecast.map(r => r.actual)] : [], color: chartColor.actual },
      { name: t('optim.demand.chart.forecast'), values: [...pad(h - 1), last, ...d.forecast.map(r => r.value)], color: chartColor.model, dashed: true },
      { name: t('optim.demand.chart.high'), values: [...pad(h), ...d.forecast.map(r => r.high)], color: chartColor.band, dashed: true },
      { name: t('optim.demand.chart.low'), values: [...pad(h), ...d.forecast.map(r => r.low)], color: chartColor.band, dashed: true },
    ].filter(s => s.values.some(v => v !== null)),
    events: [{ start: h - 1, end: h - 1, label: t('optim.demand.chart.origin'), color: chartColor.event }],
  }
})
/** "1–5 h: persistence; 6–10 h: ridge; …" from the per-horizon choice. */
const choiceText = computed(() => {
  const choice = data.value?.model.choice_h ?? []
  const parts: string[] = []
  let start = 0
  for (let i = 1; i <= choice.length; i++) {
    if (i === choice.length || choice[i] !== choice[start]) {
      const span = start === i - 1 ? `${start + 1}` : `${start + 1}–${i}`
      parts.push(t('optim.demand.span', { h: span, m: t('optim.demand.models.' + choice[start]) }))
      start = i
    }
  }
  return parts.join(locale.value === 'zh' ? '；' : '; ')
})
const verdict = computed(() => {
  const m = data.value?.model
  if (!m) return null
  const best = (['persistence', 'seasonal_daily'] as const).reduce((a, b) => (m.candidates[a].test_mae <= m.candidates[b].test_mae ? a : b))
  if (m.test_mae > m.candidates[best].test_mae) {
    return { worse: true, text: t('optim.demand.worse', { name: t('optim.demand.models.' + best), a: fmt(m.test_mae, locale.value, 2), b: fmt(m.candidates[best].test_mae, locale.value, 2) }) }
  }
  return { worse: false, text: t('optim.demand.better', { p: fmt((m.skill.persistence ?? 0) * 100, locale.value, 0), q: fmt((m.skill.seasonal_daily ?? 0) * 100, locale.value, 0) }) }
})

function use() {
  const d = data.value
  if (!d) return
  handOff({
    demand: d.planning.demand, upper: d.planning.upper, actual: d.planning.actual, configKey: d.planning.config_key,
    basis: `forecast ${d.series.key} from ${d.origin}, scaled x${d.planning.factor.toFixed(4)} (training p95 = ${Math.round(d.planning.peak_share * 100)}% of capacity)`,
  })
  used.value = true
  // Since 2026-11-25 this panel lives on Trends & forecasts; the planner is on Optimization & control and takes the
  // pending hand-off when it mounts there.
  go('control')
}
</script>

<template>
  <section class="panel" aria-labelledby="demand-title" data-v2-demand>
    <div class="panel-head"><h2 id="demand-title">{{ t('optim.demand.title') }}</h2></div>
    <div class="panel-body grid-body">
      <form class="inline" @submit.prevent="load">
        <label>{{ t('optim.demand.series') }}
          <select v-model="selected" class="field" data-demand-series>
            <option v-for="s in series" :key="s.key" :value="s.key" :disabled="!s.available">{{ t('optim.demand.seriesName.' + s.key) }}{{ s.available ? '' : ' ' + t('optim.demand.unavailable') }}</option>
          </select>
        </label>
        <label v-if="data">{{ t('optim.demand.origin') }}
          <select v-model="origin" class="field" data-demand-origin @change="load">
            <option v-for="o in data.origins" :key="o.time" :value="o.time">{{ t(o.kind === 'latest' ? 'optim.demand.originLatest' : 'optim.demand.originTest', { t: o.time.replace('T', ' ') }) }}</option>
          </select>
        </label>
      </form>
      <p v-if="!series.some(s => s.available) && !loading && series.length" class="meta">{{ t('optim.demand.none') }}</p>
      <p v-if="failure" class="meta warn" role="alert">{{ t('optim.demand.failed', { reason: errorText(failure, locale) }) }}</p>
      <p v-if="loading" class="meta" role="status">{{ t('optim.demand.loading') }}</p>

      <template v-if="data && !loading">
        <p class="meta">{{ t('optim.demand.nature.' + data.series.nature) }} · {{ t('optim.demand.timeNote.' + (data.time_basis === 'utc' ? 'utc' : 'local')) }}
          {{ t('optim.demand.license', { l: data.series.license }) }}</p>
        <TrendChart v-if="chart" :series="chart.series" :labels="chart.labels" :x-values="chart.x" :x-formatter="(i: number) => chart!.labels[i] ?? ''"
          :x-label="t('optim.demand.timeNote.' + (data.time_basis === 'utc' ? 'utc' : 'local'))" :events="chart.events" :unit="unit" :locale="locale" :height="260" :zoom="false" />

        <p class="meta" data-demand-choice>{{ t('optim.demand.choice', { text: choiceText }) }}</p>
        <p v-if="verdict" class="verdict" :class="{ worse: verdict.worse }" data-demand-verdict>{{ verdict.text }}</p>
        <div class="table-wrap">
          <table>
            <caption class="meta cap">{{ t('optim.demand.caption', { first: data.model.blocks.test.first.slice(0, 10), last: data.model.blocks.test.last.slice(0, 10), n: data.model.blocks.test.origins, unit }) }}</caption>
            <thead><tr><th scope="col">{{ t('optim.demand.columns.model') }}</th><th scope="col">{{ t('optim.demand.columns.test') }}</th>
              <th v-for="h in HORIZONS" :key="h" scope="col">{{ t('optim.demand.columns.h', { h }) }}</th></tr></thead>
            <tbody>
              <tr class="best"><th scope="row">{{ t('optim.demand.models.combined') }}</th><td class="num">{{ fmt(data.model.test_mae, locale, 2) }}</td>
                <td v-for="h in HORIZONS" :key="h" class="num">{{ fmt(data.model.test_mae_h[h], locale, 2) }}</td></tr>
              <tr v-for="m in MODELS" :key="m"><th scope="row">{{ t('optim.demand.models.' + m) }}</th><td class="num">{{ fmt(data.model.candidates[m].test_mae, locale, 2) }}</td>
                <td v-for="h in HORIZONS" :key="h" class="num">{{ fmt(data.model.candidates[m].test_mae_h[h], locale, 2) }}</td></tr>
            </tbody>
          </table>
        </div>

        <div class="plan">
          <p class="meta">{{ t('optim.demand.planning', { cap: fmt(data.planning.capacity_tph, locale, 0), share: Math.round(data.planning.peak_share * 100), f: fmt(data.planning.factor, locale, 4), unit }) }}</p>
          <button type="button" class="btn primary" data-demand-use @click="use">{{ t('optim.demand.use') }}</button>
          <p v-if="used" class="meta" role="status">{{ t('optim.demand.used') }}</p>
        </div>
      </template>
      <Explain>
        <p>{{ t('optim.demand.note') }}</p>
        <p v-if="data && !loading">{{ t('optim.demand.coverage', { all: fmt(data.model.coverage.all * 100, locale, 0), h1: fmt(data.model.coverage.h1 * 100, locale, 0), h24: fmt(data.model.coverage.h24 * 100, locale, 0) }) }}</p>
      </Explain>
    </div>
  </section>
</template>

<style scoped>
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.warn { color: var(--alarm-medium); }
.grid-body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; } /* long option texts must not widen the page */
.inline { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
.inline label { display: grid; gap: 4px; font-size: var(--fs-meta); color: var(--text-2); flex: 1 1 260px; min-width: 0; max-width: 520px; }
.inline select { width: 100%; min-width: 0; text-overflow: ellipsis; }
.verdict { margin: 0; padding: 8px 10px; border-left: 3px solid var(--accent); background: var(--surface-2); border-radius: var(--radius); }
.verdict.worse { border-left-color: var(--alarm-medium); }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 520px; }
.cap { caption-side: top; text-align: left; padding-bottom: 6px; }
th, td { text-align: left; padding: 6px 12px; border-bottom: 1px solid var(--line); }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
tr.best th, tr.best td { font-weight: 600; }
.plan { display: grid; gap: 8px; justify-items: start; padding: 10px; border: 1px solid var(--line); border-radius: var(--radius); }
.plan p { margin: 0; }
</style>
