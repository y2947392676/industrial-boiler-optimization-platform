<script setup lang="ts">
// Multi-objective load allocation (moved from the original interface's "Optimize" workspace, 2026-11-09).
// Fuel and steam shortfall are traded off by the ε-constraint method; each candidate is one allocation of
// the three boilers. The calculation is the read-only reference endpoint (nothing saved or queued), so
// guests can explore it; taking a candidate into the dynamic check needs an operator or administrator.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Explain from './Explain.vue'
import ParetoChart from '../../components/ParetoChart.vue'
import Pareto3D from './Pareto3D.vue'
import { request } from '../../workbench'
import { canAsk, state, openAuth } from '../state'
import { value as fmt } from '../format'

export type InitialPlan = { loads: number[]; context: Record<string, unknown> }
type Allocation = { id: string; name: string; load: number; steam: number; fuel: number; efficiency: number }
type Candidate = { id: number | string; steam: number; fuel: number; unmet: number; oversupply?: number; solver_success?: boolean; allocations: Allocation[] }
type TriPoint = { id: number; steam: number; fuel: number; fast_reserve: number; reserve_by_boiler: number[]; unmet: number; allocations: Allocation[] }
type Tri = { status?: 'ok' | 'shortfall' | 'solver_incomplete' | 'below_minimum' | 'no_solution'; minimum_output?: number; reserve_window_s: number; points: TriPoint[]
  full_demand: null | { meets_demand?: boolean; shortfall_cause?: 'capacity' | 'solver' | null; shortfall?: number; cheapest_id: number; max_reserve_id: number; recommended_id: number; fuel_range: number[]; reserve_range: number[] } }
type Reference = { demand: number; pareto: Candidate[]; selected: Candidate; algorithm_comparison: { best_fuel: number; methods: { key: string; fuel: number }[] }; tri_objective?: Tri }

defineProps<{ busy: boolean }>()
const emit = defineEmits<{ validate: [plan: InitialPlan] }>()
const { t, locale } = useI18n()

const demand = ref(46), reference = ref<Reference | null>(null), failed = ref(false), loading = ref(false), chosen = ref(0)
const points = computed(() => reference.value?.pareto ?? [])
const point = computed(() => points.value[chosen.value] ?? null)
// The shared chart labels points by string id.
const chartPoints = computed(() => points.value.map(p => ({ ...p, id: String(p.id) })))
const pending = computed(() => !!reference.value && Number(demand.value) !== reference.value.demand)

const saving = computed(() => {
  const methods = reference.value?.algorithm_comparison.methods ?? []
  const proportional = methods.find(m => m.key === 'proportional')
  const best = reference.value?.algorithm_comparison.best_fuel
  if (!proportional || typeof best !== 'number' || proportional.fuel <= 0) return null
  return Math.round((proportional.fuel - best) / proportional.fuel * 1000) / 10
})

// Three objectives (2026-11-13): fuel, delivered steam, fast reserve.
// Shown only when the server returned points; below the plants minimum output it reports that instead (2026-11-18).
const triRaw = computed(() => reference.value?.tri_objective ?? null)
const tri = computed(() => triRaw.value && triRaw.value.full_demand && triRaw.value.points.length ? triRaw.value as Tri & { full_demand: NonNullable<Tri['full_demand']> } : null)
const triMeets = computed(() => tri.value?.full_demand.meets_demand !== false)
const triChosen = ref(0)
const triPoint = computed(() => tri.value?.points.find(p => p.id === triChosen.value) ?? null)
const triFull = computed(() => {
  const pts = tri.value?.points ?? []
  if (triMeets.value) return pts.filter(p => p.unmet < 1e-4).sort((a, b) => a.fast_reserve - b.fast_reserve)
  const top = Math.max(...pts.map(p => p.steam))
  return pts.filter(p => p.steam >= top - 1e-6).sort((a, b) => a.fast_reserve - b.fast_reserve)
})
const tri3d = computed(() => (tri.value?.points ?? []).map(p => ({ id: p.id, x: p.fast_reserve, y: p.fuel, z: p.steam, full: p.unmet < 1e-4 })))
const triCheapest = computed(() => tri.value?.points.find(p => p.id === tri.value?.full_demand.cheapest_id) ?? null)
const triWindow = computed(() => Math.round(tri.value?.reserve_window_s ?? 0))
const pct = (a: number, b: number) => b > 0 ? (a - b) / b * 100 : 0
const signed = (v: number) => (v >= 0 ? '+' : '−') + fmt(Math.abs(v), locale.value, 1)
const triSummary = computed(() => {
  const t3 = tri.value, rec = t3?.points.find(p => p.id === t3.full_demand.recommended_id), low = triCheapest.value
  if (!t3 || !rec || !low) return ''
  const f = t3.full_demand
  if (!triMeets.value) return t(f.shortfall_cause === 'solver' ? 'control.tri.solverIncomplete' : 'control.tri.shortfall', { s: fmt(f.shortfall ?? rec.unmet, locale.value, 1), c: fmt(rec.steam, locale.value, 1) })
  return t('control.tri.summary', { r0: fmt(f.reserve_range[0], locale.value, 2), r1: fmt(f.reserve_range[1], locale.value, 2),
    f0: fmt(f.fuel_range[0], locale.value, 0), f1: fmt(f.fuel_range[1], locale.value, 0),
    df: fmt(pct(rec.fuel, low.fuel), locale.value, 2), dr: fmt(pct(rec.fast_reserve, low.fast_reserve), locale.value, 1) })
})
const triTags = (p: TriPoint) => {
  const f = tri.value?.full_demand, tags: string[] = []
  if (!f) return tags
  if (p.id === f.recommended_id) tags.push(t(triMeets.value ? 'control.tri.recommended' : 'control.tri.shortfallTag'))
  if (p.id === f.cheapest_id) tags.push(t('control.tri.cheapest'))
  if (p.id === f.max_reserve_id) tags.push(t('control.tri.richest'))
  return tags
}
const triUsable = computed(() => !!triPoint.value && triPoint.value.allocations.length === 3 && !pending.value)

function validateTri() {
  const p = triPoint.value, r = reference.value
  if (!p || !r || !triUsable.value) return
  const loads = p.allocations.map(a => Math.min(1, Math.max(0.12, Math.round(a.load * 10000) / 10000)))
  emit('validate', { loads, context: { source: 'tri_objective_selection', point_id: p.id, demand: r.demand, fuel: p.fuel,
    fast_reserve: p.fast_reserve, unmet: p.unmet, meaning: 'Initial load allocation only; both controllers may adjust subsequent loads.' } })
}

async function calculate() {
  failed.value = false; loading.value = true
  try {
    const result = await request<Reference>('optimize/reference/?' + new URLSearchParams({ demand: String(demand.value) }))
    reference.value = result
    // Start on the candidate the server recommends: the lowest-fuel allocation that meets the demand.
    chosen.value = Math.max(0, result.pareto.findIndex(p => p.id === result.selected.id))
    if (result.tri_objective?.full_demand) triChosen.value = result.tri_objective.full_demand.recommended_id
  } catch { failed.value = true; reference.value = null }
  finally { loading.value = false }
}

const status = (p: Candidate) => p.solver_success === false ? 'fallback' : p.solver_success !== true ? 'unknown'
  : p.unmet > 1e-5 ? 'shortfall' : (p.oversupply ?? 0) > 1e-5 ? 'oversupply' : 'met'
const badge = (p: Candidate) => ({ fallback: 'bad', unknown: 'bad', shortfall: 'warn', oversupply: 'warn', met: 'ok' })[status(p)]
const usable = computed(() => !!point.value && point.value.solver_success === true && point.value.allocations.length === 3 && !pending.value)

function validate() {
  const p = point.value, r = reference.value
  if (!p || !r || !usable.value) return
  // The server accepts loads in 0.12..1.00; solver output can sit a rounding error outside that range.
  const loads = p.allocations.map(a => Math.min(1, Math.max(0.12, Math.round(a.load * 10000) / 10000)))
  emit('validate', { loads, context: { source: 'pareto_selection', point_id: p.id, candidate: chosen.value + 1, demand: r.demand,
    fuel: p.fuel, unmet: p.unmet, meaning: 'Initial load allocation only; both controllers may adjust subsequent loads.' } })
}

onMounted(calculate)
</script>

<template>
  <section class="panel" data-v2-dispatch>
    <div class="panel-head"><h2>{{ t('control.allocation.title') }}</h2></div>
    <div class="panel-body grid-body">
      <form class="inline" @submit.prevent="calculate">
        <label>{{ t('control.allocation.demand') }}<input v-model.number="demand" class="field num" type="number" min="1" max="110" step="0.1" required data-v2-dispatch-demand /></label>
        <button type="submit" class="btn" :disabled="loading" data-v2-dispatch-calculate>{{ loading ? t('control.allocation.calculating') : t('control.allocation.calculate') }}</button>
        <span v-if="pending" class="meta warn" data-v2-dispatch-pending>{{ t('control.allocation.pending') }}</span>
      </form>
      <p v-if="failed" class="meta warn" role="status">{{ t('control.allocation.failed') }}</p>

      <div v-if="reference && point" class="split">
        <div class="curve" data-v2-dispatch-curve>
          <h3>{{ t('control.allocation.curve') }}</h3>
          <p class="meta">{{ t('control.allocation.curveHint') }}</p>
          <ParetoChart :points="chartPoints" :selected="chosen" :locale="locale" :fuel-label="t('control.allocation.fuelAxis')"
            :unmet-label="t('control.allocation.shortfallAxis')" :selected-label="t('control.allocation.candidate')" @select="chosen = $event" />
        </div>

        <div class="chosen" data-v2-dispatch-selected>
          <h3>{{ t('control.allocation.selected', { n: chosen + 1 }) }} · <span class="state" :class="badge(point)" data-v2-dispatch-status>{{ t('control.allocation.status.' + status(point)) }}</span></h3>
          <dl class="summary">
            <div><dt>{{ t('control.allocation.fuelRate') }}</dt><dd class="num">{{ fmt(point.fuel, locale, 1) }} <small>kg/h</small></dd></div>
            <div><dt>{{ t('control.allocation.steamDemand') }}</dt><dd class="num">{{ fmt(point.steam, locale, 1) }} / {{ fmt(reference.demand, locale, 1) }} <small>t/h</small></dd></div>
          </dl>
          <div class="table-wrap">
            <table>
              <thead><tr><th scope="col">{{ t('control.allocation.boiler') }}</th><th scope="col">{{ t('control.allocation.load') }}</th><th scope="col">{{ t('control.allocation.steam') }}</th><th scope="col">{{ t('control.allocation.fuel') }}</th><th scope="col">{{ t('control.allocation.efficiency') }}</th></tr></thead>
              <tbody>
                <tr v-for="a in point.allocations" :key="a.id">
                  <th scope="row">{{ a.name }}</th><td class="num">{{ fmt(a.load * 100, locale, 1) }}%</td><td class="num">{{ fmt(a.steam, locale, 2) }}</td>
                  <td class="num">{{ fmt(a.fuel, locale, 1) }}</td><td class="num">{{ fmt(a.efficiency * 100, locale, 1) }}%</td>
                </tr>
                <tr class="total"><th scope="row">{{ t('control.allocation.total') }}</th><td></td><td class="num">{{ fmt(point.steam, locale, 2) }}</td><td class="num">{{ fmt(point.fuel, locale, 1) }}</td><td></td></tr>
              </tbody>
            </table>
          </div>
          <template v-if="canAsk">
            <button type="button" class="btn primary" :disabled="!usable || busy" data-v2-dispatch-validate @click="validate">{{ t('control.allocation.validate') }}</button>
            <p class="meta">{{ t('control.allocation.validateNote') }}</p>
          </template>
          <p v-else class="meta">{{ t('control.allocation.signIn') }} <button v-if="!state.user" type="button" class="btn ghost" @click="openAuth('login')">{{ t('header.signIn') }}</button></p>
        </div>
      </div>

      <details v-if="points.length" class="all" data-v2-dispatch-table>
        <summary>{{ t('control.allocation.all', { n: points.length }) }}</summary>
        <div class="table-wrap">
          <table>
            <thead><tr><th scope="col">{{ t('control.allocation.candidate') }}</th><th scope="col">{{ t('control.allocation.steam') }}</th><th scope="col">{{ t('control.allocation.fuel') }}</th><th scope="col">{{ t('control.allocation.shortfall') }}</th><th scope="col">{{ t('control.allocation.oversupply') }}</th><th scope="col">{{ t('control.allocation.statusTitle') }}</th></tr></thead>
            <tbody>
              <tr v-for="(p, i) in points" :key="p.id ?? i" :class="{ current: chosen === i }">
                <td><button type="button" class="btn ghost pick" :aria-pressed="chosen === i" data-v2-dispatch-pick @click="chosen = i">{{ i + 1 }} {{ chosen === i ? '●' : '○' }}</button></td>
                <td class="num">{{ fmt(p.steam, locale, 2) }}</td><td class="num">{{ fmt(p.fuel, locale, 1) }}</td><td class="num">{{ fmt(p.unmet, locale, 3) }}</td>
                <td class="num">{{ fmt(p.oversupply ?? null, locale, 3) }}</td><td><span class="state" :class="badge(p)">{{ t('control.allocation.status.' + status(p)) }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>

      <p v-if="reference" class="meta">
        <template v-if="saving !== null">{{ saving > 0 ? t('control.allocation.saving', { p: fmt(saving, locale, 1) }) : t('control.allocation.noSaving') }} · </template>{{ t('control.allocation.method') }} {{ t('control.allocation.lowNote') }} {{ t('control.allocation.limits') }}
      </p>

      <p v-if="triRaw && !tri" class="meta" data-v2-tri-unavailable>{{ triRaw.status === 'below_minimum' ? t('control.tri.belowMinimum', { m: fmt(triRaw.minimum_output ?? null, locale, 2) }) : t('control.tri.noSolution') }}</p>
      <section v-if="tri && triPoint" class="tri" data-v2-tri>
        <h3 class="tri-title">{{ t('control.tri.title') }}</h3>
        <p class="tri-summary" data-v2-tri-summary>{{ triSummary }}</p>
        <div class="split">
          <div class="curve">
            <h4>{{ t('control.tri.chart') }}</h4>
            <p class="meta">{{ t(triMeets ? 'control.tri.chartHint' : 'control.tri.chartHintShortfall') }}</p>
            <Pareto3D :points="tri3d" :selected="triChosen" :recommended="tri.full_demand.recommended_id" :description="t('control.tri.aria')"
              :labels="{ x: t('control.tri.x'), y: t('control.tri.y'), z: t('control.tri.z') }" :digits="{ x: 2, y: 0, z: 1 }" @select="triChosen = $event">
              <template #fallback>{{ t('control.tri.fallback') }}</template>
            </Pareto3D>
          </div>
          <div class="chosen" data-v2-tri-selected>
            <h4>{{ t('control.tri.selected', { n: triChosen + 1 }) }}<span v-for="tag in triTags(triPoint)" :key="tag" class="tag">{{ tag }}</span></h4>
            <dl class="summary">
              <div><dt>{{ t('control.tri.fuel') }}</dt><dd class="num">{{ fmt(triPoint.fuel, locale, 1) }} <small>kg/h</small></dd></div>
              <div><dt>{{ t('control.tri.steam') }}</dt><dd class="num">{{ fmt(triPoint.steam, locale, 1) }} / {{ fmt(reference!.demand, locale, 1) }} <small>t/h</small></dd></div>
              <div><dt>{{ t('control.tri.reserve', { w: triWindow }) }}</dt><dd class="num">{{ fmt(triPoint.fast_reserve, locale, 2) }} <small>t/h</small></dd></div>
            </dl>
            <p v-if="triCheapest && triPoint.unmet < 1e-4" class="meta" data-v2-tri-delta>{{ t('control.tri.vsCheapest', { df: signed(pct(triPoint.fuel, triCheapest.fuel)), dr: signed(pct(triPoint.fast_reserve, triCheapest.fast_reserve)) }) }}</p>
            <div class="table-wrap">
              <table>
                <thead><tr><th scope="col">{{ t('control.allocation.boiler') }}</th><th scope="col">{{ t('control.allocation.load') }}</th><th scope="col">{{ t('control.allocation.steam') }}</th><th scope="col">{{ t('control.allocation.fuel') }}</th><th scope="col">{{ t('control.tri.reserveCol') }}</th></tr></thead>
                <tbody>
                  <tr v-for="(a, i) in triPoint.allocations" :key="a.id">
                    <th scope="row">{{ a.name }}</th><td class="num">{{ fmt(a.load * 100, locale, 1) }}%</td><td class="num">{{ fmt(a.steam, locale, 2) }}</td>
                    <td class="num">{{ fmt(a.fuel, locale, 1) }}</td><td class="num">{{ fmt(triPoint.reserve_by_boiler[i], locale, 2) }}</td>
                  </tr>
                  <tr class="total"><th scope="row">{{ t('control.allocation.total') }}</th><td></td><td class="num">{{ fmt(triPoint.steam, locale, 2) }}</td><td class="num">{{ fmt(triPoint.fuel, locale, 1) }}</td><td class="num">{{ fmt(triPoint.fast_reserve, locale, 2) }}</td></tr>
                </tbody>
              </table>
            </div>
            <template v-if="canAsk">
              <button type="button" class="btn primary" :disabled="!triUsable || busy" data-v2-tri-validate @click="validateTri">{{ t('control.allocation.validate') }}</button>
              <p class="meta">{{ t(triMeets ? 'control.tri.validateNote' : 'control.tri.validateNoteShortfall') }}</p>
            </template>
          </div>
        </div>

        <div class="table-wrap" data-v2-tri-full>
          <p class="meta">{{ t(triMeets ? 'control.tri.list' : 'control.tri.listShortfall', { n: triFull.length }) }}</p>
          <table>
            <thead><tr><th scope="col">{{ t('control.tri.candidate') }}</th><th scope="col">{{ t('control.tri.reserveCol') }}</th><th scope="col">{{ t('control.allocation.fuel') }}</th><th scope="col">{{ t('control.allocation.load') }} B1 / B2 / B3</th><th scope="col"></th></tr></thead>
            <tbody>
              <tr v-for="p in triFull" :key="p.id" :class="{ current: triChosen === p.id }">
                <td><button type="button" class="btn ghost pick" :aria-pressed="triChosen === p.id" data-v2-tri-pick @click="triChosen = p.id">{{ p.id + 1 }} {{ triChosen === p.id ? '●' : '○' }}</button></td>
                <td class="num">{{ fmt(p.fast_reserve, locale, 2) }}</td><td class="num">{{ fmt(p.fuel, locale, 1) }}</td>
                <td class="num">{{ p.allocations.map(a => fmt(a.load * 100, locale, 0) + '%').join(' / ') }}</td>
                <td><span v-for="tag in triTags(p)" :key="tag" class="tag">{{ tag }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
        <Explain>
          <p>{{ t('control.tri.intro', { w: triWindow }) }}</p>
          <p>{{ t(triMeets ? 'control.tri.rule' : 'control.tri.ruleShortfall') }} {{ t('control.tri.method', { s: 7, k: 8 }) }} {{ t('control.tri.limits') }}</p>
        </Explain>
      </section>
      <Explain><p>{{ t('control.allocation.intro') }}</p></Explain>
    </div>
  </section>
</template>

<style scoped>
.grid-body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
.inline { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
.inline label { display: grid; gap: 4px; font-size: var(--fs-meta); color: var(--text-2); }
.inline input { width: 120px; }
.warn { color: var(--alarm-medium); }
.split { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); gap: 20px; align-items: start; }
.split h3 { font-size: var(--fs-body); margin-bottom: 4px; }
.curve :deep(.pareto-plot) { height: 320px; flex: none; }
.chosen { display: grid; gap: 10px; }
.summary { display: flex; flex-wrap: wrap; gap: 8px 32px; margin: 0; }
.summary dt { font-size: var(--fs-meta); color: var(--text-2); }
.summary dd { margin: 2px 0 0; font-size: var(--fs-lead); font-weight: 600; }
.summary small { font-size: var(--fs-meta); color: var(--text-2); font-weight: 400; }
.state { white-space: nowrap; font-weight: 600; }
.state.ok { color: var(--text); }
.state.warn { color: var(--alarm-medium); }
.state.bad { color: var(--alarm-high, var(--alarm-medium)); }
.chosen > .btn.primary { justify-self: start; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 460px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
.total th, .total td { font-weight: 600; }
tr.current td { background: var(--surface-2); }
.all summary { cursor: pointer; min-height: 44px; display: flex; align-items: center; color: var(--text-2); }
.pick { min-width: 56px; min-height: 44px; }
.tri { display: grid; gap: 10px; border-top: 1px solid var(--line); padding-top: 16px; margin-top: 4px; }
.tri-title { font-size: var(--fs-h3); }
.tri h4 { font-size: var(--fs-body); margin: 0 0 4px; }
.tri-summary { margin: 0; font-weight: 600; }
.tag { display: inline-block; margin-left: 8px; padding: 1px 8px; border-radius: var(--radius-lg); font-size: var(--fs-caption); font-weight: 500; background: var(--accent-soft); color: var(--accent); }
@media (max-width: 900px) { .split { grid-template-columns: minmax(0, 1fr); } .curve :deep(.pareto-plot) { height: 260px; } }
</style>
