<script setup lang="ts">
// Boiler efficiency by the indirect (heat-loss) method (2026-11-21): from flue-gas temperature and O2, which a DCS
// usually has, instead of fuel and steam flow meters. Single points for anyone; per-boiler curves from many
// measured points for operators. Nothing is saved; a fitted curve is shown in the plant-configuration format.
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { canAsk } from '../state'
import { value as fmt } from '../format'
import { errorText } from '../errors'
import Explain from './Explain.vue'

type Point = { efficiency_lhv_pct: number; efficiency_hhv_pct: number; excess_air_ratio: number; flue_dew_point_c: number; condensing: boolean
  lhv_kj_per_kg: number; losses_pct: Record<string, number>; siegert_q2_check_pct?: number }
type Fit = { coefficients: number[]; valid_load: [number, number]; sigma: number | null }
type BoilerResult = { points: number; condensing_points: number; efficiency_lhv_pct_median: number; load_p05_p95: number[]
  fit?: Fit; config_curve?: Record<string, unknown>; fit_error?: string }

const { t, locale } = useI18n()
const form = ref({ fuel: 'natural_gas', flue: 150, o2: 3.5, air: 20, co: 0, q5: 1.0, load: 1.0, q4: 0, q6: 0,
  coal: { C: 58.6, H: 3.8, O: 7.4, N: 1.0, S: 0.9, W: 8.0, A: 20.3 } })
const point = ref<Point | null>(null), loading = ref(false), failure = ref(''), detail = ref('')
const csv = ref(''), batchResult = ref<{ boilers: Record<string, BoilerResult>; rejected_count: number; rejected: { row: number; reason: string }[] } | null>(null)
const batchBusy = ref(false), batchFailure = ref('')
const solid = computed(() => form.value.fuel === 'custom')
// The opening values are a worked example (2026-11-25: they were read as a measured result). The note stays until the
// inputs differ from the example.
const EXAMPLE = { fuel: 'natural_gas', flue: 150, o2: 3.5, air: 20, co: 0, q5: 1.0, load: 1.0 }
const isExample = computed(() => (Object.keys(EXAMPLE) as (keyof typeof EXAMPLE)[]).every(k => form.value[k] === EXAMPLE[k]))

function fuelArgs(): Record<string, string> {
  return solid.value ? { fuel_json: JSON.stringify({ mass_pct: form.value.coal }) } : { fuel: form.value.fuel }
}
async function calculate() {
  loading.value = true; failure.value = ''; detail.value = ''
  const f = form.value
  const query = new URLSearchParams({ ...fuelArgs(), flue_temp_c: String(f.flue), o2_dry_pct: String(f.o2), air_temp_c: String(f.air),
    co_ppm: String(f.co), q5_rated_pct: String(f.q5), load_ratio: String(f.load), q4_pct: String(solid.value ? f.q4 : 0), q6_pct: String(solid.value ? f.q6 : 0) })
  try {
    point.value = (await request<{ result: Point }>('optimization/heatloss/?' + query)).result
  } catch (error) {
    point.value = null
    const e = error as { code?: string; message?: string }
    failure.value = e.code ?? 'calculation_failed'
  } finally { loading.value = false }
}
const lossRows = computed(() => point.value ? Object.entries(point.value.losses_pct).map(([k, v]) => ({ k, v }))
  .filter(r => solid.value || !(['q4_unburned_carbon', 'q6_ash_heat'].includes(r.k) && r.v === 0)) : [])

/** boiler, load ratio, flue-gas temperature, O2 (dry), [air temperature], [CO ppm] per line; header optional. */
const parsed = computed(() => {
  const rows: Record<string, unknown>[] = [], bad: number[] = []
  csv.value.split(/\r?\n/).forEach((line, i) => {
    const c = line.trim().split(/[,;\t]/).map(x => x.trim())
    if (!c[0] || /^boiler$/i.test(c[0])) return
    const n = c.slice(1).map(x => x === '' ? NaN : Number(x))
    if (n.length < 3 || [n[0], n[1], n[2]].some(x => !Number.isFinite(x))) { bad.push(i + 1); return }
    rows.push({ boiler: c[0], load_ratio: n[0], flue_temp_c: n[1], o2_dry_pct: n[2], ...(Number.isFinite(n[3]) ? { air_temp_c: n[3] } : {}),
      ...(Number.isFinite(n[4]) ? { co_ppm: n[4] } : {}) })
  })
  return { rows, bad }
})
async function runBatch() {
  if (!parsed.value.rows.length || parsed.value.bad.length) { batchFailure.value = 'rows'; return }
  batchBusy.value = true; batchFailure.value = ''
  const f = form.value
  try {
    batchResult.value = await request('optimization/heatloss/batch/', {
      fuel: solid.value ? { mass_pct: f.coal } : f.fuel, q5_rated_pct: f.q5, q4_pct: solid.value ? f.q4 : 0, q6_pct: solid.value ? f.q6 : 0,
      rows: parsed.value.rows }, { timeoutMs: 60000 })
  } catch (error) {
    batchResult.value = null
    batchFailure.value = (error as { code?: string }).code ?? 'calculation_failed'
  } finally { batchBusy.value = false }
}
// A stale "empty or malformed" message disappears as soon as the pasted data changes.
watch(csv, () => { if (batchFailure.value === 'rows') batchFailure.value = '' })
const curveAt = (fit: Fit, u: number) => (fit.coefficients[0] + fit.coefficients[1] * u + fit.coefficients[2] * u * u) * 100

onMounted(calculate)
</script>

<template>
  <section class="panel" aria-labelledby="heatloss-title" data-v2-heatloss>
    <div class="panel-head"><h2 id="heatloss-title">{{ t('heatloss.title') }}</h2></div>
    <div class="panel-body grid-body">
      <form class="inline" @submit.prevent="calculate">
        <label>{{ t('heatloss.fuel') }}
          <select v-model="form.fuel" class="field">
            <option v-for="x in ['natural_gas', 'light_oil', 'heavy_oil', 'custom']" :key="x" :value="x">{{ t('heatloss.fuels.' + x) }}</option>
          </select></label>
        <label>{{ t('heatloss.flue') }}<input v-model.number="form.flue" class="field num" type="number" min="30" max="600" step="1" /></label>
        <label>{{ t('heatloss.o2') }}<input v-model.number="form.o2" class="field num" type="number" min="0" max="18" step="0.1" /></label>
        <label>{{ t('heatloss.air') }}<input v-model.number="form.air" class="field num" type="number" min="-40" max="80" step="1" /></label>
        <label>{{ t('heatloss.co') }}<input v-model.number="form.co" class="field num" type="number" min="0" max="20000" step="10" /></label>
        <label>{{ t('heatloss.q5') }}<input v-model.number="form.q5" class="field num" type="number" min="0" max="10" step="0.1" /></label>
        <label>{{ t('heatloss.load') }}<input v-model.number="form.load" class="field num" type="number" min="0.1" max="1.2" step="0.05" /></label>
        <template v-if="solid">
          <label>{{ t('heatloss.q4') }}<input v-model.number="form.q4" class="field num" type="number" min="0" max="30" step="0.1" /></label>
          <label>{{ t('heatloss.q6') }}<input v-model.number="form.q6" class="field num" type="number" min="0" max="10" step="0.1" /></label>
        </template>
        <button type="submit" class="btn primary" :disabled="loading">{{ t('heatloss.calculate') }}</button>
      </form>
      <fieldset v-if="solid">
        <legend>{{ t('heatloss.ultimate') }}</legend>
        <div class="inline">
          <label v-for="k in (['C', 'H', 'O', 'N', 'S', 'W', 'A'] as const)" :key="k">{{ t('heatloss.elements.' + k) }}<input v-model.number="form.coal[k]" class="field num" type="number" min="0" max="100" step="0.1" /></label>
        </div>
        <p class="meta">{{ t('heatloss.ultimateNote') }}</p>
      </fieldset>
      <p v-if="failure" class="meta warn" role="alert">{{ failure === 'invalid_request' ? t('heatloss.invalid') : errorText(failure, locale) }}</p>

      <template v-if="point && !loading">
        <p class="verdict" role="status" data-v2-heatloss-result>
          <strong>{{ t('heatloss.result', { lhv: fmt(point.efficiency_lhv_pct, locale, 2), hhv: fmt(point.efficiency_hhv_pct, locale, 2) }) }}</strong>
          {{ t('heatloss.detail', { a: fmt(point.excess_air_ratio, locale, 2), dew: fmt(point.flue_dew_point_c, locale, 0), lhv: fmt(point.lhv_kj_per_kg / 1000, locale, 2) }) }}</p>
        <p v-if="isExample" class="meta example" data-v2-heatloss-example>{{ t('heatloss.exampleNote') }}</p>
        <p class="meta" data-v2-heatloss-basis>{{ t('heatloss.basisNote', { gap: fmt(point.efficiency_lhv_pct - point.efficiency_hhv_pct, locale, 1) }) }}</p>
        <p v-if="point.condensing" class="check short">{{ t('heatloss.condensing') }}</p>
        <div class="table-wrap">
          <table>
            <caption class="sr">{{ t('heatloss.losses') }}</caption>
            <thead><tr><th scope="col">{{ t('heatloss.loss') }}</th><th scope="col">{{ t('heatloss.share') }}</th><th scope="col">{{ t('heatloss.source') }}</th></tr></thead>
            <tbody>
              <tr v-for="r in lossRows" :key="r.k"><th scope="row">{{ t('heatloss.lossNames.' + r.k) }}</th><td class="num">{{ fmt(r.v, locale, 2) }}%</td>
                <td>{{ t('heatloss.lossSources.' + r.k) }}</td></tr>
            </tbody>
          </table>
        </div>
      </template>

      <details class="batch" data-v2-heatloss-batch-section>
      <summary>{{ t('heatloss.batchTitle') }}</summary>
      <p class="meta note">{{ t('heatloss.batchNote') }}</p>
      <template v-if="canAsk">
        <label class="block">{{ t('heatloss.rows') }}<textarea v-model="csv" class="field mono" rows="6" spellcheck="false" placeholder="boiler,load_ratio,flue_temp_c,o2_dry_pct,air_temp_c,co_ppm" /></label>
        <p class="meta">{{ t('heatloss.rowsNote', { n: parsed.rows.length }) }}<template v-if="parsed.bad.length"> {{ t('heatloss.badLines', { lines: parsed.bad.slice(0, 5).join(', ') }) }}</template></p>
        <div><button type="button" class="btn" :disabled="batchBusy || !parsed.rows.length" data-v2-heatloss-batch @click="runBatch">{{ t('heatloss.batchRun') }}</button></div>
        <p v-if="batchFailure" class="meta warn" role="alert">{{ batchFailure === 'rows' ? t('heatloss.rowsInvalid') : batchFailure === 'invalid_request' ? t('heatloss.invalid') : errorText(batchFailure, locale) }}</p>
        <template v-if="batchResult">
          <p v-if="batchResult.rejected_count" class="meta warn">{{ t('heatloss.rejected', { n: batchResult.rejected_count, first: batchResult.rejected.slice(0, 3).map(r => r.row + ': ' + r.reason).join('; ') }) }}</p>
          <div class="table-wrap">
            <table>
              <thead><tr><th scope="col">{{ t('heatloss.boiler') }}</th><th scope="col">{{ t('heatloss.points') }}</th><th scope="col">{{ t('heatloss.median') }}</th>
                <th scope="col">{{ t('heatloss.curve') }}</th></tr></thead>
              <tbody>
                <tr v-for="(b, key) in batchResult.boilers" :key="key">
                  <th scope="row">{{ key }}</th><td class="num">{{ b.points }}<template v-if="b.condensing_points"> · {{ t('heatloss.condensingPoints', { n: b.condensing_points }) }}</template></td>
                  <td class="num">{{ fmt(b.efficiency_lhv_pct_median, locale, 2) }}%</td>
                  <td>
                    <template v-if="b.fit">{{ t('heatloss.curveText', { lo: fmt(b.fit.valid_load[0] * 100, locale, 0), hi: fmt(b.fit.valid_load[1] * 100, locale, 0),
                      a: fmt(curveAt(b.fit, b.fit.valid_load[0]), locale, 2), b: fmt(curveAt(b.fit, b.fit.valid_load[1]), locale, 2) }) }}
                      <details><summary>{{ t('heatloss.configCurve') }}</summary><pre class="mono">{{ JSON.stringify(b.config_curve, null, 1) }}</pre></details></template>
                    <template v-else>{{ t('heatloss.noCurve') }}</template>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </template>
      <p v-else class="meta">{{ t('heatloss.signIn') }}</p>
      </details>
      <Explain>
        <p>{{ t('heatloss.note') }}</p>
        <p>{{ t('heatloss.q5Note') }}</p>
        <p v-if="point && point.siegert_q2_check_pct !== undefined">{{ t('heatloss.siegert', { s: fmt(point.siegert_q2_check_pct, locale, 2) }) }}</p>
        <p>{{ t('heatloss.limits') }}</p>
      </Explain>
    </div>
  </section>
</template>

<style scoped>
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.warn { color: var(--alarm-medium); }
.grid-body { display: grid; gap: 12px; }
.inline { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
.inline label, .block { display: grid; gap: 4px; font-size: var(--fs-meta); color: var(--text-2); }
.inline input.num { width: 96px; }
fieldset { border: 1px solid var(--line); border-radius: var(--radius); padding: 8px 12px; margin: 0; display: grid; gap: 8px; }
legend { font-size: var(--fs-meta); color: var(--text-2); padding: 0 4px; }
textarea.field { width: 100%; resize: vertical; font: inherit; }
.mono { font-family: var(--font-mono, monospace); font-size: var(--fs-meta); }
pre { white-space: pre-wrap; word-break: break-all; margin: 4px 0 0; max-height: 200px; overflow: auto; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 480px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); vertical-align: top; }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
h3 { font-size: var(--fs-body); margin: 8px 0 0; }
.example { border-left: 3px solid var(--alarm-medium); padding-left: 8px; }
.batch { border: 1px solid var(--line); border-radius: var(--radius); padding: 8px 12px; display: grid; gap: 10px; }
.batch > summary { cursor: pointer; font-weight: 600; min-height: 32px; display: flex; align-items: center; }
.batch:not([open]) { gap: 0; }
.verdict { margin: 0; padding: 10px 12px; border-left: 4px solid var(--accent); background: var(--surface-2); border-radius: var(--radius); }
.check { margin: 0; padding: 6px 10px; border-left: 3px solid var(--alarm-medium); background: var(--surface-2); border-radius: var(--radius); }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
