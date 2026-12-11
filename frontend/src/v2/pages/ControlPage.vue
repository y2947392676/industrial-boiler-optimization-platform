<script setup lang="ts">
import { chartColor } from '../chart-colors'
// Optimization & control in three steps: multi-objective load allocation (fuel vs shortfall candidates), then a
// dynamic MPC-vs-PI simulation that can start from a chosen candidate, then a comparison under identical
// conditions. Everything here is simulation, said once at the top.
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '../../components/AppIcon.vue'
import { request } from '../../workbench'
import { href, route, go } from '../router'
import { state, canAsk, openAuth } from '../state'
import { value as fmt } from '../format'
import { errorText } from '../errors'
import CommitmentPanel, { type CommitmentPlan } from '../components/CommitmentPanel.vue'
import SavingsPanel from '../components/SavingsPanel.vue'
import TodayAdvice from '../components/TodayAdvice.vue'
import SteamGenPanel from '../components/SteamGenPanel.vue'
import DispatchPanel, { type InitialPlan } from '../components/DispatchPanel.vue'

const TrendChart = defineAsyncComponent(() => import('../../components/TrendChart.vue'))
type Step = { minute: number; demand: number; delivered: number; pressure: number }
type Kpis = Record<string, number>
type Simulation = { experiment_id: number | null; configuration: Record<string, unknown>; kpis: Kpis; timesteps: Step[]
  baseline: { kpis: Kpis; timesteps: Step[] }; metadata: { pressure_bounds_bar?: number[] } }

const { t, locale } = useI18n()
const form = ref({ scenario: 'surge', strategy: 'balanced', demand_scale: 1, horizon: 120, seed: 42 })
const simulation = ref<Simulation | null>(null), saved = ref(false), status = ref(''), failure = ref(''), invalid = ref(false)
// Initial boiler loads taken from a chosen allocation candidate; null means the simulator's default start.
const initial = ref<InitialPlan | null>(null), dynamicPanel = ref<HTMLElement>()
let poll: ReturnType<typeof setTimeout> | undefined, alive = true

/** Candidate number recorded with a simulation started from an allocation candidate, if any. */
const resultCandidate = computed(() => {
  const context = simulation.value?.configuration?.selection_context as Record<string, unknown> | null | undefined
  return context?.source === 'pareto_selection' && typeof context.candidate === 'number' ? context.candidate : null
})

// Contents bar of the methods view (2026-11-25 clean-up): five long tools stacked; jump straight to one.
const toc = [{ key: 'allocation', selector: '[data-v2-dispatch]' }, { key: 'dynamic', selector: '[data-v2-dynamic]' },
  { key: 'savings', selector: '[data-v2-savings]' }, { key: 'steamgen', selector: '#steamgen-title' }]
function jump(selector: string) { document.querySelector(selector)?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }
// A unit-commitment plan handed over by the chain check; it fixes demand, duration and which boilers are on.
const commitmentPlan = ref<CommitmentPlan | null>(null)

function validate(plan: InitialPlan) {
  initial.value = plan; commitmentPlan.value = null
  dynamicPanel.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  void run()
}
// Two views (stage 3.4, 2026-11-23): today's advice for the operator, and methods and validation. The view is in the
// URL (#/control?view=methods) so it survives a reload and can be shared. Both stay mounted (v-show) so a running
// dynamic check and entered values are kept when switching.
const view = computed(() => route.value.params.get('view') === 'methods' ? 'methods' : 'today')
function setView(next: 'today' | 'methods') {
  go('control', next === 'methods' ? { view: 'methods' } : {})
}
async function checkPlan(plan: CommitmentPlan) {
  commitmentPlan.value = plan; initial.value = null
  if (view.value !== 'methods') {
    // The view follows the hash, which changes on the next hashchange event; wait for it before scrolling.
    const switched = new Promise(resolve => window.addEventListener('hashchange', () => resolve(null), { once: true }))
    setView('methods')
    await switched
  }
  await nextTick()
  dynamicPanel.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  void run()
}
function planBody(p: CommitmentPlan) {
  return { scenario: 'plan', predictor: 'physics', selected_loads: p.initial_loads,
    plan: { config_key: p.config_key, config_fingerprint: p.config_fingerprint, period_minutes: p.period_minutes, demand_tph: p.demand_tph, on: p.on,
      ...(p.valid_until ? { valid_until: p.valid_until } : {}) },
    selection_context: { source: 'unit_commitment_plan', config_key: p.config_key, periods_used: p.periods_used, periods_total: p.periods_total } }
}

async function run() {
  const f = form.value
  invalid.value = !(f.demand_scale >= .5 && f.demand_scale <= 1.5 && f.horizon >= 30 && f.horizon <= 240 && Number.isInteger(f.seed) && f.seed >= 0)
  if (invalid.value) return
  failure.value = ''; status.value = 'queued'
  try {
    const plan = commitmentPlan.value ? planBody(commitmentPlan.value)
      : initial.value ? { selected_loads: initial.value.loads, selection_context: initial.value.context } : {}
    const job = await request<{ id: string; status: string; result?: Simulation; error?: { code?: string } }>('simulate/', { ...f, ...plan, idempotency_key: crypto.randomUUID() })
    track(job.id)
  } catch (error) {
    status.value = ''
    // A 400 is a parameter problem; anything else is reported with a reviewed description, never the raw message.
    if ((error as { status?: number }).status === 400) invalid.value = true
    else failure.value = 'calculation_failed'
  }
}
function track(id: string) {
  poll = setTimeout(async () => {
    if (!alive) return
    try {
      const job = await request<{ status: string; result?: Simulation; error?: { code?: string; message?: string } }>(`jobs/${id}/`)
      if (job.status === 'succeeded' && job.result) { simulation.value = job.result; saved.value = true; status.value = '' }
      else if (['failed', 'cancelled', 'interrupted'].includes(job.status)) { status.value = ''; failure.value = job.error?.code ?? job.status }
      else { status.value = job.status; track(id) }
    } catch { track(id) }
  }, 2000)
}

const rows = computed(() => {
  const s = simulation.value
  if (!s) return []
  const m = s.kpis, b = s.baseline.kpis
  const metric = (key: string, label: string, digits: number, lowerBetter: boolean) => {
    const a = m[key], c = b[key]
    const diff = typeof a === 'number' && typeof c === 'number' ? a - c : null
    // Same only when equal at the displayed precision; a small difference is still shown as better or worse.
    const same = diff === null || Math.abs(diff) < 0.5 * 10 ** -digits
    const verdict = same ? 'same' : (diff! < 0) === lowerBetter ? 'better' : 'worse'
    const sign = (x: number) => (x > 0 ? '+' : '')
    const percent = diff !== null && c ? ` (${sign(diff)}${fmt(diff / Math.abs(c) * 100, locale.value, 1)}%)` : ''
    const change = diff === null || same ? '—' : `${sign(diff)}${fmt(diff, locale.value, digits)}${percent}`
    return { key, label: t('control.kpi.' + label), mpc: fmt(a, locale.value, digits), pi: fmt(c, locale.value, digits), change, verdict }
  }
  return [
    metric('fuel_equivalent_kg', 'fuel', 1, true), metric('delivered_t', 'delivered', 2, false), metric('unserved_t', 'unserved', 3, true),
    metric('tracking_mae', 'tracking', 3, true), metric('constraint_violations', 'violations', 0, true),
    { key: 'pressure', label: t('control.kpi.pressure'), mpc: `${fmt(m.pressure_min, locale.value, 2)}–${fmt(m.pressure_max, locale.value, 2)}`,
      pi: `${fmt(b.pressure_min, locale.value, 2)}–${fmt(b.pressure_max, locale.value, 2)}`, change: '', verdict: '' },
  ]
})
const charts = computed(() => {
  const s = simulation.value
  if (!s) return null
  const x = s.timesteps.map(step => step.minute)
  return {
    x,
    delivery: [
      { name: t('control.charts.demand'), values: s.timesteps.map(step => step.demand), color: chartColor.ref, dashed: true },
      { name: t('control.charts.mpc'), values: s.timesteps.map(step => step.delivered), color: chartColor.main },
      { name: t('control.charts.pi'), values: s.baseline.timesteps.map(step => step.delivered), color: chartColor.model, dashed: true },
    ],
    pressure: [
      { name: t('control.charts.mpc'), values: s.timesteps.map(step => step.pressure), color: chartColor.main },
      { name: t('control.charts.pi'), values: s.baseline.timesteps.map(step => step.pressure), color: chartColor.model, dashed: true },
    ],
    bounds: s.metadata.pressure_bounds_bar ?? [],
  }
})

onMounted(async () => {
  try {
    const boot = await request<{ defaults: typeof form.value; simulation: Simulation }>('bootstrap/')
    form.value = { ...form.value, ...Object.fromEntries(Object.entries(boot.defaults).filter(([k]) => k in form.value)) } as typeof form.value
    if (!simulation.value) simulation.value = boot.simulation
  } catch { /* the page still works without the example result */ }
})
onUnmounted(() => { alive = false; clearTimeout(poll) })
</script>

<template>
  <div class="control">
    <header class="page-head">
      <h1>{{ t('control.title') }}</h1>
      <p class="meta note">{{ t('control.simNote') }}</p>
    </header>

    <div class="views" role="tablist" :aria-label="t('control.views.label')">
      <button v-for="v in (['today', 'methods'] as const)" :id="'control-tab-' + v" :key="v" type="button" role="tab" class="view-tab"
              :class="{ on: view === v }" :aria-selected="view === v" :aria-controls="'control-view-' + v" :data-v2-view-tab="v" @click="setView(v)">
        <span class="view-name">{{ t('control.views.' + v) }}</span><span class="view-hint">{{ t('control.views.' + v + 'Hint') }}</span>
      </button>
    </div>

    <div v-show="view === 'today'" id="control-view-today" class="view" role="tabpanel" aria-labelledby="control-tab-today">
      <TodayAdvice />

      <p class="meta note" data-v2-demand-moved>{{ t('control.views.demandMoved') }} <a :href="href('trends', { view: 'demand' })">{{ t('control.views.demandLink') }}</a></p>

      <CommitmentPanel @check-plan="checkPlan" />
    </div>

    <div v-show="view === 'methods'" id="control-view-methods" class="view" role="tabpanel" aria-labelledby="control-tab-methods">
    <nav class="toc" :aria-label="t('control.toc.label')" data-v2-methods-toc>
      <span class="meta">{{ t('control.toc.label') }}</span>
      <button v-for="item in toc" :key="item.key" type="button" class="btn ghost" @click="jump(item.selector)">{{ t('control.toc.' + item.key) }}</button>
    </nav>

    <DispatchPanel :busy="!!status" @validate="validate" />

    <section ref="dynamicPanel" class="panel" data-v2-dynamic>
      <div class="panel-head"><h2>{{ t('control.dynamic.title') }}</h2></div>
      <div class="panel-body grid-body">
        <form class="inline" @submit.prevent="run">
          <label>{{ t('control.dynamic.scenario') }}
            <select v-model="form.scenario" class="field"><option v-for="s in ['steady', 'surge', 'derating']" :key="s" :value="s">{{ t('control.scenarios.' + s) }}</option></select>
          </label>
          <label>{{ t('control.dynamic.strategy') }}
            <select v-model="form.strategy" class="field"><option v-for="s in ['balanced', 'economy', 'tracking']" :key="s" :value="s">{{ t('control.strategies.' + s) }}</option></select>
          </label>
          <label>{{ t('control.dynamic.scale') }}<input v-model.number="form.demand_scale" class="field num" type="number" min="0.5" max="1.5" step="0.05" /></label>
          <label>{{ t('control.dynamic.horizon') }}<input v-model.number="form.horizon" class="field num" type="number" min="30" max="240" step="10" /></label>
          <label>{{ t('control.dynamic.seed') }}<input v-model.number="form.seed" class="field num" type="number" min="0" step="1" /></label>
          <button v-if="canAsk" type="submit" class="btn primary" :disabled="!!status"><Icon name="play" :size="16" />{{ status === 'running' ? t('control.dynamic.running') : status ? t('control.dynamic.queued') : t('control.dynamic.run') }}</button>
        </form>
        <p v-if="initial" class="meta" data-v2-dynamic-initial>{{ t('control.dynamic.initial', { n: initial.context.candidate, d: fmt(initial.context.demand, locale, 1) }) }}
          <button type="button" class="btn ghost" :disabled="!!status" @click="initial = null">{{ t('control.dynamic.clearInitial') }}</button></p>
        <p v-if="commitmentPlan" class="meta" data-v2-dynamic-plan>{{ t('control.dynamic.fromPlan', { n: commitmentPlan.periods_used, m: commitmentPlan.period_minutes }) }}
          <button type="button" class="btn ghost" :disabled="!!status" @click="commitmentPlan = null">{{ t('control.dynamic.clearPlan') }}</button></p>
        <p v-if="!canAsk" class="meta">{{ t('control.dynamic.signIn') }} <button v-if="!state.user" type="button" class="btn ghost" @click="openAuth('login')">{{ t('header.signIn') }}</button></p>
        <p v-if="invalid" class="meta warn" role="alert">{{ t('control.dynamic.invalid') }}</p>
        <p v-if="failure" class="meta warn" role="alert">{{ t('control.dynamic.failed', { reason: errorText(failure, locale) }) }}</p>
        <p v-if="simulation" class="meta" role="status">
          <template v-if="saved && simulation.experiment_id">{{ t('control.dynamic.savedResult', { id: simulation.experiment_id }) }} <span v-if="resultCandidate !== null" data-v2-dynamic-from>{{ t('control.dynamic.fromCandidate', { n: resultCandidate }) }}</span> <a :href="href('records')">{{ t('control.dynamic.openRecord') }}</a></template>
          <template v-else>{{ t('control.dynamic.defaultResult') }}</template>
        </p>
      </div>
    </section>

    <section v-if="simulation" class="panel">
      <div class="panel-head"><h2>{{ t('control.kpi.title') }}</h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th scope="col">{{ t('control.kpi.metric') }}</th><th scope="col">{{ t('control.kpi.mpc') }}</th><th scope="col">{{ t('control.kpi.pi') }}</th><th scope="col">{{ t('control.kpi.change') }}</th><th scope="col">{{ t('control.kpi.verdict') }}</th></tr></thead>
          <tbody>
            <tr v-for="row in rows" :key="row.key">
              <th scope="row">{{ row.label }}</th><td class="num">{{ row.mpc }}</td><td class="num">{{ row.pi }}</td><td class="num">{{ row.change }}</td>
              <td><span v-if="row.verdict" class="verdict" :class="row.verdict"><span aria-hidden="true">{{ row.verdict === 'better' ? '▲' : row.verdict === 'worse' ? '▼' : '=' }}</span> {{ t('control.kpi.' + row.verdict) }}</span></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="charts" class="charts panel-body">
        <div><h3>{{ t('control.charts.delivery') }}</h3><TrendChart :series="charts.delivery" :x-values="charts.x" unit="t/h" :locale="locale" :height="240" /></div>
        <div><h3>{{ t('control.charts.pressure') }}</h3><TrendChart :series="charts.pressure" :x-values="charts.x" :bounds="charts.bounds" unit="bar(a)" :locale="locale" :height="240" /></div>
      </div>
    </section>

    <SavingsPanel />

    <p class="meta note" data-v2-heatloss-moved>{{ t('control.views.heatlossMoved') }} <a :href="href('assets')">{{ t('control.views.heatlossLink') }}</a></p>

    <SteamGenPanel />
    </div>
  </div>
</template>

<style scoped>
.control { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; max-width: 1400px; }
.page-head { display: grid; gap: 6px; }
.view { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.views { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 8px; }
.view-tab { display: grid; gap: 2px; text-align: left; padding: 10px 14px; min-height: 44px; border: 1px solid var(--line); border-bottom: 3px solid transparent;
  border-radius: var(--radius); background: var(--surface); color: var(--text); cursor: pointer; font: inherit; }
.view-tab:hover { border-color: var(--line-strong); }
.view-tab.on { border-color: var(--accent); border-bottom-color: var(--accent); background: var(--accent-soft); }
.view-tab:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.view-name { font-weight: 600; }
.toc { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; padding: 8px 12px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); position: sticky; top: 0; z-index: 2; }
.toc .btn { min-height: 36px; }
.view-tab.on .view-name::before { content: '● '; color: var(--accent); }
.view-hint { font-size: var(--fs-meta); color: var(--text-2); }
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.warn { color: var(--alarm-medium); }
.grid-body { display: grid; gap: 12px; }
.inline { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
.inline label { display: grid; gap: 4px; font-size: var(--fs-meta); color: var(--text-2); }
.inline input { width: 120px; }
.table-wrap { overflow-x: auto; position: relative; }
table { width: 100%; border-collapse: collapse; min-width: 520px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
.total th, .total td { font-weight: 600; }
.verdict { white-space: nowrap; }
.verdict.better { color: var(--text); font-weight: 600; }
.verdict.worse { color: var(--alarm-medium); font-weight: 600; }
.verdict.same { color: var(--text-2); }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 16px; }
.charts h3 { font-size: var(--fs-body); margin-bottom: 4px; }
</style>
