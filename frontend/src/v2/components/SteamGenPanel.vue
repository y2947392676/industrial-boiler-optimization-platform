<script setup lang="ts">
import { chartColor } from '../chart-colors'
// Data-driven model identification and MPC results on the public SteamGen benchmark (read-only report
// produced by scripts/identify_steamgen.py). Every number comes from that report; nothing is computed here.
import { computed, defineAsyncComponent, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Explain from './Explain.vue'
import { request } from '../../workbench'
import { value as fmt } from '../format'

const TrendChart = defineAsyncComponent(() => import('../../components/TrendChart.vue'))
type Kpis = { objective: number; pressure_rmse_psi: number; o2_rmse_pct: number; o2_below_min_s: number; input_travel: number; solve_ms_p95?: number }
type Report = {
  generated_at: string; source: { title: string; rows: number; sampling_s: number }
  variables: { manipulated: string[]; setpoint: string[]; disturbance: string[]; outputs: string[] }
  selection: { per_output_choice: Record<string, string>; arx_chosen: { na: number; nb: number } }
  test: Record<string, { rmse_by_lead: Record<string, number[]>; free_run_fit_pct?: number[] }>
  gains: Record<string, { expected_signs: Record<string, boolean> }>
  closed_loop: { runs: { plant: string; controller: string; mean: Kpis }[]; settings: { horizon_s: number; rate_limit_per_step: number; o2_min_pct: number }
    trajectories_refit_seed7: Record<string, unknown> & { time_s: number[]; pressure_sp: number[]; o2_sp: number[] } }
  supervisor?: { fallback_s: Record<string, (number | null)[] | null> }
}
type Track = { pressure: number[]; o2: number[] }

const { t, locale } = useI18n()
const report = ref<Report | null>(null), missing = ref(false)
const sep = computed(() => (locale.value === 'zh' ? '、' : ', '))
const units: Record<string, string> = { pressure_psi: 'psi', oxygen_pct: '%', level: '', steam_kg_s: 'kg/s' }
const models = ['persistence', 'arx', 'narx', 'grey_box', 'composite']
// The watchdog row appears when its result file exists (2026-11-08); the frozen comparison keeps three rows.
const controllers = computed(() => ['pi', 'mpc_data_driven', 'mpc_grey_box', 'mpc_supervised']
  .filter(c => c !== 'mpc_supervised' || report.value?.closed_loop.runs.some(r => r.controller === c)))
const fallback = computed(() => {
  const times = report.value?.supervisor?.fallback_s ?? {}
  return Object.entries(times).filter(([, list]) => list?.some(v => v !== null))
    .map(([plant, list]) => ({ plant, seconds: (list ?? []).filter((v): v is number => v !== null) }))
})
const plants = computed(() => [...new Set(report.value?.closed_loop.runs.map(r => r.plant) ?? [])])
const run = (plant: string, controller: string) => report.value?.closed_loop.runs.find(r => r.plant === plant && r.controller === controller)?.mean
const best = (plant: string) => {
  const rows = controllers.value.map(c => ({ c, v: run(plant, c)?.objective ?? Infinity }))
  return rows.reduce((a, b) => (b.v < a.v ? b : a)).c
}
const signsOk = computed(() => report.value ? Object.values(report.value.gains).every(g => Object.values(g.expected_signs).every(Boolean)) : false)
const charts = computed(() => {
  const tr = report.value?.closed_loop.trajectories_refit_seed7
  if (!tr) return null
  const track = (key: string) => tr[key] as Track
  const colors: Record<string, string> = { pi: chartColor.model, mpc_data_driven: chartColor.main, mpc_grey_box: chartColor.alt }
  const lines = (field: 'pressure' | 'o2', sp: number[]) => [
    { name: t('optim.sg.setpoint'), values: sp, color: chartColor.ref, dashed: true },
    ...controllers.value.filter(c => c in colors).map(c => ({ name: t('optim.sg.ctrl.' + c), values: track(c)[field], color: colors[c], dashed: c === 'pi' })),
  ]
  return { x: tr.time_s, pressure: lines('pressure', tr.pressure_sp), o2: lines('o2', tr.o2_sp) }
})

onMounted(async () => {
  try { report.value = await request<Report>('optimization/steamgen/') } catch { missing.value = true }
})
</script>

<template>
  <section class="panel" aria-labelledby="steamgen-title">
    <div class="panel-head"><h2 id="steamgen-title">{{ t('optim.sg.title') }}</h2></div>
    <div class="panel-body grid-body">
      <p v-if="missing" class="meta" role="status">{{ t('optim.sg.missing') }}</p>
      <template v-if="report">
        <dl class="vars">
          <div><dt>{{ t('optim.sg.manipulated') }}</dt><dd>{{ report.variables.manipulated.map(v => t('optim.sg.var.' + v)).join(sep) }}</dd></div>
          <div><dt>{{ t('optim.sg.setpointVar') }}</dt><dd>{{ report.variables.setpoint.map(v => t('optim.sg.var.' + v)).join(sep) }}</dd></div>
          <div><dt>{{ t('optim.sg.disturbance') }}</dt><dd>{{ report.variables.disturbance.map(v => t('optim.sg.var.' + v)).join(sep) }}</dd></div>
          <div><dt>{{ t('optim.sg.outputs') }}</dt><dd>{{ report.variables.outputs.map(v => t('optim.sg.var.' + v)).join(sep) }}</dd></div>
        </dl>

        <h3>{{ t('optim.sg.accuracy') }}</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th scope="col">{{ t('optim.sg.model') }}</th>
              <th v-for="o in report.variables.outputs" :key="o" scope="col">{{ t('optim.sg.var.' + o) }}{{ units[o] ? ' (' + units[o] + ')' : '' }}</th>
              <th scope="col">{{ t('optim.sg.fit') }}</th></tr></thead>
            <tbody>
              <tr v-for="m in models" :key="m" :class="{ best: m === 'composite' }">
                <th scope="row">{{ t('optim.sg.models.' + m) }}</th>
                <td v-for="(o, j) in report.variables.outputs" :key="o" class="num">{{ fmt(report.test[m].rmse_by_lead['20'][j], locale, 2) }}</td>
                <td class="num">{{ report.test[m].free_run_fit_pct ? report.test[m].free_run_fit_pct!.map(v => fmt(v, locale, 0) + '%').join(' / ') : '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="meta">{{ t('optim.sg.choice', { list: Object.entries(report.selection.per_output_choice).map(([o, m]) => t('optim.sg.var.' + o) + ': ' + t('optim.sg.models.' + m)).join(locale === 'zh' ? '；' : '; ') }) }}
          {{ signsOk ? t('optim.sg.signsOk') : t('optim.sg.signsBad') }}</p>

        <h3>{{ t('optim.sg.closedLoop') }}</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th scope="col">{{ t('optim.sg.plant') }}</th><th scope="col">{{ t('optim.sg.controller') }}</th><th scope="col">{{ t('optim.sg.kpi.objective') }}</th>
              <th scope="col">{{ t('optim.sg.kpi.pressure') }}</th><th scope="col">{{ t('optim.sg.kpi.o2') }}</th><th scope="col">{{ t('optim.sg.kpi.low', { v: fmt(report.closed_loop.settings.o2_min_pct, locale, 0) }) }}</th>
              <th scope="col">{{ t('optim.sg.kpi.travel') }}</th></tr></thead>
            <tbody>
              <template v-for="p in plants" :key="p">
                <tr v-for="(c, k) in controllers" :key="p + c" :class="{ best: best(p) === c, first: k === 0 }">
                  <th v-if="k === 0" scope="rowgroup" :rowspan="controllers.length">{{ t('optim.sg.plants.' + p) }}</th>
                  <td>{{ t('optim.sg.ctrl.' + c) }}<span v-if="best(p) === c" class="tag">{{ t('optim.sg.best') }}</span></td>
                  <td class="num">{{ fmt(run(p, c)?.objective, locale, 3) }}</td><td class="num">{{ fmt(run(p, c)?.pressure_rmse_psi, locale, 2) }}</td>
                  <td class="num">{{ fmt(run(p, c)?.o2_rmse_pct, locale, 2) }}</td><td class="num">{{ fmt(run(p, c)?.o2_below_min_s, locale, 0) }}</td>
                  <td class="num">{{ fmt(run(p, c)?.input_travel, locale, 1) }}</td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
        <p v-if="fallback.length" class="meta" data-v2-mpc-fallback>{{ t('optim.sg.watchdog', { list: fallback.map(f => t('optim.sg.plants.' + f.plant) + ' ' + f.seconds.map(s => fmt(s, locale, 0)).join('/') + ' s').join(locale === 'zh' ? '；' : '; ') }) }}</p>
        <div v-if="charts" class="charts">
          <div><h4>{{ t('optim.sg.pressureChart') }}</h4><TrendChart :series="charts.pressure" :x-values="charts.x" unit="psi" :locale="locale" :height="240" x-label="s" /></div>
          <div><h4>{{ t('optim.sg.o2Chart') }}</h4><TrendChart :series="charts.o2" :x-values="charts.x" unit="%" :locale="locale" :height="240" x-label="s" /></div>
        </div>
      </template>
      <Explain>
        <p>{{ t('optim.sg.note') }}</p>
        <p v-if="report">{{ t('optim.sg.method', { h: fmt(report.closed_loop.settings.horizon_s, locale, 0), r: fmt(report.closed_loop.settings.rate_limit_per_step, locale, 2) }) }}</p>
        <p>{{ t('optim.sg.caveat') }}</p>
      </Explain>
    </div>
  </section>
</template>

<style scoped>
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.grid-body { display: grid; gap: 12px; }
.vars { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 200px), 1fr)); gap: 8px 16px; }
.vars dt { font-size: var(--fs-meta); color: var(--text-2); }
.vars dd { margin: 0; }
h3 { font-size: var(--fs-body); }
h4 { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); margin-bottom: 4px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 560px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; vertical-align: top; }
tr.best td { font-weight: 600; }
.tag { margin-left: 6px; font-size: var(--fs-caption); border: 1px solid var(--line-strong); border-radius: var(--radius-sm); padding: 0 4px; font-weight: 500; }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 16px; }
</style>
