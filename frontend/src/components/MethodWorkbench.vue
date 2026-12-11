<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import FormulaBlock from './FormulaBlock.vue'
import { methodCopy, methodFormulas, methodSources, methodTopics, type MethodLocale, type MethodTopic } from './method-copy'
import {economicControlContent,economicControlFormulas,economicControllerName} from './economic-control-copy'

const props = defineProps<{ locale: string; topic?: string; simulation?: any; publicReport?: any; frame?: number }>()
const emit = defineEmits<{ topic: [string]; evidence: []; engineering: [] }>()
const language = computed<MethodLocale>(() => props.locale === 'zh' || props.locale === 'ru' ? props.locale : 'en')
const c = computed(() => methodCopy[language.value])
const active = ref<MethodTopic>('plant')
const navigation = ref<HTMLElement | null>(null)
const uid = useId()
const panelId = `${uid}-method-panel`
const tabId = (topic: MethodTopic) => `${uid}-method-${topic}`
watch(() => props.topic, value => { if (methodTopics.includes(value as MethodTopic)) active.value = value as MethodTopic }, { immediate: true })
const economic = computed(()=>props.simulation?.metadata?.controller_version==='economic-blocked-mpc-1.0')
const content = computed(() => economic.value&&active.value==='control'?economicControlContent(language.value,c.value.topics.control):c.value.topics[active.value])
const formulas = computed(()=>economic.value&&active.value==='control'?economicControlFormulas:methodFormulas[active.value])
const hasRows = computed(() => Array.isArray(props.simulation?.timesteps) && props.simulation.timesteps.length > 0)
const frameIndex = computed(() => {
  if (!hasRows.value) return 0
  const last = props.simulation.timesteps.length - 1
  return typeof props.frame === 'number' && Number.isFinite(props.frame) ? Math.max(0, Math.min(last, Math.floor(props.frame))) : last
})
const row = computed(() => hasRows.value ? props.simulation.timesteps[frameIndex.value] : undefined)
const observed = computed(() => props.simulation?.metadata?.measurement_mode === 'estimated')
const selectedController = computed(() => {
  const mode = props.simulation?.metadata?.controller
  if(economic.value)return economicControllerName[language.value]
  return mode === 'three_block_observed_mpc' ? c.value.values.sequence : mode === 'receding_horizon_slsqp' ? c.value.values.single : undefined
})
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const numberFormat = computed(() => new Intl.NumberFormat(language.value === 'zh' ? 'zh-CN' : language.value, { maximumFractionDigits: 3 }))
const n = (value: unknown) => finite(value) ? (Math.abs(value) > 0 && Math.abs(value) < .001 ? value.toExponential(2) : numberFormat.value.format(value)) : '—'
const name = (value: unknown) => typeof value === 'string' ? c.value.values[value] || value : '—'
const units = computed(() => language.value === 'ru' ? { min: 'мин', s: 'с', kg: 'кг', t: 'т', tph: 'т/ч', mj: 'МДж' } : { min: 'min', s: 's', kg: 'kg', t: 't', tph: 't/h', mj: 'MJ' })
const loadText = (value: unknown) => Array.isArray(value) && value.length === 3 && value.every(finite) ? value.map(v => `${n(v * 100)}%`).join(' / ') : undefined
const sum = (value: unknown) => Array.isArray(value) && value.length > 0 && value.every(finite) ? value.reduce((total, v) => total + v, 0) : undefined
type Reading = { key: string; value: unknown; unit?: string; text?: string; highlight?: boolean }
const readings = computed<Reading[]>(() => {
  const r = row.value || {}, meta = props.simulation?.metadata || {}, config = props.simulation?.configuration || {}
  const kpi = props.simulation?.kpis || {}, baseline = props.simulation?.baseline?.kpis || {}, balance = r.balance || {}
  const unit = units.value
  if (active.value === 'plant') {
    const params = meta.parameters?.plant
    const inputs = [balance.header_mass_kg, params?.steam_gas_constant_j_kg_k, params?.steam_temperature_k, params?.header_effective_volume_m3]
    const calculated = inputs.every(finite) && inputs[3] > 0 ? inputs[0] * inputs[1] * inputs[2] / inputs[3] / 1e5 : undefined
    return [
      { key: 'pressure', value: r.pressure, unit: 'bar(a)', highlight: true }, { key: 'pressureCheck', value: calculated, unit: 'bar(a)' },
      { key: 'generated', value: balance.generated_kg, unit: unit.kg }, { key: 'delivered', value: r.delivered, unit: unit.tph },
      { key: 'energy', value: sum(balance.boiler_storage_mj), unit: unit.mj }, { key: 'unserved', value: r.unserved, unit: unit.tph },
      { key: 'massResidual', value: balance.mass_residual_kg, unit: unit.kg }, { key: 'energyResidual', value: balance.energy_residual_mj, unit: unit.mj },
    ]
  }
  if (active.value === 'prediction') return [
    { key: 'predictor', value: meta.predictor?.actual, text: name(meta.predictor?.actual), highlight: true },
    { key: 'steamgen', value: props.publicReport?.datasets?.steamgen?.selection?.selected_for_forecasting, text: name(props.publicReport?.datasets?.steamgen?.selection?.selected_for_forecasting) },
    { key: 'demandModel', value: props.publicReport?.datasets?.demand?.selection?.selected_for_forecasting, text: name(props.publicReport?.datasets?.demand?.selection?.selected_for_forecasting) },
    { key: 'controller', value: selectedController.value, text: selectedController.value },
  ]
  if (active.value === 'optimization') return [
    { key: 'initialLoads', value: loadText(config.selected_loads), text: loadText(config.selected_loads), highlight: true },
    { key: 'strategy', value: config.strategy, text: name(config.strategy) }, { key: 'demand', value: r.demand, unit: unit.tph },
    { key: 'delivered', value: r.delivered, unit: unit.tph },
  ]
  if (active.value === 'observer') {
    const ages = r.measurement?.source_age_seconds
    const flowAges = Array.isArray(ages) ? ages.slice(0, 3) : []
    return [
      { key: 'observedPressure', value: r.observer?.pressure_bar_abs, unit: 'bar(a)', highlight: true },
      { key: 'pressureAge', value: ages?.[3], unit: unit.s },
      { key: 'storageAge', value: flowAges.length === 3 && flowAges.every(finite) ? Math.max(...flowAges) : undefined, unit: unit.s },
      { key: 'quality', value: r.measurement?.quality, text: name(r.measurement?.quality) },
    ]
  }
  if (active.value === 'control') return [
    { key: 'controller', value: selectedController.value, text: selectedController.value, highlight: true },
    { key: 'forecast', value: meta.control_horizon_min, unit: unit.min },
    { key: 'planned', value: loadText(r.control_diagnostics?.planned_loads?.[0]), text: loadText(r.control_diagnostics?.planned_loads?.[0]) },
    { key: 'pressureSlack', value: r.control_diagnostics?.max_pressure_slack_bar, unit: 'bar' },
    { key: 'blocks', value: economic.value?'2 + 2 + 4':Array.isArray(meta.move_blocking)?meta.move_blocking.join(' + '):undefined, text: economic.value?'2 + 2 + 4':Array.isArray(meta.move_blocking)?meta.move_blocking.join(' + '):undefined },
    { key: 'information', value: r.measurement?.information_used || (selectedController.value ? 'true_state_ideal_comparator' : undefined), text: name(r.measurement?.information_used || (selectedController.value ? 'true_state_ideal_comparator' : undefined)) },
  ]
  if (active.value === 'data') return [
    { key: 'sourceSamples', value: meta.demand_boundary?.source_samples, highlight: true },
    { key: 'sampleInterval', value: meta.demand_boundary?.source_sampling_seconds, unit: unit.s },
    { key: 'scale', value: meta.demand_boundary?.station_capacity_scale },
    { key: 'totalScale', value: meta.demand_boundary?.total_scale_tph_per_klb_h },
    { key: 'demand', value: r.demand, unit: unit.tph },
  ]
  return [
    { key: 'measuredFuel', value: kpi.fuel_kg, unit: unit.kg }, { key: 'baselineFuel', value: baseline.fuel_kg, unit: unit.kg },
    { key: 'deliveredTotal', value: kpi.delivered_t, unit: unit.t }, { key: 'baselineDelivered', value: baseline.delivered_t, unit: unit.t },
    { key: 'shortageTotal', value: kpi.unserved_t, unit: unit.t }, { key: 'baselineShortage', value: baseline.unserved_t, unit: unit.t },
    { key: 'stockChange', value: kpi.stored_energy_change_mj, unit: unit.mj }, { key: 'baselineStock', value: baseline.stored_energy_change_mj, unit: unit.mj },
    { key: 'relativeFuel', value: props.simulation?.comparison?.fuel_saving_pct, unit: '%' },
  ]
})
const known = (reading: Reading) => finite(reading.value) || (typeof reading.value === 'string' && reading.value.length > 0)
const context = computed(() => active.value === 'comparison' ? c.value.fullRun : `${c.value.frame} · ${n(row.value?.minute)} ${units.value.min}`)
function selectTopic(topic: MethodTopic) { active.value = topic; emit('topic', topic) }
async function onTabKey(event: KeyboardEvent, index: number) {
  let target: number | undefined
  if (event.key === 'ArrowRight' || event.key === 'ArrowDown') target = (index + 1) % methodTopics.length
  if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') target = (index + methodTopics.length - 1) % methodTopics.length
  if (event.key === 'Home') target = 0
  if (event.key === 'End') target = methodTopics.length - 1
  if (target === undefined) return
  event.preventDefault()
  selectTopic(methodTopics[target]!)
  await nextTick()
  navigation.value?.querySelector<HTMLButtonElement>(`[data-method-topic="${methodTopics[target]}"]`)?.focus()
}
</script>

<template>
  <div class="method-workbench" data-testid="method-workbench">
    <header class="method-intro">
      <div><span class="method-eyebrow">{{ c.eyebrow }}</span><h2>{{ c.title }}</h2><p>{{ c.intro }}</p></div>
      <span class="method-scope"><i />{{ c.scope }}</span>
    </header>

    <nav ref="navigation" class="method-flow" role="tablist" :aria-label="c.modules">
      <button v-for="(topic, index) in methodTopics" :id="tabId(topic)" :key="topic" type="button" role="tab" :data-method-topic="topic" :aria-selected="active === topic" :aria-controls="panelId" :tabindex="active === topic ? 0 : -1" @click="selectTopic(topic)" @keydown="onTabKey($event, index)">
        <span class="method-node-number">{{ String(index + 1).padStart(2, '0') }}</span><span>{{ c.topics[topic].short }}</span>
      </button>
    </nav>

    <section :id="panelId" class="method-panel" role="tabpanel" :aria-labelledby="tabId(active)" tabindex="0">
      <div class="method-topic-head"><h3>{{ content.title }}</h3><p>{{ content.summary }}</p></div>
      <div class="method-body">
        <div class="method-main-column">
          <section class="method-section">
            <h4>{{ c.equations }}</h4>
            <figure v-for="(formula, index) in formulas" :key="active + index" class="method-equation">
              <figcaption><span>{{ String(index + 1).padStart(2, '0') }}</span>{{ content.captions[index] }}</figcaption>
              <FormulaBlock :formula="formula" :label="content.captions[index]" />
            </figure>
          </section>

          <section v-if="content.algorithms?.length" class="method-section" data-method-algorithms>
            <h4>{{ c.algorithmTitle }}</h4>
            <div class="method-table-scroll"><table class="method-variable-table method-algorithm-table"><thead><tr><th v-for="head in c.algorithmHeads ?? []" :key="head">{{ head }}</th></tr></thead><tbody><tr v-for="algorithm in content.algorithms" :key="algorithm.name"><td><b>{{ algorithm.name }}</b></td><td>{{ algorithm.kind }}</td><td>{{ algorithm.idea }}</td><td>{{ algorithm.guarantee }}</td></tr></tbody></table></div>
          </section>
          <section class="method-section method-reading"><h4>{{ c.interpretation }}</h4><p>{{ content.reading }}</p></section>
          <section class="method-section">
            <h4>{{ c.variables }}</h4>
            <div class="method-table-scroll"><table class="method-variable-table"><thead><tr><th>{{ c.variable }}</th><th>{{ c.meaning }}</th><th>{{ c.unit }}</th></tr></thead><tbody><tr v-for="variable in content.variables" :key="variable.symbol"><td>{{ variable.symbol }}</td><td>{{ variable.name }}</td><td>{{ variable.unit }}</td></tr></tbody></table></div>
          </section>
        </div>

        <aside class="method-side-column">
          <section class="method-live-panel" :data-reading-topic="active">
            <div class="method-live-heading"><h4>{{ c.current }}</h4><span>{{ context }}</span></div>
            <p v-if="active === 'observer'" class="method-context-note">{{ observed ? c.activeObserver : c.noObserver }}</p>
            <dl class="method-readings"><div v-for="reading in readings" :key="reading.key" :class="{ 'method-reading-featured': reading.highlight, 'method-reading-missing': !known(reading) }"><dt>{{ c.labels[reading.key] }}</dt><dd :title="known(reading) ? undefined : c.missing"><strong>{{ reading.text || n(reading.value) }}</strong><span v-if="known(reading) && reading.unit">{{ reading.unit }}</span></dd></div></dl>
            <p class="method-data-note">{{ c.liveNote }}</p>
          </section>
          <section class="method-boundary"><h4>{{ c.assumptions }}</h4><ol><li v-for="note in content.assumptions" :key="note">{{ note }}</li></ol><p v-if="active === 'prediction'">{{ c.publicScope }}</p></section>
        </aside>
      </div>

      <footer class="method-footer">
        <details><summary>{{ c.source }}<span>{{ c.rawCode }}</span></summary><p>{{ c.sourceNote }}</p><ul><li v-for="source in methodSources[active]" :key="source"><code>{{ source }}</code></li></ul></details>
        <div class="method-evidence-actions"><button type="button" @click="emit('evidence')">{{ c.evidence }}<span aria-hidden="true">↗</span></button><button type="button" @click="emit('engineering')">{{ c.engineering }}<span aria-hidden="true">↗</span></button></div>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.method-workbench{--method-bg:#1b1d20;--method-line:#393b3e;--method-text:#e2e3e6;--method-muted:#aeb0b4;--method-teal:#6593d8;color:var(--method-text);min-width:0;font-size:14px;line-height:1.65}
.method-workbench *{box-sizing:border-box}.method-workbench button{font:inherit}.method-workbench button:focus-visible,.method-workbench summary:focus-visible,.method-panel:focus-visible{outline:2px solid var(--method-teal);outline-offset:3px}
.method-intro{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;padding-bottom:24px}.method-intro>div{max-width:780px;min-width:0}.method-eyebrow{color:var(--method-teal);font-size:var(--fs-meta);font-weight:700;letter-spacing:.14em}.method-intro h2{font-size:clamp(21px,2.2vw,29px);line-height:1.35;letter-spacing:-.025em;font-weight:600;margin:7px 0 10px}.method-intro p{margin:0;color:var(--method-muted);line-height:1.75;font-size:14px}.method-scope{display:inline-flex;align-items:center;gap:7px;flex:0 1 240px;padding:6px 10px;border:1px solid #3c493f;border-radius:6px;color:#d4c597;background:#252922;font-size:var(--fs-meta);line-height:1.5}.method-scope i{height:5px;width:5px;flex:none;border-radius:50%;background:#d4b578}
.method-flow{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:8px;position:relative;padding:0 0 25px}.method-flow:before{content:'';position:absolute;left:25px;right:25px;top:28px;height:1px;background:#45474a}.method-flow button{position:relative;display:flex;align-items:center;justify-content:flex-start;gap:8px;min-height:58px;min-width:0;padding:10px;border:1px solid var(--method-line);border-radius:8px;background:#1f2124;color:var(--method-muted);font-size:var(--fs-meta);line-height:1.3;cursor:pointer;text-align:left;transition:background .16s,border-color .16s}.method-flow button:hover{background:#2a2c2f;border-color:#475a76}.method-flow button[aria-selected=true]{background:#292b2f;border-color:#486186;color:#e1ebfb;box-shadow:inset 0 -2px #6a93d1}.method-node-number{font-size:var(--fs-meta);font-weight:700;font-variant-numeric:tabular-nums;color:#87898d}.method-flow button[aria-selected=true] .method-node-number{color:var(--method-teal)}
.method-topic-head{border-top:1px solid var(--method-line);padding:22px 0 20px}.method-topic-head h3{font-size:21px;line-height:1.4;margin:0 0 7px;letter-spacing:-.02em}.method-topic-head p{margin:0;max-width:960px;color:var(--method-muted);font-size:14px}.method-body{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(280px,.85fr);gap:26px}.method-main-column,.method-side-column{min-width:0}.method-section{margin-bottom:23px}.method-workbench h4{margin:0 0 12px;font-size:14px;font-weight:600;color:#d3d5d9}.method-equation{margin:0 0 17px;max-width:100%}.method-equation figcaption{display:flex;gap:9px;align-items:baseline;color:var(--method-muted);font-size:var(--fs-meta);margin-bottom:7px;line-height:1.5}.method-equation figcaption>span{color:#647793;font-size:var(--fs-meta);font-weight:700;font-variant-numeric:tabular-nums}.method-reading{padding:15px 17px;background:#222427;border-left:2px solid #486289;border-radius:0 8px 8px 0}.method-reading h4{margin-bottom:7px}.method-reading p{margin:0;color:#c7c9cc;font-size:14px;line-height:1.8}
.method-table-scroll{max-width:100%;overflow:auto;border:1px solid var(--method-line);border-radius:8px}.method-variable-table{width:100%;border-collapse:collapse;font-size:var(--fs-meta);text-align:left}.method-variable-table th{color:#a3a5a8;background:#212326;font-size:var(--fs-meta);font-weight:600}.method-variable-table td,.method-variable-table th{padding:10px 12px;border-bottom:1px solid #303236;vertical-align:top}.method-variable-table tr:last-child td{border-bottom:0}.method-variable-table td:first-child{white-space:nowrap;font-family:Georgia,'Times New Roman',serif;color:#ccd9ed;font-size:14px}.method-variable-table td:nth-child(2){color:#c1c3c7}.method-variable-table td:last-child{color:#a5a7aa;min-width:90px}
.method-live-panel{border:1px solid #484a4d;border-radius:10px;background:#282a2d;padding:18px;margin-bottom:21px}.method-live-heading{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:4px 12px;margin-bottom:13px}.method-live-heading h4{margin:0;color:#e0e2e5}.method-live-heading>span{font-size:var(--fs-meta);color:#a3a5a8;font-variant-numeric:tabular-nums}.method-readings{margin:0;display:grid;gap:0}.method-readings>div{padding:9px 0;display:flex;align-items:baseline;justify-content:space-between;gap:14px;border-bottom:1px solid #393b3f}.method-readings>div:last-child{border-bottom:0}.method-readings dt{font-size:var(--fs-meta);color:#b9bbbe;max-width:60%;overflow-wrap:anywhere;line-height:1.55}.method-readings dd{display:flex;align-items:baseline;justify-content:flex-end;flex-wrap:wrap;gap:4px;min-width:0;margin:0;text-align:right;line-height:1.45}.method-readings strong{font-size:14px;font-weight:500;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.method-readings dd>span{font-size:var(--fs-meta);color:#a0a2a5}.method-reading-featured dd strong{color:#7ca4e0;font-size:17px}.method-reading-missing dd{color:#85878b}.method-data-note{margin:14px 0 0;font-size:var(--fs-meta);color:#8093af;line-height:1.6}.method-context-note{padding:10px;border:1px solid #535558;border-radius:6px;color:#c4c6c9;font-size:var(--fs-meta);margin:0 0 12px;line-height:1.75}
.method-boundary{padding:0 2px}.method-boundary h4{color:#ddcfb1}.method-boundary ol{margin:0;padding:0;list-style:none;counter-reset:boundary}.method-boundary li{counter-increment:boundary;position:relative;padding:0 0 12px 23px;font-size:var(--fs-meta);color:#b4b6b9;line-height:1.8}.method-boundary li:before{content:counter(boundary,decimal-leading-zero);position:absolute;left:0;top:2px;color:#ae9a73;font-size:var(--fs-meta);font-weight:700}.method-boundary>p{font-size:var(--fs-meta);color:#c5b898;padding-top:12px;margin:0;border-top:1px solid #3d3e3f;line-height:1.75}
.method-footer{display:flex;align-items:flex-start;justify-content:space-between;gap:18px;border-top:1px solid var(--method-line);padding-top:17px;margin-top:8px}.method-footer details{flex:1;min-width:0}.method-footer summary{cursor:pointer;font-size:var(--fs-meta);color:#b9bbbf;padding:4px 0}.method-footer summary>span{font-size:var(--fs-meta);color:#70829e;margin-left:10px}.method-footer details p{font-size:var(--fs-meta);color:#8193af;line-height:1.65;max-width:620px}.method-footer ul{padding:0;list-style:none;margin:0}.method-footer li{line-height:1.8;margin-bottom:4px}.method-footer code{font-size:var(--fs-meta);color:#a2a4a8;overflow-wrap:anywhere}.method-evidence-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end}.method-evidence-actions button{display:flex;align-items:center;gap:16px;justify-content:space-between;border:1px solid #494b4f;color:#c7c9cd;background:#232528;font-size:var(--fs-meta);border-radius:6px;padding:8px 12px;cursor:pointer}.method-evidence-actions button:hover{background:#323437;border-color:#526786}.method-evidence-actions button>span{color:#7894bf}
@media(min-width:1400px){.method-main-column{padding-right:4px}.method-body{gap:32px}}
@media(max-width:900px){.method-intro{gap:15px}.method-scope{flex-basis:185px}.method-flow{gap:5px}.method-flow button{flex-direction:column;align-items:flex-start;gap:4px;font-size:var(--fs-meta);padding:8px;min-height:66px}.method-flow:before{top:33px}.method-body{grid-template-columns:minmax(0,1fr);gap:4px}.method-side-column{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px}.method-live-panel{margin-bottom:16px}.method-boundary{padding-top:8px}}
@media(max-width:600px){.method-intro{display:block;padding-bottom:17px}.method-intro h2{font-size:22px}.method-scope{margin-top:13px;font-size:var(--fs-meta)}.method-flow{grid-template-columns:repeat(4,minmax(0,1fr));padding-bottom:15px;gap:6px}.method-flow:before{display:none}.method-flow button{min-height:58px;font-size:var(--fs-meta)}.method-topic-head{padding:16px 0}.method-topic-head h3{font-size:19px}.method-side-column{display:block}.method-live-panel{padding:15px}.method-main-column .method-section{margin-bottom:18px}.method-footer{display:block}.method-evidence-actions{justify-content:flex-start;margin-top:14px}.method-variable-table th,.method-variable-table td{padding:9px;font-size:var(--fs-meta)}.method-table-scroll{max-width:100%}.method-boundary{padding:0 0 12px}.method-variable-table td:last-child{min-width:60px}.method-variable-table td:first-child{font-size:var(--fs-meta);white-space:normal}}
@media(prefers-reduced-motion:reduce){.method-flow button{transition:none}}
.method-algorithm-table td{vertical-align:top;line-height:1.6}.method-algorithm-table td:first-child{white-space:nowrap}.method-algorithm-table td:nth-child(3),.method-algorithm-table td:nth-child(4){min-width:220px}
</style>
