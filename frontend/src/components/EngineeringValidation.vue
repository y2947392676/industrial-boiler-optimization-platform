<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { engineeringCopy, type EngineeringLocale, type EngineeringMetric, type EngineeringValidationReport } from './engineering-copy'

const props = defineProps<{ report?: EngineeringValidationReport | null; locale: string }>()
const language = computed<EngineeringLocale>(() => props.locale === 'zh' || props.locale === 'ru' ? props.locale : 'en')
const c = computed(() => engineeringCopy[language.value])
const status = computed(() => {
  if (!props.report || props.report.status === 'missing') return 'missing'
  if (props.report.schema_version !== 'engineering-validation-v1') return 'stale'
  if (props.report.status === 'failed') return 'failed'
  if (props.report.status === 'stale' || props.report.source_hashes_valid !== true) return 'stale'
  return ['ready', 'partial'].includes(props.report.status) ? props.report.status : 'stale'
})
const verified = computed(() => status.value === 'ready' || status.value === 'partial')
const checks = computed(() => verified.value && Array.isArray(props.report?.checks) ? props.report.checks : [])
const comparisons = computed(() => verified.value && Array.isArray(props.report?.comparisons) ? props.report.comparisons : [])
const scenario = ref('')
const stateMode = ref('')
const metricGroup = ref<'service' | 'inventory' | 'execution'>('service')
type Comparison = NonNullable<EngineeringValidationReport['comparisons']>[number]
const groupKey = (row: Comparison) => row.case_id || JSON.stringify([row.scenario, row.demand_scale, row.sensor_profile, row.seed, row.horizon])
const scenarios = computed(() => [...new Set(comparisons.value.map(groupKey))])
const stateModes = computed(() => [...new Set(comparisons.value.filter(row => groupKey(row) === scenario.value).map(row => row.state_mode))])
watch(scenarios, values => { if (!values.includes(scenario.value)) scenario.value = values[0] || '' }, { immediate: true })
watch(stateModes, values => { if (!values.includes(stateMode.value as 'truth' | 'estimated')) stateMode.value = values.includes('estimated') ? 'estimated' : values[0] || '' }, { immediate: true })
const selectedRows = computed(() => comparisons.value.filter(row => groupKey(row) === scenario.value && row.state_mode === stateMode.value))
const selectedCase = computed(() => selectedRows.value[0])
const metricGroups: Record<typeof metricGroup.value, EngineeringMetric[]> = {
  service: ['fuel_kg', 'delivered_t', 'unserved_t', 'pressure_min_bar', 'pressure_max_bar', 'pressure_violations'],
  inventory: ['final_header_mass_kg', 'final_stored_energy_mj', 'stored_energy_change_mj', 'pressure_estimate_mae_bar', 'boiler_1_energy_mae_mj', 'boiler_2_energy_mae_mj', 'boiler_3_energy_mae_mj'],
  execution: ['computation_ms', 'solve_p95_ms', 'fallback_steps', 'solver_failure_steps', 'sensor_stale_steps'],
}
const units: Record<EngineeringMetric, string> = {
  fuel_kg: 'kg', delivered_t: 't', unserved_t: 't', pressure_min_bar: 'bar(a)', pressure_max_bar: 'bar(a)', pressure_violations: '',
  final_header_mass_kg: 'kg', final_stored_energy_mj: 'MJ', stored_energy_change_mj: 'MJ', pressure_estimate_mae_bar: 'bar', boiler_1_energy_mae_mj: 'MJ', boiler_2_energy_mae_mj: 'MJ', boiler_3_energy_mae_mj: 'MJ',
  computation_ms: 'ms', solve_p95_ms: 'ms', fallback_steps: '', solver_failure_steps: '', sensor_stale_steps: '',
}
const format = (value: unknown, maxDigits = 3): string => {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return new Intl.NumberFormat(language.value === 'zh' ? 'zh-CN' : language.value, Math.abs(value) > 0 && Math.abs(value) < 0.001
    ? { notation: 'scientific', maximumFractionDigits: 3 }
    : { maximumFractionDigits: maxDigits }).format(value)
}
const checkValue = (check: EngineeringValidationReport['checks'] extends Array<infer C> | undefined ? C : never, kind: 'observed' | 'limit') => {
  if (check.status === 'not_run') return '—'
  const value = check[kind]
  return typeof value === 'string' ? value : format(value, 5)
}
const checkLabel = (id: string) => c.value.checks[id as keyof typeof c.value.checks] || id
const checkUnit = (unit: string) => unit === 'percent' ? '%' : unit === 'relative' ? c.value.relative : unit === 'count' ? c.value.count : unit
const checkOperator = (id: string) => id === 'invalid_states_rejected' ? '= ' : id in c.value.checks ? '≤ ' : ''
const scenarioLabel = (id: string) => c.value.scenarios[id as keyof typeof c.value.scenarios] || id
const caseLabel = (id: string) => {
  const row = comparisons.value.find(item => groupKey(item) === id)
  if (!row) return id
  return [scenarioLabel(row.scenario), typeof row.demand_scale === 'number' ? `${format(row.demand_scale, 2)}×` : '', row.sensor_profile === 'nominal' ? c.value.nominalSensor : row.sensor_profile === 'degraded' ? c.value.degradedSensor : ''].filter(Boolean).join(' · ')
}
const controllerLabel = (id: string) => id === 'pi' || id === 'mpc_single' || id === 'mpc_three' ? c.value[id] : id
const rowValue = (row: EngineeringValidationReport['comparisons'] extends Array<infer R> | undefined ? R : never, metric: EngineeringMetric) => row.status === 'completed' ? format(row.metrics?.[metric]) : '—'
const generated = computed(() => {
  if (!props.report?.generated_at) return '—'
  const date = new Date(props.report.generated_at)
  return Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat(language.value === 'zh' ? 'zh-CN' : language.value, { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Moscow' }).format(date) : '—'
})
</script>

<template>
  <div class="engineering-validation" :data-report-status="status">
    <header class="ev-intro">
      <div><h3>{{ c.heading }}</h3><p>{{ c.introduction }}</p></div>
      <span class="ev-source-tag">{{ c.synthetic }}</span>
    </header>
    <div class="ev-boundary">
      <p v-if="report?.default_unchanged === true"><b>{{ c.defaultUnchanged }}</b></p>
      <p>{{ c.advancedBoundary }}</p>
    </div>
    <div class="ev-report-state" :class="status" role="status">
      <span>{{ c.reportStatus }}</span><strong>{{ c[status] }}</strong>
      <p v-if="!verified">{{ status === 'stale' ? c.staleNote : c.unavailableNote }}</p>
      <p v-else-if="status === 'partial'">{{ c.partialNote }}</p>
    </div>

    <template v-if="verified">
      <section class="ev-section ev-model-scope" aria-labelledby="ev-model-scope">
        <h4 id="ev-model-scope">{{ c.modelScope }}</h4>
        <p>{{ c.boundaryNote }}</p>
        <dl>
          <div><dt>{{ c.currentModel }}</dt><dd>{{ report?.boundary?.current_model || '—' }}</dd></div>
          <div><dt>{{ c.experimentModel }}</dt><dd>{{ report?.boundary?.experimental_model || '—' }}</dd></div>
          <div v-if="report?.boundary?.thermal_model"><dt>{{ c.thermalModel }}</dt><dd>{{ report.boundary.thermal_model }}</dd></div>
        </dl>
      </section>
      <section class="ev-section" aria-labelledby="ev-thermal-heading">
        <h4 id="ev-thermal-heading">{{ c.thermalHeading }}</h4><p>{{ c.thermalHint }}</p>
        <div v-if="checks.length" class="ev-table-scroll" tabindex="0" :aria-label="c.thermalHeading">
          <table class="ev-check-table"><thead><tr><th scope="col">{{ c.check }}</th><th scope="col">{{ c.result }}</th><th scope="col">{{ c.observed }}</th><th scope="col">{{ c.acceptance }}</th></tr></thead>
            <tbody><tr v-for="check in checks" :key="check.id" :data-check="check.id">
              <th scope="row">{{ checkLabel(check.id) }}</th>
              <td><span class="ev-result" :class="check.status">{{ check.status === 'failed' ? c.checkFailed : c[check.status] }}</span></td>
              <td class="ev-numeric">{{ checkValue(check, 'observed') }}<small v-if="check.status !== 'not_run' && check.unit">{{ checkUnit(check.unit) }}</small></td>
              <td class="ev-numeric"><template v-if="check.status !== 'not_run' && typeof check.limit === 'number'">{{ checkOperator(check.id) }}</template>{{ checkValue(check, 'limit') }}<small v-if="check.status !== 'not_run' && check.unit">{{ checkUnit(check.unit) }}</small></td>
            </tr></tbody>
          </table>
        </div>
        <p v-else class="ev-empty">{{ c.noChecks }}</p>
        <details v-if="checks.some(check => check.note)" class="ev-details">
          <summary>{{ c.checkDetails }}</summary><dl><template v-for="check in checks.filter(check => check.note)" :key="check.id"><dt>{{ checkLabel(check.id) }}</dt><dd>{{ check.note }}</dd></template></dl>
        </details>
      </section>
      <section class="ev-section" aria-labelledby="ev-control-heading">
        <h4 id="ev-control-heading">{{ c.controlHeading }}</h4><p>{{ c.controlHint }}</p>
        <template v-if="comparisons.length">
          <div class="ev-filters">
            <label><span>{{ c.scenario }}</span><select v-model="scenario" data-engineering-scenario><option v-for="item in scenarios" :key="item" :value="item">{{ caseLabel(item) }}</option></select></label>
            <label><span>{{ c.stateMode }}</span><select v-model="stateMode" data-engineering-state><option v-for="item in stateModes" :key="item" :value="item">{{ item === 'truth' ? c.truth : item === 'estimated' ? c.estimated : item }}</option></select></label>
          </div>
          <p v-if="selectedCase" class="ev-case-conditions"><span v-if="typeof selectedCase.demand_scale === 'number'">{{ c.demandScale }} {{ format(selectedCase.demand_scale, 2) }}×</span><span v-if="typeof selectedCase.horizon === 'number'">{{ c.horizon }} {{ format(selectedCase.horizon, 0) }} {{ c.minute }}</span><span v-if="typeof selectedCase.seed === 'number'">{{ c.seed }} {{ selectedCase.seed }}</span><code v-if="selectedCase.case_id">{{ selectedCase.case_id }}</code></p>
          <p class="ev-state-hint">{{ stateMode === 'truth' ? c.truthHint : c.estimatedHint }}</p>
          <div class="ev-metric-groups" role="group" :aria-label="c.metric"><button v-for="group in (['service', 'inventory', 'execution'] as const)" :key="group" type="button" :aria-pressed="metricGroup === group" @click="metricGroup = group">{{ c[group] }}</button></div>
          <div class="ev-table-scroll" tabindex="0" :aria-label="c.controlHeading">
            <table class="ev-control-table"><thead><tr><th scope="col">{{ c.metric }}</th><th v-for="(row, index) in selectedRows" :key="row.controller + index" scope="col">{{ controllerLabel(row.controller) }}<small :class="{ 'ev-failed': row.status === 'failed' }">{{ row.status === 'completed' ? c.completed : c.failed }}</small></th></tr></thead>
              <tbody><tr v-for="metric in metricGroups[metricGroup]" :key="metric" :data-engineering-metric="metric"><th scope="row">{{ c.metrics[metric] }}<small v-if="units[metric]">{{ units[metric] }}</small></th><td v-for="(row, index) in selectedRows" :key="row.controller + index" class="ev-numeric" :title="row.status !== 'completed' || typeof row.metrics?.[metric] !== 'number' ? c.missingValue : undefined">{{ rowValue(row, metric) }}</td></tr></tbody>
            </table>
          </div>
          <p class="ev-footnote">{{ c.groupNote }}</p>
          <p v-if="metricGroup === 'inventory'" class="ev-footnote">{{ c.energyNote }} {{ c.estimatorNote }}</p>
        </template>
        <p v-else class="ev-empty">{{ c.noComparisons }}</p>
      </section>
      <details class="ev-details ev-provenance">
        <summary>{{ c.provenance }}</summary>
        <dl><dt>{{ c.generated }}</dt><dd>{{ generated }} · Europe/Moscow</dd><template v-if="report?.provenance?.model_version"><dt>{{ c.modelVersion }}</dt><dd>{{ report.provenance.model_version }}</dd></template><template v-if="report?.provenance?.report_sha256"><dt>{{ c.reportHash }}</dt><dd v-for="(hash, key) in report.provenance.report_sha256" :key="key" class="ev-mono">{{ key }} · {{ hash || '—' }}</dd></template></dl>
        <template v-if="report?.provenance?.source_files && Object.keys(report.provenance.source_files).length"><h5>{{ c.sourceFiles }}</h5><ul><li v-for="(hash, path) in report.provenance.source_files" :key="path"><code>{{ path }}</code><small class="ev-mono">{{ hash }}</small></li></ul></template>
        <template v-if="report?.limitations?.length"><h5>{{ c.notes }}</h5><ul><li v-for="(note, index) in report.limitations" :key="index">{{ note }}</li></ul></template>
        <ul v-if="selectedRows.some(row => row.note)"><li v-for="(row, index) in selectedRows.filter(row => row.note)" :key="index">{{ controllerLabel(row.controller) }}: {{ row.note }}</li></ul>
      </details>
    </template>
  </div>
</template>

<style scoped>
.engineering-validation{color:#d2d4d8;font-size:14px;line-height:1.75;min-width:0}
.engineering-validation *{box-sizing:border-box}.ev-intro{display:flex;align-items:flex-start;justify-content:space-between;gap:22px}
.engineering-validation h3{font-size:22px;font-weight:600;line-height:1.4;letter-spacing:-.02em;color:#e8e9ec;margin:0 0 10px}
.engineering-validation h4{font-size:17px;font-weight:600;color:#dee0e3;line-height:1.5;margin:0 0 9px}
.engineering-validation p{margin:0;color:#b1b3b7;line-height:1.8;font-size:14px}.ev-intro p{max-width:800px}
.ev-source-tag{border:1px solid #66543b;background:#63482226;color:#dfbe8d;font-size:var(--fs-meta);border-radius:6px;padding:5px 10px;flex:none;white-space:nowrap;line-height:1.5}
.ev-boundary{border-left:2px solid #6888b8;background:#27292c;padding:14px 17px;margin:20px 0;border-radius:0 8px 8px 0}.ev-boundary p+p{margin-top:4px}.ev-boundary b{color:#d5d7da;font-weight:500}
.ev-report-state{display:flex;align-items:center;gap:9px 16px;flex-wrap:wrap;border:1px solid #47494c;border-radius:8px;padding:13px 16px}.ev-report-state>span{color:#a9abaf;font-size:13px}.ev-report-state strong{font-weight:600;color:#dadcdf;font-size:14px}.ev-report-state p{width:100%}
.ev-report-state.partial,.ev-report-state.stale,.ev-report-state.failed{border-color:#725a40}.ev-report-state.partial strong,.ev-report-state.stale strong,.ev-report-state.failed strong{color:#e5bf8b}
.ev-section{margin:29px 0}.ev-section>p{margin-bottom:15px}.ev-model-scope{border-bottom:1px solid #3c3e41;padding-bottom:25px}
.ev-model-scope dl{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:13px;margin:16px 0 0}.ev-model-scope dl>div{background:#1a1c20;border:1px solid #3e4044;border-radius:8px;padding:13px 15px;min-width:0}.ev-model-scope dt{font-size:var(--fs-meta);color:#a6a8ab;margin-bottom:6px}.ev-model-scope dd{font-size:13px;line-height:1.6;color:#d3d5d9;overflow-wrap:anywhere;margin:0}
.ev-table-scroll{overflow:auto;border:1px solid #444649;border-radius:8px;max-width:100%;scrollbar-width:thin;scrollbar-color:#595b5f transparent}.ev-table-scroll:focus-visible{outline:2px solid #7397cd;outline-offset:3px}
.engineering-validation table{width:100%;border-collapse:collapse;table-layout:fixed;font-size:var(--fs-meta);min-width:620px}.engineering-validation th,.engineering-validation td{text-align:left;padding:12px 14px;border-bottom:1px solid #3b3d41;vertical-align:middle;font-weight:400;overflow-wrap:anywhere;line-height:1.7}
.engineering-validation thead th{background:#232528;color:#b2b4b8;font-size:var(--fs-meta);font-weight:600;line-height:1.6}.engineering-validation tbody th{color:#cfd1d4}.engineering-validation tbody tr:last-child>*{border-bottom:0}.engineering-validation tbody tr:hover{background:#2a2c3066}.engineering-validation small{display:block;color:#a0a2a6;font-size:var(--fs-meta);margin-top:4px;line-height:1.5;font-weight:400}
.ev-check-table th:first-child{width:39%}.ev-check-table th:nth-child(2){width:17%}.ev-control-table th:first-child{width:34%}.ev-numeric{font-variant-numeric:tabular-nums;color:#e2e4e8}.ev-result{font-size:var(--fs-meta);color:#afb1b5;white-space:normal}.ev-result.passed{color:#8fadd9}.ev-result.failed,.engineering-validation .ev-failed{color:#e5b786}
.ev-details{margin-top:16px;border:1px solid #414346;border-radius:8px;padding:13px 16px}.ev-details summary{font-size:14px;color:#c4c6c9;cursor:pointer;line-height:1.7}.ev-details summary:focus-visible{outline:2px solid #7397cd;outline-offset:3px}.ev-details dl{margin:16px 0 0}.ev-details dt{color:#cdcfd2;font-size:13px;margin-top:14px}.ev-details dd{margin:5px 0 0;font-size:13px;line-height:1.8;color:#aeb0b4;overflow-wrap:anywhere}
.ev-filters{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:15px;margin:19px 0 12px}.ev-filters label{display:flex;flex-direction:column;gap:7px;min-width:0;color:#bbbdc1;font-size:13px}.ev-filters select{width:100%;min-width:0;background:#1e2023;border:1px solid #3b4f6c;border-radius:7px;color:#e0e2e6;padding:11px 12px;font:inherit;font-size:14px;line-height:1.5;height:auto;min-height:44px}.ev-filters select:focus-visible{outline:2px solid #7397cd;outline-offset:2px}
.engineering-validation .ev-case-conditions{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:var(--fs-meta);color:#a7a9ad;margin:10px 0}.ev-case-conditions code{font-size:var(--fs-meta);overflow-wrap:anywhere}.engineering-validation .ev-state-hint{font-size:13px;line-height:1.8;margin:10px 0 17px}
.ev-metric-groups{display:flex;flex-wrap:wrap;gap:5px;background:#1a1c20;border:1px solid #434548;border-radius:8px;padding:5px;width:fit-content;max-width:100%;margin:0 0 15px}.ev-metric-groups button{font:inherit;font-size:13px;color:#b2b4b7;background:transparent;border:1px solid transparent;border-radius:5px;line-height:1.5;padding:8px 13px;text-align:center;cursor:pointer}.ev-metric-groups button[aria-pressed=true]{background:#293c59;border-color:#465a78;color:#eaecef}.ev-metric-groups button:hover{color:#e7e8eb;background:#2d2f32}.ev-metric-groups button:focus-visible{outline:2px solid #7397cd;outline-offset:1px}
.engineering-validation .ev-footnote{font-size:13px;line-height:1.8;margin:12px 0 0;color:#a8aaad}.ev-empty{padding:18px;border:1px dashed #4e5054;border-radius:7px}.ev-provenance{margin-bottom:4px}.ev-details h5{font-size:14px;font-weight:600;color:#d1d3d7;margin:21px 0 8px}.ev-details ul{margin:7px 0 0;padding-left:20px;color:#aeb0b3;font-size:13px;line-height:1.9}.ev-details li+li{margin-top:8px}.ev-details code{font-size:var(--fs-meta);overflow-wrap:anywhere;white-space:normal}.ev-mono{font-family:var(--font-mono);overflow-wrap:anywhere}
@media(max-width:800px){.ev-model-scope dl{grid-template-columns:1fr}.ev-filters{grid-template-columns:1fr}.ev-metric-groups button{flex:1}.ev-metric-groups{width:100%}}
@media(max-width:640px){.ev-intro{flex-direction:column;gap:12px}.engineering-validation h3{font-size:20px}.engineering-validation h4{font-size:16px}.engineering-validation p{font-size:13px}.ev-section{margin:25px 0}.engineering-validation th,.engineering-validation td{padding:11px 12px}.ev-metric-groups button{padding:8px 10px;font-size:var(--fs-meta)}.ev-boundary{padding:13px 15px}.ev-source-tag{font-size:var(--fs-meta)}.ev-details{padding:12px 14px}}
</style>
