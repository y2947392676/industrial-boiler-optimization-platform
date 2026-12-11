<script setup lang="ts">
// Unit commitment advice for N boilers and the operator's decision log. Advice only: nothing here
// reaches a control system, which the page states once and the API repeats in every response.
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { state, canAsk } from '../state'
import { value as fmt } from '../format'
import { errorText } from '../errors'
import { demandHandoff } from '../demand-handoff'
import Explain from './Explain.vue'
import ImplementationForm, { type ImplementationRecord } from './ImplementationForm.vue'
import { adviceChanged } from '../advice-bus'

type Violation = { boiler: string; period: number; rule: string }
type Plan = { fuel_total: number; starts: number; shortfall_t: number; excess_t: number; violations: Violation[]; schedule: { on: number[][]; steam: number[][] } }
type Spread = { samples: number; curves_with_uncertainty: boolean[]; saving_mean: number; saving_p05: number; saving_p95: number; probability_saving: number }
type Boiler = { key: string; name: string; capacity_tph: number; min_load: number; curve_source: string; sigma: number | null }
type Rec = { id: number; status: string; saving_vs_reference: number; fuel_reference: number; periods: number; created_at: string; created_by: string | null
  decided_by: string | null; decision_reason: string; decision_note: string; config_key: string; config_version: number
  implementation: ImplementationRecord | null }
type Result = {
  request: { config_key: string; demand: number[]; period_h: number; demand_basis?: string }
  checks?: Record<'upper' | 'actual', { hours: number; tonnes: number }>
  optimized: Plan & { status: string; solve_seconds: number; mip_gap: number; binaries: number; fuel_unit: string }
  baselines: Record<'all_on' | 'priority', Plan>
  uncertainty: Record<'all_on' | 'priority', Spread>
  config: { key: string; name: string; basis: string; boilers: Boiler[] }
  recommendation?: Rec
}
type ConfigRow = { key: string; version: number; name: string; preset: boolean; boilers: number; basis: string }
/** Plan payload for the dynamic check (backend optimization/chain.py dynamic_plan; api scenario 'plan'). */
export type CommitmentPlan = { config_key: string; config_fingerprint: string; period_minutes: number; demand_tph: number[]; on: number[][]
  initial_loads: number[]; periods_used: number; periods_total: number; valid_until?: string }
type Alloc = { period: number; status: string; steam_tph: number[]; fuel: number | null; uc_fuel: number; fuel_change_vs_uc: number | null
  shortfall_tph: number; excess_tph: number; ramp_limited?: boolean }
type Chain = {
  request: { config_key: string; demand: number[]; period_h: number }
  handoff: { feasible: boolean; shortfall_t: number | null; reserve_short_th: number | null; violations: Violation[]; valid_until?: string }
  allocation: Alloc[]
  tri_objective: { status: string; period: number; online?: string[]; full_demand: { fuel_range: number[]; reserve_range: number[] } | null }
  dynamic_plan: ({ available: true } & CommitmentPlan) | { available: false; reason: string }
}

const emit = defineEmits<{ checkPlan: [plan: CommitmentPlan] }>()
const { t, locale } = useI18n()
const chainResult = ref<Chain | null>(null), chainLoading = ref(false), chainFailure = ref('')
const configs = ref<ConfigRow[]>([]), selected = ref('teaching-3')
const result = ref<Result | null>(null), isExample = ref(true), loading = ref(false), failure = ref(''), invalid = ref(false)
const demandText = ref(''), period = ref(1)
// Set when the demand came from the forecast panel; cleared as soon as the operator edits the curve.
const forecastInput = ref<{ text: string; basis: string; upper: number[]; actual: number[] | null } | null>(null)
const panel = ref<HTMLElement | null>(null)
const log = ref<Rec[]>([]), counts = ref<Record<string, number>>({}), deciding = ref<number | null>(null)
type Adoption = { closed: number; accepted: number; expired_without_decision: number; adoption_rate: number | null
  rejection_reasons: Record<string, number>; estimated_saving_vs_all_on: number; estimated_saving_vs_fixed_order: number
  measured?: { implemented: number; withdrawn: number; latest_verdicts: Record<string, number> } }
const adoption = ref<Adoption | null>(null)
const decision = ref({ reason: 'equipment_not_ready', note: '' }), decisionError = ref('')
// Recommendation whose implementation form is open (3.3), and which form.
const acting = ref<{ id: number; mode: 'implement' | 'withdraw' | 'assess' } | null>(null)
async function implementationDone() {
  if (acting.value && acting.value.mode !== 'assess') acting.value = null
  await loadLog()
}
const reasons = ['equipment_not_ready', 'demand_differs', 'operating_rule', 'curve_doubt', 'other']

const current = computed(() => configs.value.find(c => c.key === selected.value))
const unit = computed(() => result.value?.optimized.fuel_unit ?? 'kg')
const plans = computed(() => {
  const r = result.value
  if (!r) return []
  const reference = r.baselines.all_on.fuel_total
  return (['optimized', 'priority', 'all_on'] as const).map(key => {
    const plan = key === 'optimized' ? r.optimized : r.baselines[key]
    const diff = plan.fuel_total - reference
    return { key, plan, diff, percent: reference ? diff / reference * 100 : 0 }
  })
})
const checks = computed(() => Object.entries(result.value?.checks ?? {}).map(([name, c]) => ({ name, hours: c.hours, tonnes: c.tonnes })))
const spread = computed(() => result.value?.uncertainty.all_on ?? null)
const hours = computed(() => (result.value?.request.demand ?? []).map((_, i) => i))
// Cell shade only repeats the printed number; it never carries information on its own.
const shade = (steam: number, capacity: number) => `color-mix(in srgb, var(--accent-strong) ${Math.round(Math.min(steam / capacity, 1) * 70)}%, var(--surface-2))`

async function loadConfigs() {
  try { configs.value = (await request<{ configs: ConfigRow[] }>('optimization/configs/')).configs } catch { configs.value = [] }
}
async function loadExample(key: string) {
  loading.value = true; failure.value = ''
  try {
    result.value = await request<Result>('optimization/commitment/example/?' + new URLSearchParams({ config: key }), undefined, { timeoutMs: 60000 })
    isExample.value = true
    demandText.value = result.value.request.demand.map(v => String(v)).join(', ')
    period.value = result.value.request.period_h
  } catch { failure.value = 'calculation_failed' } finally { loading.value = false }
}
async function loadLog() {
  if (!state.user) { log.value = []; return }
  try {
    const data = await request<{ recommendations: Rec[]; counts: Record<string, number>; adoption?: Adoption }>('optimization/recommendations/?limit=20')
    log.value = data.recommendations; counts.value = data.counts; adoption.value = data.adoption ?? null
    adviceChanged()
  } catch { log.value = [] }
}

function parseDemand() {
  const values = demandText.value.split(/[\s,;，；]+/).filter(Boolean).map(Number)
  return values.length >= 1 && values.length <= 96 && values.every(v => Number.isFinite(v) && v >= 0 && v <= 5000) ? values : null
}
async function calculate(save: boolean) {
  const demand = parseDemand()
  invalid.value = !demand || !(period.value >= 0.25 && period.value <= 4)
  if (invalid.value || !demand) return
  loading.value = true; failure.value = ''
  try {
    const body: Record<string, unknown> = { config_key: selected.value, demand, period_h: period.value, save }
    const f = forecastInput.value
    if (f && f.text === demandText.value && period.value === 1) {
      body.demand_basis = f.basis
      body.checks = { upper: f.upper, ...(f.actual ? { actual: f.actual } : {}) }
    }
    if (current.value && !current.value.preset) body.config_version = current.value.version
    result.value = await request<Result>('optimization/commitment/', body, { timeoutMs: 60000 })
    isExample.value = false
    if (save) await loadLog()
  } catch (error) {
    const code = (error as { code?: string }).code
    failure.value = code === 'optimizer_busy' ? 'busy' : code ?? 'calculation_failed'
  } finally { loading.value = false }
}

// Chain check on the same configuration, demand and period as the commitment shown; nothing is saved.
async function checkChain() {
  const demand = parseDemand()
  invalid.value = !demand || !(period.value >= 0.25 && period.value <= 4)
  if (invalid.value || !demand) return
  chainLoading.value = true; chainFailure.value = ''; chainResult.value = null
  try {
    const body: Record<string, unknown> = { config_key: selected.value, demand, period_h: period.value }
    if (current.value && !current.value.preset) body.config_version = current.value.version
    chainResult.value = await request<Chain>('optimization/chain/', body, { timeoutMs: 90000 })
  } catch (error) {
    const code = (error as { code?: string }).code
    chainFailure.value = code === 'optimizer_busy' ? 'busy' : code ?? 'calculation_failed'
  } finally { chainLoading.value = false }
}
const chainHours = computed(() => (chainResult.value?.allocation ?? []).map(a => a.period))
const tri = computed(() => chainResult.value?.tri_objective ?? null)
const unavailableReason = computed(() => {
  const plan = chainResult.value?.dynamic_plan
  return plan && 'reason' in plan ? plan.reason : ''
})
function sendPlan() {
  const plan = chainResult.value?.dynamic_plan
  if (plan && plan.available) emit('checkPlan', plan)
}
// A different configuration, demand or period makes the chain result stale.
watch([selected, demandText, period], () => { chainResult.value = null; chainFailure.value = '' })

async function decide(id: number, verdict: 'accept' | 'reject') {
  decisionError.value = ''
  try {
    await request(`optimization/recommendations/${id}/decide/`, verdict === 'accept' ? { decision: 'accept' } : { decision: 'reject', ...decision.value })
    deciding.value = null; decision.value = { reason: 'equipment_not_ready', note: '' }
    await loadLog()
  } catch (error) { decisionError.value = (error as { code?: string }).code ?? 'unspecified_error' }
}

// A forecast handed over from Trends & forecasts (2026-11-25: on another page, so usually before this panel mounts).
// The pending item is taken once and cleared, so coming back to the page later does not re-apply it.
async function applyHandoff() {
  const item = demandHandoff.pending
  if (!item) return
  demandHandoff.pending = null
  if (configs.value.some(c => c.key === item.configKey) && selected.value !== item.configKey) selected.value = item.configKey
  demandText.value = item.demand.join(', '); period.value = 1
  forecastInput.value = { text: demandText.value, basis: item.basis, upper: item.upper, actual: item.actual }
  panel.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  if (canAsk.value) await calculate(false)
}
watch(() => demandHandoff.seq, () => { void applyHandoff() })
watch(demandText, text => { if (forecastInput.value && text !== forecastInput.value.text) forecastInput.value = null })
watch(selected, key => { if (configs.value.find(c => c.key === key)?.preset) void loadExample(key); else { result.value = null } })
watch(() => state.user, () => { void loadConfigs(); void loadLog() })
onMounted(async () => {
  void loadExample(selected.value); void loadLog()
  await loadConfigs()
  await applyHandoff()
})
</script>

<template>
  <section ref="panel" class="panel" aria-labelledby="commitment-title">
    <div class="panel-head"><h2 id="commitment-title">{{ t('optim.commit.title') }}</h2></div>
    <div class="panel-body grid-body">
      <form class="inline" @submit.prevent="calculate(false)">
        <label>{{ t('optim.commit.config') }}
          <select v-model="selected" class="field">
            <option v-for="c in configs" :key="c.key + c.version" :value="c.key">{{ c.name }}{{ c.preset ? '' : ' · ' + t('optim.commit.version', { v: c.version }) }}</option>
          </select>
        </label>
        <label class="wide">{{ t('optim.commit.demand') }}<input v-model="demandText" class="field" inputmode="decimal" :aria-invalid="invalid" /></label>
        <label>{{ t('optim.commit.period') }}<input v-model.number="period" class="field num" type="number" min="0.25" max="4" step="0.25" /></label>
        <template v-if="canAsk">
          <button type="submit" class="btn" :disabled="loading">{{ t('optim.commit.calculate') }}</button>
          <button type="button" class="btn primary" :disabled="loading" @click="calculate(true)">{{ t('optim.commit.save') }}</button>
        </template>
      </form>
      <p v-if="!canAsk" class="meta">{{ t('optim.commit.signIn') }} <button v-if="!state.user" type="button" class="btn ghost" @click="state.loginOpen = true">{{ t('header.signIn') }}</button></p>
      <p v-if="invalid" class="meta warn" role="alert">{{ t('optim.commit.invalid') }}</p>
      <p v-if="failure" class="meta warn" role="alert">{{ failure === 'busy' ? t('optim.commit.busy') : t('optim.commit.failed', { reason: errorText(failure, locale) }) }}</p>
      <p v-if="loading" class="meta" role="status">{{ t('common.loading') }}</p>
      <p v-if="forecastInput" class="meta note" data-commit-forecast>{{ t('optim.commit.fromForecast') }}</p>

      <template v-if="result && !loading">
        <p class="meta" role="status">{{ isExample ? t('optim.commit.example') : t('optim.commit.computed') }}
          <template v-if="result.recommendation"> · {{ t('optim.commit.saved', { id: result.recommendation.id }) }}</template></p>
        <div class="table-wrap">
          <table>
            <caption class="sr">{{ t('optim.commit.boilers') }}</caption>
            <thead><tr><th scope="col">{{ t('optim.commit.boiler') }}</th><th scope="col">{{ t('optim.commit.capacity') }}</th><th scope="col">{{ t('optim.commit.minLoad') }}</th>
              <th scope="col">{{ t('optim.commit.curve') }}</th><th scope="col">{{ t('optim.commit.sigma') }}</th></tr></thead>
            <tbody>
              <tr v-for="b in result.config.boilers" :key="b.key">
                <th scope="row">{{ b.name }}</th><td class="num">{{ fmt(b.capacity_tph, locale, 1) }}</td><td class="num">{{ fmt(b.min_load * 100, locale, 0) }}%</td>
                <td>{{ t('optim.source.' + b.curve_source) }}</td><td class="num">{{ b.sigma === null ? t('optim.commit.unknown') : '±' + fmt(b.sigma * 100, locale, 1) + '%' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="table-wrap">
          <table>
            <thead><tr><th scope="col">{{ t('optim.commit.plan') }}</th><th scope="col">{{ t('optim.commit.fuel', { unit }) }}</th><th scope="col">{{ t('optim.commit.vsAllOn') }}</th>
              <th scope="col">{{ t('optim.commit.starts') }}</th><th scope="col">{{ t('optim.commit.shortfall') }}</th><th scope="col">{{ t('optim.commit.rules') }}</th></tr></thead>
            <tbody>
              <tr v-for="p in plans" :key="p.key" :class="{ best: p.key === 'optimized' }">
                <th scope="row">{{ t('optim.plan.' + p.key) }}</th><td class="num">{{ fmt(p.plan.fuel_total, locale, 0) }}</td>
                <td class="num">{{ p.key === 'all_on' ? '—' : `${fmt(p.diff, locale, 0)} (${fmt(p.percent, locale, 2)}%)` }}</td>
                <td class="num">{{ p.plan.starts }}</td><td class="num">{{ fmt(p.plan.shortfall_t, locale, 2) }}</td>
                <td>{{ p.plan.violations.length ? t('optim.commit.violations', { n: p.plan.violations.length }) : t('optim.commit.none') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-for="c in checks" :key="c.name" class="check" :class="{ short: c.hours > 0 }" :data-commit-check="c.name">
          {{ c.hours ? t('optim.commit.check.' + c.name, { h: c.hours, t: fmt(c.tonnes, locale, 1) }) : t('optim.commit.check.' + c.name + 'Ok') }}</p>
        <p v-if="spread" class="meta">{{ t('optim.commit.spread', { mean: fmt(spread.saving_mean, locale, 0), lo: fmt(spread.saving_p05, locale, 0), hi: fmt(spread.saving_p95, locale, 0),
          prob: fmt(spread.probability_saving * 100, locale, 0), unit, n: spread.samples }) }}
          <template v-if="spread.curves_with_uncertainty.includes(false)"> {{ t('optim.commit.spreadPartial') }}</template></p>

        <h3>{{ t('optim.commit.schedule') }}</h3>
        <div class="table-wrap schedule" tabindex="0" :aria-label="t('optim.commit.schedule')">
          <table>
            <thead><tr><th scope="col">{{ t('optim.commit.hour') }}</th><th v-for="h in hours" :key="h" scope="col" class="num">{{ h + 1 }}</th></tr></thead>
            <tbody>
              <tr class="demand"><th scope="row">{{ t('optim.commit.demandRow') }}</th><td v-for="h in hours" :key="h" class="num">{{ fmt(result.request.demand[h], locale, 0) }}</td></tr>
              <tr v-for="(b, i) in result.config.boilers" :key="b.key">
                <th scope="row">{{ b.name }}</th>
                <td v-for="h in hours" :key="h" class="num cell" :class="{ off: !result.optimized.schedule.on[i][h] }"
                    :style="result.optimized.schedule.on[i][h] ? { background: shade(result.optimized.schedule.steam[i][h], b.capacity_tph) } : {}">
                  {{ result.optimized.schedule.on[i][h] ? fmt(result.optimized.schedule.steam[i][h], locale, 1) : t('optim.commit.off') }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="meta">{{ t('optim.commit.solver', { status: t('optim.status.' + result.optimized.status), s: fmt(result.optimized.solve_seconds, locale, 1),
          gap: fmt(result.optimized.mip_gap * 100, locale, 3), n: result.optimized.binaries }) }} {{ t('optim.commit.assumption') }}</p>

        <div class="chain" data-v2-chain>
          <h3>{{ t('optim.chain.title') }}</h3>
          <div v-if="canAsk"><button type="button" class="btn" :disabled="chainLoading || loading" @click="checkChain">{{ t('optim.chain.run') }}</button></div>
          <p v-if="chainLoading" class="meta" role="status">{{ t('common.loading') }}</p>
          <p v-if="chainFailure" class="meta warn" role="alert">{{ chainFailure === 'busy' ? t('optim.commit.busy') : t('optim.chain.failed', { reason: errorText(chainFailure, locale) }) }}</p>
          <template v-if="chainResult && !chainLoading">
            <p class="check" :class="{ short: !chainResult.handoff.feasible }" data-v2-chain-feasible role="status">
              {{ chainResult.handoff.feasible ? t('optim.chain.feasible') : t('optim.chain.infeasible', { s: fmt(chainResult.handoff.shortfall_t ?? 0, locale, 2),
                r: fmt(chainResult.handoff.reserve_short_th ?? 0, locale, 2), v: chainResult.handoff.violations.length }) }}</p>
            <div class="table-wrap schedule" tabindex="0" :aria-label="t('optim.chain.alloc')">
              <table>
                <caption class="sr">{{ t('optim.chain.alloc') }}</caption>
                <thead><tr><th scope="col">{{ t('optim.commit.hour') }}</th><th v-for="h in chainHours" :key="h" scope="col" class="num">{{ h + 1 }}</th></tr></thead>
                <tbody>
                  <tr class="demand"><th scope="row">{{ t('optim.commit.demandRow') }}</th><td v-for="h in chainHours" :key="h" class="num">{{ fmt(chainResult.request.demand[h], locale, 0) }}</td></tr>
                  <tr v-for="(b, i) in result.config.boilers" :key="b.key">
                    <th scope="row">{{ b.name }}</th>
                    <td v-for="a in chainResult.allocation" :key="a.period" class="num cell" :class="{ off: !a.steam_tph[i] }"
                        :style="a.steam_tph[i] ? { background: shade(a.steam_tph[i], b.capacity_tph) } : {}">
                      {{ a.steam_tph[i] ? fmt(a.steam_tph[i], locale, 1) : t('optim.commit.off') }}</td>
                  </tr>
                  <tr><th scope="row">{{ t('optim.chain.fuelChange', { unit }) }}</th>
                    <td v-for="a in chainResult.allocation" :key="a.period" class="num">{{ a.fuel_change_vs_uc === null ? '—' : fmt(a.fuel_change_vs_uc, locale, 1) }}</td></tr>
                  <tr><th scope="row">{{ t('optim.chain.shortfallRow') }}</th>
                    <td v-for="a in chainResult.allocation" :key="a.period" class="num" :class="{ warn: a.shortfall_tph > 0 }">
                      {{ fmt(a.shortfall_tph, locale, 1) }}<template v-if="a.ramp_limited"> · {{ t('optim.chain.ramp') }}</template></td></tr>
                </tbody>
              </table>
            </div>
            <p v-if="tri" class="meta" data-v2-chain-tri>
              <template v-if="tri.status === 'ok' && tri.full_demand">{{ t('optim.chain.triOk', { p: tri.period + 1, n: tri.online?.length ?? 0, unit,
                f0: fmt(tri.full_demand.fuel_range[0], locale, 0), f1: fmt(tri.full_demand.fuel_range[1], locale, 0),
                r0: fmt(tri.full_demand.reserve_range[0], locale, 2), r1: fmt(tri.full_demand.reserve_range[1], locale, 2) }) }}</template>
              <template v-else>{{ t('optim.chain.triOther', { p: tri.period + 1, reason: t('optim.chain.tri.' + (['below_minimum', 'shortfall', 'solver_incomplete', 'quality_unavailable', 'no_unit_online'].includes(tri.status) ? tri.status : 'no_solution')) }) }}</template>
            </p>
            <p v-if="chainResult.handoff.valid_until" class="meta">{{ t('optim.chain.validUntil', { time: new Date(chainResult.handoff.valid_until).toLocaleString(locale) }) }}</p>
            <template v-if="chainResult.dynamic_plan.available">
              <div><button type="button" class="btn primary" data-v2-chain-dynamic @click="sendPlan">{{ t('optim.chain.dynamic', { n: chainResult.dynamic_plan.periods_used }) }}</button></div>
              <p class="meta">{{ t('optim.chain.dynamicNote') }}</p>
            </template>
            <p v-else class="meta" data-v2-chain-unavailable>{{ t('optim.chain.unavailable.' + unavailableReason) }}</p>
          </template>
          <Explain><p>{{ t('optim.chain.note') }}</p></Explain>
        </div>
      </template>
      <Explain><p>{{ t('optim.commit.note') }}</p></Explain>
    </div>
  </section>

  <section class="panel" aria-labelledby="advice-log-title">
    <div class="panel-head"><h2 id="advice-log-title">{{ t('optim.log.title') }}</h2>
      <span v-if="state.user" class="meta">{{ t('optim.log.counts', { p: counts.pending ?? 0, a: counts.accepted ?? 0, r: counts.rejected ?? 0 }) }}</span></div>
    <div class="panel-body grid-body">
      <p v-if="state.user && adoption && adoption.closed" class="meta" data-v2-adoption>{{ t('optim.log.adoption', {
        r: fmt((adoption.adoption_rate ?? 0) * 100, locale, 0), a: adoption.accepted, c: adoption.closed, e: adoption.expired_without_decision,
        s: fmt(adoption.estimated_saving_vs_all_on, locale, 0), f: fmt(adoption.estimated_saving_vs_fixed_order, locale, 0), unit }) }}<template v-if="Object.keys(adoption.rejection_reasons).length">
        · {{ t('optim.log.reasonsLine') }}{{ Object.entries(adoption.rejection_reasons).map(([k, n]) => t('optim.log.reasons.' + k) + ' ' + n).join(locale === 'zh' ? '、' : ', ') }}</template></p>
      <p v-if="state.user && adoption?.measured && adoption.measured.implemented" class="meta" data-v2-measured>{{ t('optim.impl.measuredLine', {
        i: adoption.measured.implemented, w: adoption.measured.withdrawn }) }}{{ Object.entries(adoption.measured.latest_verdicts).map(([k, n]) =>
        t('optim.impl.verdictCount.' + k.replace('_interim', '')) + (k.endsWith('_interim') ? ' (' + t('optim.impl.interim') + ')' : '') + ' ' + n).join(locale === 'zh' ? '、' : ', ') }}</p>
      <p v-if="!state.user" class="meta">{{ t('optim.log.signIn') }}</p>
      <p v-else-if="!log.length" class="meta">{{ t('optim.log.empty') }}</p>
      <p v-if="decisionError" class="meta warn" role="alert">{{ errorText(decisionError, locale) }}</p>
      <div v-if="log.length" class="table-wrap">
        <table>
          <thead><tr><th scope="col">#</th><th scope="col">{{ t('optim.log.created') }}</th><th scope="col">{{ t('optim.log.config') }}</th><th scope="col">{{ t('optim.log.saving', { unit }) }}</th>
            <th scope="col">{{ t('optim.log.status') }}</th><th scope="col">{{ t('optim.log.decision') }}</th><th scope="col">{{ t('optim.impl.column') }}</th></tr></thead>
          <tbody>
            <tr v-for="r in log" :key="r.id">
              <th scope="row">{{ r.id }}</th><td>{{ new Date(r.created_at).toLocaleString(locale) }}<span v-if="r.created_by" class="meta"> · {{ r.created_by }}</span></td>
              <td>{{ r.config_key }}{{ r.config_version ? ' v' + r.config_version : '' }} · {{ t('optim.log.periods', { n: r.periods }) }}</td>
              <td class="num">{{ fmt(r.saving_vs_reference, locale, 0) }}</td>
              <td><span class="status" :class="r.status">{{ t('optim.log.state.' + r.status) }}</span></td>
              <td>
                <template v-if="r.status === 'pending' && canAsk">
                  <div v-if="deciding !== r.id" class="actions">
                    <button type="button" class="btn" @click="decide(r.id, 'accept')">{{ t('optim.log.accept') }}</button>
                    <button type="button" class="btn ghost" @click="deciding = r.id">{{ t('optim.log.reject') }}</button>
                  </div>
                  <form v-else class="inline" @submit.prevent="decide(r.id, 'reject')">
                    <label>{{ t('optim.log.reason') }}<select v-model="decision.reason" class="field"><option v-for="x in reasons" :key="x" :value="x">{{ t('optim.log.reasons.' + x) }}</option></select></label>
                    <label>{{ t('optim.log.noteLabel') }}<input v-model="decision.note" class="field" maxlength="500" /></label>
                    <button type="submit" class="btn primary">{{ t('optim.log.submit') }}</button>
                    <button type="button" class="btn ghost" @click="deciding = null">{{ t('optim.log.cancel') }}</button>
                  </form>
                </template>
                <template v-else-if="r.decided_by">{{ r.decided_by }}<template v-if="r.decision_reason"> · {{ t('optim.log.reasons.' + r.decision_reason) }}</template>
                  <template v-if="r.decision_note"> · {{ r.decision_note }}</template></template>
                <template v-else>—</template>
              </td>
              <td data-v2-impl-cell>
                <template v-if="r.implementation">
                  <span class="status" :class="r.implementation.status">{{ t('optim.impl.state.' + r.implementation.status, {
                    time: new Date(r.implementation.status === 'withdrawn' && r.implementation.withdrawn_at ? r.implementation.withdrawn_at : r.implementation.implemented_at).toLocaleString(locale) }) }}</span>
                  <span class="meta"> · {{ t('optim.impl.follow.' + r.implementation.followed) }}</span>
                  <div v-if="r.implementation.latest_assessment" class="meta">{{ t('optim.impl.latest', { n: r.implementation.assessments }) }}
                    {{ t('savings.verdictShort.' + r.implementation.latest_assessment.verdict) }}<template v-if="r.implementation.latest_assessment.saving_pct !== null">
                    {{ fmt(r.implementation.latest_assessment.saving_pct, locale, 2) }}% ± {{ fmt(r.implementation.latest_assessment.uncertainty_pct ?? 0, locale, 2) }}%</template><template v-if="r.implementation.latest_assessment.interim"> · {{ t('optim.impl.interim') }}</template></div>
                  <div v-else class="meta">{{ t('optim.impl.notAssessed') }}</div>
                  <div v-if="canAsk" class="actions">
                    <button type="button" class="btn ghost" @click="acting = { id: r.id, mode: 'assess' }">{{ t('optim.impl.assessButton') }}</button>
                    <button v-if="r.implementation.status === 'implemented'" type="button" class="btn ghost" @click="acting = { id: r.id, mode: 'withdraw' }">{{ t('optim.impl.withdrawButton') }}</button>
                  </div>
                </template>
                <button v-else-if="r.status === 'accepted' && canAsk" type="button" class="btn" data-v2-impl-record @click="acting = { id: r.id, mode: 'implement' }">{{ t('optim.impl.recordButton') }}</button>
                <template v-else>—</template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <ImplementationForm v-if="acting && canAsk" :key="acting.id + acting.mode" :rec-id="acting.id" :mode="acting.mode" @done="implementationDone" @cancel="acting = null" />
      <Explain><p>{{ t('optim.log.note') }}</p></Explain>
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
.inline .wide { flex: 1 1 320px; }
.inline .wide input { width: 100%; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 520px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
tr.best th, tr.best td { font-weight: 600; }
h3 { font-size: var(--fs-body); }
.schedule table { min-width: 0; width: auto; }
.schedule th, .schedule td { padding: 6px 6px; font-size: var(--fs-meta); white-space: nowrap; }
.schedule .cell { min-width: 40px; text-align: right; color: var(--text); }
.schedule .off { color: var(--muted); background: transparent; }
.schedule tr.demand td { color: var(--text-2); }
.actions { display: flex; gap: 8px; flex-wrap: wrap; }
.status.pending { color: var(--alarm-low); font-weight: 600; }
.status.accepted { color: var(--text); font-weight: 600; }
.status.rejected, .status.expired, .status.withdrawn { color: var(--text-2); }
.status.implemented { color: var(--text); font-weight: 600; }
.check { margin: 0; padding: 6px 10px; border-left: 3px solid var(--accent); background: var(--surface-2); border-radius: var(--radius); }
.check.short { border-left-color: var(--alarm-medium); }
.chain { display: grid; gap: 12px; padding-top: 12px; border-top: 1px solid var(--line); }
.schedule td.warn { color: var(--alarm-medium); }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
