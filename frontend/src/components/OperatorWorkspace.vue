<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, ref, useId, watch } from 'vue'
import Icon from './AppIcon.vue'
import TrendChart from './TrendChart.vue'
import FactoryOverview from './FactoryOverview.vue'
import InfoHint from './InfoHint.vue'
import PlantSceneLoader from './PlantSceneLoader.vue'
import { phrase } from '../workbench'
import { collectFleetInventory } from '../factory-fleet'
import { buildOperations, type OperationBoiler } from '../operations'
import { operatorCopy, type OperatorLocale } from './operator-copy'

const props = defineProps<{
  simulation: any, frame: number, playing: boolean, speed: number,
  selectedBoiler: number, scenario: string, busy: boolean, pending: boolean,
  activePredictor: string, locale: OperatorLocale,
  sceneMode: '2d' | '3d', sceneFailed: boolean,
  actor?: {username:string,role:string}|null,
}>()
const emit = defineEmits<{
  frame: [index: number], playing: [value: boolean], speed: [value: number],
  select: [index: number], scenario: [value: string], run: [],
  sceneMode: [value: '2d' | '3d'], sceneError: [],
  navigate: [page: 'optimize' | 'control' | 'data' | 'events'], evidence: [], method: [topic: string],
}>()

const BoilerScene3D = defineAsyncComponent(() => import('./BoilerScene3D.vue'))
const plantView=ref<'2d'|'3d'>('2d')
type View = '3d' | 'points'
// The full plant view is the selector; the single-boiler detail opens on demand.
const view = ref<View>('points'),detailOpen = ref(false)
const uid = `operator-${useId().replace(/[^\w-]/g, '')}`
const c = computed(() => operatorCopy[props.locale] ?? operatorCopy.en)
const p = (zh: string, en: string, ru: string) => phrase(props.locale, zh, en, ru)
const recordScenario = computed(() => {
  const value = props.simulation?.configuration?.scenario
  return typeof value === 'string' && value.trim()
    ? (['steady', 'surge', 'derating'].includes(value) ? c.value[value as 'steady' | 'surge' | 'derating'] : value) : '—'
})
const op = computed(() => buildOperations(props.simulation, props.frame))
const factoryInventory = computed(() => collectFleetInventory(props.simulation))
const rows = computed<any[]>(() => Array.isArray(props.simulation?.timesteps) ? props.simulation.timesteps : [])
const selectedIndex = computed(() => Math.max(0, Math.min(op.value.boilers.length - 1, props.selectedBoiler)))
const selected = computed(() => op.value.boilers[selectedIndex.value])
const finite = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null
const fmt = (value: unknown, digits = 1) => finite(value) === null ? '—'
  : new Intl.NumberFormat({ zh: 'zh-CN', en: 'en-GB', ru: 'ru-RU' }[props.locale], { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value as number)
const fmtShortfall = (value: unknown) => typeof value === 'number' && value > 0 && value < .005 ? `<${fmt(.01, 2)}` : fmt(value, 2)
const pct = (value: number | null | undefined) => value == null ? null : value * 100
const hasFrames = computed(() => op.value.currentFrame >= 0)
const hasEventField = computed(() => rows.value.some(row => Array.isArray(row?.events)))
const hasCurrentEventField = computed(() => {
  const events = rows.value[op.value.currentFrame]?.events
  return Array.isArray(events) && events.every(value => typeof value === 'string' && value.trim().length > 0)
})
const hasDelivery = computed(() => rows.value.some(row => finite(row?.delivered) !== null))
const pressureOutside = computed(() => op.value.current.pressure !== null && op.value.pressureBounds !== null
  && (op.value.current.pressure < op.value.pressureBounds[0] || op.value.current.pressure > op.value.pressureBounds[1]))
const hasShortfall = computed(() => op.value.shortfall !== null && op.value.shortfall > 0 && (op.value.activeEvents.includes('delivery_shortfall') || op.value.shortfall > .0001))
const staleMeasurements = computed(() => op.value.activeEvents.includes('measurement_stale') || rows.value[op.value.currentFrame]?.measurement?.stale === true)
const previousBoiler = computed(() => {
  const id = selected.value?.id
  if (op.value.currentFrame <= 0 || !id || op.value.boilers.filter(boiler => boiler.id === id).length !== 1) return null
  const matches = buildOperations(props.simulation, op.value.currentFrame - 1).boilers.filter(boiler => boiler.id === id)
  return matches.length === 1 ? matches[0]! : null
})
const sceneEvents = computed(() => op.value.eventSpans.map(span => ({
  key: span.key, label: eventLabel(span.key), frame: span.start, minute: span.startMinute,
})))
const sceneDataAvailable = computed(() => hasFrames.value && !!selected.value)
const visiblePoints = computed(() => op.value.points.filter(point => point.id.startsWith('plant.') || point.id.startsWith(`${selected.value?.id}.`)))
const chartRange = ref<[number, number]>([0, 100])
const chartGroup = computed(() => `overview-${props.simulation?.id ?? uid}`)
// Pass invalid times through so the chart explicitly labels its index fallback.
const xValues = computed(() => rows.value.map(row => finite(row?.minute) ?? NaN))
// Event shading is a property of the record. Keeping it independent of the
// replay cursor avoids rebuilding both ECharts plots on every playback tick.
const chartEvents = computed(() => buildOperations(props.simulation, 0).eventSpans.map(span => ({ start: span.start, end: span.end, label: eventLabel(span.key), color: eventTone(span.key) === 'risk' ? '#ed8b93' : '#e2b775' })))
const eventLanes = computed(() => [...new Set(op.value.eventSpans.map(span => span.key))].slice(0, 3).map(key => ({ key, spans: op.value.eventSpans.filter(span => span.key === key) })))
const laneCount = computed(() => new Set(op.value.eventSpans.map(span => span.key)).size)
watch(() => props.simulation, () => { chartRange.value = [0, 100] })
const labels = computed(() => rows.value.map(row => `${fmt(row?.minute, 0)} ${c.value.minute}`))
const flowSeries = computed(() => [
  ...(hasDelivery.value ? [{ name: c.value.delivered, values: rows.value.map(row => finite(row?.delivered)), color: '#e6e8eb' }] : []),
  { name: c.value.production, values: rows.value.map(row => finite(row?.supply)), color: '#b59ad9', dashed: hasDelivery.value },
  { name: c.value.demand, values: rows.value.map(row => finite(row?.demand)), color: '#6fa8ff', dashed: true },
])
const pressureSeries = computed(() => [
  { name: c.value.pressure, values: rows.value.map(row => finite(row?.pressure)), color: '#e6e8eb' },
])
const eventLabel = (key: string) => c.value.eventLabels[key as keyof typeof c.value.eventLabels] ?? `${c.value.otherEvent} (${key})`
const pointLabel = (key: string) => c.value.labels[key as keyof typeof c.value.labels] ?? key
const eventTone = (key: string) => ['pressure_low', 'pressure_high', 'relief_venting'].includes(key) ? 'risk' : 'attention'
const equipmentStatus = (boiler: OperationBoiler) => boiler.available === null ? c.value.unknown
  : boiler.available <= 0 ? c.value.offline : boiler.available < .999 ? c.value.limited : c.value.available
// 总览顶部的一句话结论：先回答“供汽够不够、压力是否在范围内、有没有事件”。
const headlineTone = computed(() => pressureOutside.value ? 'risk' : hasShortfall.value ? 'attention' : op.value.delivered === null ? 'unknown' : 'ok')
const headline = computed(() => {
  const unit = op.value.pressureUnit
  const bounds = op.value.pressureBounds
  if (op.value.delivered === null) return p('当前时刻缺少交付数据，无法判断供汽状态', 'Delivery data is missing at this moment', 'Нет данных об отпуске пара в этот момент')
  if (pressureOutside.value && bounds) return p(`母管压力超出工作范围 ${fmt(bounds[0])}–${fmt(bounds[1])} ${unit}`, `Header pressure is outside ${fmt(bounds[0])}–${fmt(bounds[1])} ${unit}`, `Давление вне диапазона ${fmt(bounds[0])}–${fmt(bounds[1])} ${unit}`)
  if (hasShortfall.value) return p('当前时刻供汽低于需求，压力在工作范围内', 'At this moment steam delivery is below demand; pressure is within range', 'В текущий момент отпуск пара ниже потребности; давление в норме')
  return p('当前时刻供汽满足需求，母管压力在工作范围内', 'At this moment steam delivery meets demand; header pressure is within range', 'В текущий момент потребность в паре покрыта; давление в норме')
})
const headlineDetail = computed(() => {
  const parts: string[] = []
  const demand = op.value.demand
  if (hasShortfall.value && op.value.shortfall !== null) {
    const share = typeof demand === 'number' && demand > 0 ? fmt(op.value.shortfall / demand * 100, 1) : ''
    const gap = fmtShortfall(op.value.shortfall)
    parts.push(p(`当前缺口 ${gap} t/h${share ? `（需求的 ${share}%）` : ''}`, `Current shortfall ${gap} t/h${share ? ` (${share}% of demand)` : ''}`, `Текущий дефицит ${gap} т/ч${share ? ` (${share}% потребности)` : ''}`))
  }
  const spans = op.value.eventSpans.length
  if (spans) parts.push(p(`本次回放共 ${spans} 段事件，已在趋势图和事件时间带中标出`, `${spans} event periods in this replay are marked on the trends`, `В записи ${spans} периодов событий, они отмечены на графиках`))
  parts.push(p(`第 ${fmt(op.value.current.minute, 0)} 分钟 · 记录中 ${factoryInventory.value.entries.length} 台锅炉`, `Minute ${fmt(op.value.current.minute, 0)} · ${factoryInventory.value.entries.length} recorded boilers`, `${fmt(op.value.current.minute, 0)} мин · котлов в записи: ${factoryInventory.value.entries.length}`))
  return parts.join(p('。', '. ', '. '))
})
const summary = computed(() => {
  if (pressureOutside.value) return c.value.summaryPressure
  if (hasShortfall.value) return c.value.summaryShortfall
  if (op.value.activeEvents.some(key => ['predictor_fallback', 'solver_fallback', 'predictor_guard'].includes(key))) return c.value.summaryFallback
  if (op.value.boilers.some(boiler => boiler.available !== null && boiler.available < .999)) return c.value.summaryDerated
  if (!hasCurrentEventField.value || op.value.delivered === null) return c.value.summaryMissing
  if (op.value.activeEvents.length) return c.value.summaryEvent
  return c.value.summaryNormal
})
const predictorName = computed(() => {
  const declared = props.simulation?.metadata?.predictor?.actual ?? props.simulation?.metadata?.predictor?.selected
  if (typeof declared !== 'string' || !declared.trim()) return c.value.missing
  return ({ physics: c.value.physics, linear: c.value.linear, ann: c.value.ann } as Record<string, string>)[declared] ?? declared
})

function setView(next: View) {
  view.value = next
  if (next === '3d') emit('sceneMode', '3d')
}
async function inspectFactoryBoiler(index: number) {
  emit('select', index)
  detailOpen.value = true
  setView('points')
  await nextTick()
  const target = document.getElementById(`${uid}-detail`)
  target?.scrollIntoView({ block: 'center', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  target?.focus({ preventScroll: true })
}
function returnToFactory() {
  detailOpen.value = false
  const target = document.getElementById(`${uid}-factory`)
  target?.scrollIntoView({ block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  target?.focus({ preventScroll: true })
}
function seek(index: number) { emit('playing', false); emit('frame', index) }
function play() { if (op.value.currentFrame >= rows.value.length - 1 && !props.playing) emit('frame', 0); emit('playing', !props.playing) }
function restart() { emit('frame', 0); emit('playing', true) }
function tabKey(event: KeyboardEvent, index: number) {
  const tabs: View[] = ['3d', 'points']
  const next = event.key === 'ArrowRight' ? (index + 1) % tabs.length : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length
    : event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : -1
  if (next < 0) return
  event.preventDefault(); setView(tabs[next]); document.getElementById(`${uid}-tab-${tabs[next]}`)?.focus()
}
</script>

<template>
  <div class="operator-workspace op-dashboard">
    <section class="op-replay-context op-playback op-replay-bar" data-replay-context :aria-label="c.replay">
      <button class="op-replay-action play-toggle" type="button" :disabled="!hasFrames" :title="playing ? c.pause : c.play" :aria-label="playing ? c.pause : c.play" @click="play"><Icon :name="playing ? 'pause' : 'play'" :size="15" /><span data-replay-state :data-playing="playing">{{ hasFrames ? (playing ? p('暂停', 'Pause', 'Пауза') : p('播放', 'Play', 'Пуск')) : c.noFrames }}</span></button>
      <button type="button" class="op-reset" :disabled="!hasFrames" :title="c.restart" :aria-label="c.restart" @click="restart"><Icon name="refresh" :size="14" /></button>
      <span class="op-timecode"><b>{{ fmt(op.current.minute, 0) }}</b><span>/ {{ fmt(rows.at(-1)?.minute, 0) }} {{ c.minute }}</span></span>
      <input class="timeline" type="range" min="0" :max="Math.max(0, rows.length - 1)" :value="Math.max(0, op.currentFrame)" :disabled="!hasFrames" :aria-label="c.replay" @input="seek(Number(($event.target as HTMLInputElement).value))" />
      <button class="op-speed" type="button" :title="c.speed" :aria-label="`${c.speed} ${speed}×`" @click="emit('speed', speed === 1 ? 2 : speed === 2 ? 4 : 1)">{{ speed }}×</button>
      <span class="op-record-tag" data-record-analysis :title="p('当前回放的仿真记录','Simulation record being replayed','Воспроизводимая запись модели')">{{ recordScenario }} · {{ fmt(simulation?.configuration?.horizon, 0) }} {{ c.minute }} · seed {{ fmt(simulation?.configuration?.seed, 0) }}<span v-if="pending" class="op-pending">{{ c.pending }}</span></span>
    </section>

    <div class="op-headline" :data-tone="headlineTone" data-overview-headline aria-live="polite">
      <i aria-hidden="true"></i>
      <div><p class="op-headline-text">{{ headline }}</p><p class="op-headline-detail" data-overview-reading-scope>{{ headlineDetail }}</p></div>
    </div>

    <div class="op-kpis" data-overview-readings>
      <section class="op-kpi" data-metric="delivered"><div class="op-kpi-label"><span>{{ c.delivered }}</span><button class="op-method-link" :aria-label="c.flowTheory" @click="emit('method', 'plant')"><Icon name="info" :size="16" /></button></div>
        <div class="op-value">{{ fmt(op.delivered) }}<small>t/h</small></div>
        <div class="op-kpi-detail"><span>{{ c.demand }} <b>{{ fmt(op.demand) }}</b></span><span>{{ c.production }} <b>{{ fmt(op.production) }}</b></span></div>
      </section>
      <section class="op-kpi" data-metric="pressure" :class="{ 'op-kpi-risk': pressureOutside }"><div class="op-kpi-label"><span>{{ op.pressureUnit === 'bar(a)' ? c.absolutePressure : c.pressure }}</span><button class="op-method-link" :aria-label="c.pressureTheory" @click="emit('method', 'plant')"><Icon name="info" :size="16" /></button></div>
        <div class="op-value">{{ fmt(op.current.pressure, 2) }}<small>{{ op.pressureUnit }}</small></div>
        <div class="op-kpi-detail"><span>{{ c.bounds }} <b>{{ op.pressureBounds ? `${fmt(op.pressureBounds[0])}–${fmt(op.pressureBounds[1])}` : '—' }}</b></span></div>
      </section>
      <section class="op-kpi" data-metric="fuel"><div class="op-kpi-label"><span>{{ c.fuel }}</span><Icon name="flame" :size="16" /></div>
        <div class="op-value">{{ fmt(op.current.fuel, 0) }}<small>kg/h</small></div>
        <div class="op-kpi-detail"><span>{{ c.efficiency }} <b>{{ fmt(pct(op.current.efficiency)) }} %</b></span></div>
      </section>
      <section class="op-kpi" data-metric="shortfall" :class="{ 'op-kpi-attention': hasShortfall }"><div class="op-kpi-label"><span>{{ c.shortfall }}</span><Icon :name="hasShortfall ? 'info' : 'activity'" :size="16" /></div>
        <div class="op-value">{{ fmtShortfall(op.shortfall) }}<small>t/h</small></div>
        <div class="op-kpi-detail"><span>{{ op.shortfall === null ? c.shortfallUnavailable : hasShortfall ? c.shortfallHint : c.noShortfall }}</span></div>
      </section>
    </div>
    <div v-if="staleMeasurements" class="op-measurement-status" role="status"><span><Icon name="info" :size="16"/>{{c.eventLabels.measurement_stale}}</span><button @click="emit('navigate','control')">{{c.comparison}} <Icon name="arrow" :size="14"/></button></div>

    <section :id="`${uid}-factory`" class="op-factory-workspace" tabindex="-1">
      <div class="op-factory-view-switch" role="group" :aria-label="p('全厂视图','Factory view','Вид котельной')"><button type="button" data-plant-view="2d" :aria-pressed="plantView==='2d'" @click="plantView='2d'"><Icon name="plant" :size="15"/>{{p('2D 工艺图','2D process view','Схема 2D')}}</button><button type="button" data-plant-view="3d" :aria-pressed="plantView==='3d'" @click="plantView='3d'"><Icon name="overview" :size="15"/>{{p('全厂 3D 与配套设施','3D plant and utilities','Котельная и системы 3D')}}</button></div>
      <FactoryOverview v-if="plantView==='2d'" :operations="op" :inventory="factoryInventory" :locale="locale" :playing="playing" :selected-index="selectedIndex" @select="emit('select', $event)" @inspect="inspectFactoryBoiler" />
      <PlantSceneLoader v-else :operations="op" :inventory="factoryInventory" :locale="locale" :playing="playing" :selected-index="selectedIndex" @select="emit('select',$event)" @inspect="inspectFactoryBoiler" @fallback="plantView='2d'" />
    </section>

    <section v-if="detailOpen" :id="`${uid}-detail`" class="op-panel op-boiler-detail" data-boiler-detail tabindex="-1">
      <div class="op-visual-head">
        <div class="op-view-title"><h2>{{ selected?.id ?? '—' }} · {{ p('单台锅炉详情','Boiler detail','Подробно о котле') }}</h2><span>{{ c.sameTime }}</span></div>
        <div class="scene-switch op-view-tabs" role="tablist" :aria-label="c.plant">
          <button v-for="(item, index) in (['3d', 'points'] as const)" :id="`${uid}-tab-${item}`" :key="item"
            type="button" role="tab" :data-view="item" :aria-selected="view === item" :aria-controls="`${uid}-view`" :tabindex="view === item ? 0 : -1"
            :class="{ selected: view === item }" @click="setView(item)" @keydown="tabKey($event, index)">{{ item === '3d' ? c.three : c[item] }}</button>
        </div>
        <button class="op-factory-return" type="button" data-factory-return @click="returnToFactory"><Icon name="close" :size="14" />{{ p('收起详情', 'Close detail', 'Свернуть') }}</button>
      </div>
      <div class="op-detail-grid">
        <div :id="`${uid}-view`" class="op-view-body" role="tabpanel" :aria-labelledby="`${uid}-tab-${view}`" tabindex="0">
          <template v-if="view === '3d'">
            <div v-if="!sceneDataAvailable" class="op-empty"><Icon name="data" :size="28" /><p>{{ hasFrames ? c.unavailable : c.noFrames }}</p></div>
            <div v-else-if="sceneFailed" class="op-empty"><Icon name="info" :size="26" /><p>{{ c.modelError }}</p><button class="quiet-button" @click="setView('points')">{{ c.points }}</button></div>
            <div v-else class="op-3d">
              <Suspense><BoilerScene3D :boilers="op.boilers" :selected="selectedIndex" :pressure="op.current.pressure ?? NaN" :pressure-unit="op.pressureUnit"
                :demand="op.demand ?? NaN" :steam="op.production ?? NaN" :running="playing" :locale="locale"
                :previous="previousBoiler" :pressure-bounds="op.pressureBounds" :delivered="op.delivered" :shortfall="op.shortfall"
                :vented-kg="finite(rows[op.currentFrame]?.balance?.vented_kg)" :frame="op.currentFrame" :frame-count="rows.length" :minute="op.current.minute"
                :events-known="hasCurrentEventField" :active-events="op.activeEvents.map(eventLabel)" :events="sceneEvents"
                @select="emit('select', $event)" @error="emit('sceneError')" @fallback="setView('points')"
                @seek="seek" @events="emit('navigate', 'events')" @method="emit('method', $event)" />
                <template #fallback><div class="op-empty" role="status">{{ c.modelLoading }}</div></template>
              </Suspense>
            </div>
          </template>
          <div v-else class="op-tab-content">
            <div class="op-tab-note"><span>{{ c.pointHint }}</span><button @click="emit('navigate', 'data')">{{ c.dataSources }} <Icon name="arrow" :size="13" /></button></div>
            <div class="op-table-scroll"><table class="op-point-table"><thead><tr><th>{{ c.point }}</th><th>{{ c.value }}</th><th>{{ c.unit }}</th><th>{{ c.origin }}</th></tr></thead>
              <tbody><tr v-for="point in visiblePoints" :key="point.id" :class="{ 'is-missing': point.quality === 'unavailable' }">
                <td>{{ pointLabel(point.labelKey) }}<small>{{ point.id }}</small></td><td class="op-number">{{ point.id === 'plant.shortfall' ? fmtShortfall(point.value) : fmt(point.value, point.unit === 'kg/h' ? 0 : 2) }}</td><td>{{ point.unit }}</td>
                <td><span class="op-quality">{{ point.quality === 'computed' ? c.computed : c.missing }}</span><small>{{ fmt(point.minute, 0) }} {{ c.minute }}</small></td>
              </tr></tbody></table></div>
          </div>
        </div>
        <aside class="op-inspector op-detail-facts">
        <template v-if="selected">
          <div class="op-selected-title"><span>{{ selected.id }} · {{ c.load }}</span><b :class="{ 'op-amber': selected.available !== null && selected.available < .999 }">{{ equipmentStatus(selected) }}</b></div>
          <div class="op-selected-facts">
            <span>{{ c.production }}<b>{{ fmt(selected.steam) }} <small>t/h</small></b></span>
            <span>{{ c.fuel }}<b>{{ fmt(selected.fuel, 0) }} <small>kg/h</small></b></span>
            <span>{{ c.storedHeat }}<b>{{ fmt(selected.stored_heat_mj, 0) }} <small>MJ</small></b></span>
            <span>{{ c.nominal }}<b>{{ fmt(selected.nominalCapacity, 0) }} <small>t/h</small></b></span>
          </div>
        </template>
        <div class="op-summary" :class="{ 'has-attention': op.activeEvents.length || hasShortfall, 'has-risk': pressureOutside }">
          <div class="op-summary-head"><h3>{{ c.summary }}</h3><span>{{ fmt(op.current.minute, 0) }} {{ c.minute }}</span></div>
          <p>{{ summary }}</p>
          <div v-if="op.activeEvents.length" class="op-active-events"><button v-for="key in op.activeEvents.slice(0, 2)" :key="key" :class="eventTone(key)" @click="emit('navigate', 'events')"><Icon name="info" :size="12" />{{ eventLabel(key) }}</button><button v-if="op.activeEvents.length > 2" @click="emit('navigate', 'events')">+{{ op.activeEvents.length - 2 }}</button></div>
        </div>
        <div class="op-predictor"><span>{{ c.actualPredictor }}</span><button @click="emit('method', 'observer')">{{ predictorName }}<Icon name="info" :size="13" /></button></div>
        </aside>
      </div>
    </section>

    <div class="op-trends">
      <section class="op-panel"><div class="op-chart-head"><div><h2>{{ c.flowTrend }}</h2><span>{{ p('同一时刻的实际交付、锅炉产汽与需求；PI 对照见“调度与控制”。','Delivery, boiler output and demand at the same instant; PI comparison is under Dispatch & control.','Отпуск, выработка и потребность в один момент; сравнение с PI — в разделе управления.') }}</span></div><button :aria-label="c.flowTheory" @click="emit('method', 'plant')"><Icon name="info" :size="16" /></button></div>
        <TrendChart :series="flowSeries" :labels="labels" :x-values="xValues" :x-label="c.minute" :locale="locale" :cursor="Math.max(0, op.currentFrame)" :height="280" :area="false" :group="chartGroup" :zoom="true" :show-legend="true" :range="chartRange" :events="chartEvents" unit="t/h" @select="seek" @range="chartRange = $event" />
      </section>
      <section class="op-panel"><div class="op-chart-head"><div><h2>{{ c.pressureTrend }}</h2><span>{{ op.pressureBounds ? `${c.bounds} ${fmt(op.pressureBounds[0])}–${fmt(op.pressureBounds[1])} ${op.pressureUnit}` : c.missing }}</span></div><button :aria-label="c.pressureTheory" @click="emit('method', 'plant')"><Icon name="info" :size="16" /></button></div>
        <TrendChart :series="pressureSeries" :bounds="op.pressureBounds ?? undefined" :labels="labels" :x-values="xValues" :x-label="c.minute" :locale="locale" :cursor="Math.max(0, op.currentFrame)" :height="280" :area="false" :group="chartGroup" :zoom="true" :show-legend="true" :range="chartRange" :events="chartEvents" :unit="op.pressureUnit" @select="seek" @range="chartRange = $event" />
      </section>
    </div>

    <section class="op-panel op-event-timeline" :aria-label="c.eventTimeline">
      <p class="op-events-note"><InfoHint :label="p('事件带与顶部状态的口径','How event bands relate to the headline','Как связаны полосы событий и заголовок')" :caption="p('口径说明','How to read','Как читать')">{{p('事件带覆盖整段回放，顶部状态只对应当前游标；交付不足也可能是持续微量缺口，持续时间不代表缺口大小。','Event bands cover the whole replay; the headline describes only the current cursor. A delivery shortfall can be small and persistent; duration does not measure its size.','Полосы событий относятся ко всему воспроизведению, а заголовок — к текущему моменту. Дефицит может быть небольшим и длительным; длительность не определяет его величину.')}}</InfoHint></p>
      <div class="op-chart-head"><div><h2>{{ c.eventTimeline }}</h2><span>{{ c.eventTimelineHint }}</span></div><button data-events-open @click="emit('navigate', 'events')">{{ p('在事件中心复核','Review in Events','Проверить в событиях') }} <b>{{ op.eventSpans.length }}</b><Icon name="arrow" :size="14" /></button></div>
      <div v-if="eventLanes.length" class="op-event-lanes">
        <div v-for="lane in eventLanes" :key="lane.key" class="op-event-lane"><span :title="eventLabel(lane.key)">{{ eventLabel(lane.key) }}</span><div class="op-lane-track">
          <button v-for="span in lane.spans" :key="span.start" :data-frame="span.start" :data-end-frame="span.end" :data-event="span.key" :class="[eventTone(span.key), { 'at-cursor': span.active }]" :style="{ left: `${span.start / Math.max(1, rows.length) * 100}%`, width: `${Math.max(.8, (span.end - span.start + 1) / Math.max(1, rows.length) * 100)}%` }" :title="`${eventLabel(span.key)} · ${fmt(span.startMinute, 0)}–${fmt(span.endMinute, 0)} ${c.minute}`" :aria-label="`${eventLabel(span.key)}, ${fmt(span.startMinute, 0)} ${c.minute}. ${c.seekEvent}`" @click="seek(span.start)" />
          <i class="op-lane-cursor" :style="{ left: `${Math.max(0, op.currentFrame) / Math.max(1, rows.length - 1) * 100}%` }" /></div></div>
        <div class="op-event-scale"><span>{{ laneCount > 3 ? c.moreEvents.replace('{count}', String(laneCount - 3)) : c.wholeReplay }}</span><div><span>{{ fmt(rows[0]?.minute, 0) }} {{ c.minute }}</span><span>{{ fmt(rows.at(-1)?.minute, 0) }} {{ c.minute }}</span></div></div>
      </div>
      <p v-else class="op-no-events">{{ hasEventField ? c.noReplayEvents : c.eventsMissing }}</p>
    </section>

    <nav class="op-next-actions op-next-row" :aria-label="p('下一步','Next steps','Дальше')"><button data-next="optimize" @click="emit('navigate', 'optimize')">{{ c.allocation }}<Icon name="arrow" :size="14" /></button><button data-next="control" @click="emit('navigate', 'control')">{{ c.comparison }}<Icon name="arrow" :size="14" /></button></nav>
  </div>
</template>

<style scoped>
.op-factory-return{display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:8px 10px;border:1px solid var(--op-line);border-radius:6px;background:transparent;color:#a9c4ed;font-size:var(--fs-meta)}.op-factory-return>svg{transform:rotate(180deg)}
.op-record-analysis{display:flex;align-items:baseline;justify-content:space-between;gap:8px 20px;flex-wrap:wrap;padding:16px 0 0;border-top:1px solid var(--op-line);scroll-margin-top:90px}.op-record-analysis h2{font-size:17px;font-weight:600;line-height:1.5}.op-record-analysis>span{font-size:var(--fs-meta);color:var(--op-dim);line-height:1.6}
.op-measurement-status{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;border:1px solid #806646;border-radius:7px;background:#2c2a26;padding:11px 15px;font-size:13px;color:#e7bf87}.op-measurement-status>span,.op-measurement-status>button{display:flex;align-items:center;gap:8px}.op-measurement-status>button{padding:3px 0;background:transparent;border:0;color:#dadadb;font-size:var(--fs-meta)}
.op-record-context{display:flex;flex-wrap:wrap;gap:6px 20px;margin-top:-8px;padding:0 2px;font-size:var(--fs-meta);line-height:1.6;color:#a7a9ad}.op-record-context>span{display:inline-flex;flex-wrap:wrap;gap:3px 7px}.op-record-context b{font-weight:500;color:#dcdee1;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.operator-workspace{--op-panel:var(--panel,#1c1e21);--op-line:var(--border,#36383c);--op-dim:var(--muted,#a7a9ad);--op-accent:var(--cyan,#6495df);display:flex;flex-direction:column;gap:20px;min-width:0;color:#eeeff2;font-size:14px}.operator-workspace button{font:inherit;cursor:pointer}.operator-workspace button:disabled{cursor:default;opacity:.5}.operator-workspace button:focus-visible{outline:2px solid #85aae2;outline-offset:3px}.operator-workspace h2,.operator-workspace h3,.operator-workspace p{margin:0}.op-toolbar{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap;margin:0}.op-scenarios{display:flex;gap:4px;padding:4px;border:1px solid var(--op-line);border-radius:8px;background:#191b1e}.op-scenarios button{display:flex;align-items:center;gap:7px;min-height:38px;padding:8px 13px;border:1px solid transparent;border-radius:5px;background:transparent;color:#babcc0;font-size:13px;line-height:1.35}.op-scenarios button.selected{background:#292b2e;border-color:#374a66;color:#c3d7f4}.op-run-actions{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.op-context{display:grid;grid-template-columns:14px auto;gap:3px 7px;font-size:var(--fs-meta);line-height:1.3;color:#a5a7aa}.op-context>b{color:#dbdde1;font-weight:500}.op-context>span{grid-column:2}.op-context>svg{margin-top:1px}.op-pending{font-size:var(--fs-meta);color:#e6c189}.op-run-actions .primary-button{font-size:13px;min-height:42px}.op-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px}.op-kpi{position:relative;min-width:0;padding:18px 20px 16px;border:1px solid var(--op-line);border-radius:10px;background:var(--op-panel)}.op-kpi:before{content:'';position:absolute;left:20px;top:0;width:38px;height:2px;background:#607eaa}.op-kpi-label{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:13px;color:#c4c6ca;min-height:20px;line-height:1.4}.op-kpi-label>svg{color:#778cac}.op-method-link{display:inline-grid;place-items:center;min-width:26px;min-height:26px;background:transparent;color:#99acc8;border:0;padding:2px;border-radius:4px}.op-method-link:hover{color:#8eb5f0;background:#2d2f32}.op-value{margin:11px 0 12px;font-size:38px;font-weight:600;letter-spacing:-1px;line-height:1.08;white-space:nowrap;font-variant-numeric:tabular-nums}.op-value small{margin-left:9px;font-size:var(--fs-meta);font-weight:400;letter-spacing:0;color:#a7a9ad}.op-kpi-detail{display:flex;flex-wrap:wrap;gap:5px 13px;min-height:17px;font-size:var(--fs-meta);line-height:1.5;color:#a5a7aa}.op-kpi-detail b{font-weight:500;color:#dcdee1;margin-left:4px;font-variant-numeric:tabular-nums}.op-kpi-risk{border-color:#90545c}.op-kpi-risk:before{background:#e88f99}.op-kpi-risk .op-value{color:#f2a6ae}.op-kpi-attention{border-color:#756047}.op-kpi-attention:before{background:#d9ac6e}.op-kpi-attention .op-value{color:#f1c78b}.op-main-grid{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:20px;align-items:stretch}.op-panel{min-width:0;border:1px solid var(--op-line);border-radius:10px;background:var(--op-panel);overflow:hidden}.op-visual-panel{display:flex;flex-direction:column}.op-visual-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:17px 20px;border-bottom:1px solid var(--op-line)}.op-view-title h2,.op-aside-head h2,.op-chart-head h2{font-size:15px;line-height:1.4;font-weight:600;letter-spacing:.01em}.op-view-title>span{display:block;margin-top:5px;font-size:var(--fs-meta);color:#a1a3a6;line-height:1.45}.op-view-tabs{display:flex;gap:3px;background:#17191c;border:1px solid #3c3e41;border-radius:7px;padding:4px;flex-shrink:0}.op-view-tabs button{min-height:33px;padding:6px 11px;font-size:var(--fs-meta);line-height:1.35;white-space:nowrap;border-radius:4px;border:0;background:transparent;color:#b5b7bb}.op-view-tabs button.selected{background:#36383c;color:#d7e2f3}.op-tab-count{display:inline-flex;align-items:center;justify-content:center;min-width:17px;border-radius:4px;background:#63656844;color:#d4d6da;font-size:var(--fs-meta);padding:1px 4px;margin-left:5px}.op-view-body{min-width:0;min-height:356px;flex:1;position:relative;background:#1a1c1f;outline-offset:-3px}.op-process{height:100%;display:flex;flex-direction:column;justify-content:center;min-height:356px}.op-process-facts{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:13px 20px;color:#aeb0b4;font-size:var(--fs-meta);line-height:1.6;border-top:1px solid #383a3e44}.op-process-facts>span{display:flex;align-items:flex-start;gap:7px;max-width:72%}.op-process-facts>span>svg{flex:0 0 14px;margin-top:2px}.op-process-facts>button{display:flex;align-items:center;gap:6px;flex-shrink:0;border:0;background:transparent;color:#a2badf;font-size:var(--fs-meta)}.op-scene-warning{display:flex;align-items:center;gap:6px;padding:10px 18px;font-size:var(--fs-meta);color:#ecc38c}.op-3d{height:auto;min-height:0;padding:10px}.op-3d :deep(.boiler-scene-3d){border-radius:6px;min-height:0;height:auto}.op-empty{min-height:260px;height:100%;display:flex;flex-direction:column;justify-content:center;align-items:center;gap:15px;text-align:center;color:#b7b9bd;font-size:14px;padding:24px}.op-empty>svg{color:#758db0}.op-playback{display:flex;align-items:center;gap:10px;min-height:60px;padding:12px 17px;border-top:1px solid var(--op-line);background:#1f2124}.op-playback .play-toggle{display:grid;place-items:center;width:34px;height:34px;flex:0 0 34px;border:1px solid #41526b;border-radius:6px;background:#202d41;color:#a7c3ed}.op-reset{display:grid;place-items:center;width:28px;height:32px;flex:0 0 28px;border:0;background:transparent;color:#b5b7bb}.op-timecode{display:flex;align-items:baseline;gap:5px;font-size:var(--fs-meta);color:#a2a4a8;white-space:nowrap;font-variant-numeric:tabular-nums}.op-timecode b{font-size:16px;color:#eaebed;font-weight:500}.op-playback .timeline{width:100%;min-width:30px;flex:1;height:5px;margin:0 4px;accent-color:#6893d4}.op-play-status{color:#8fa2bf;font-size:var(--fs-meta);white-space:nowrap}.op-speed{min-width:38px;min-height:32px;border:1px solid #4c4e52;border-radius:5px;background:#2b2d30;color:#cbcdd1;font-size:var(--fs-meta)}.op-inspector{display:flex;flex-direction:column;gap:13px;padding:18px}.op-aside-head{display:flex;justify-content:space-between;align-items:center;gap:10px}.op-boiler-list{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px}.op-boiler-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:9px 3px;align-items:center;min-width:0;min-height:56px;padding:10px 8px;border:1px solid #44464a;border-radius:6px;background:#1f2124;color:#c9cbce;text-align:left;margin:0}.op-boiler-row:hover{background:#2f3134}.op-boiler-row.selected{border-color:#4d6d9e;background:#2f3134}.op-boiler-name b{font-size:13px;font-weight:600;color:#e9ebee}.op-boiler-load b{font-size:13px;font-weight:500;font-variant-numeric:tabular-nums;white-space:nowrap}.op-boiler-bar{display:block;height:3px;border-radius:3px;grid-column:1/-1;background:#44464a;overflow:hidden}.op-boiler-bar i{display:block;height:100%;background:#7b95bc}.selected .op-boiler-bar i{background:#6490d1}.op-selected-title{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:var(--fs-meta);color:#a8aaad;line-height:1.4}.op-selected-title b{font-size:var(--fs-meta);color:#c3cede;font-weight:500;text-align:right}.op-selected-title .op-amber{color:#eac18b}.op-selected-facts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px 15px;padding-bottom:2px}.op-selected-facts>span{display:flex;flex-direction:column;gap:5px;font-size:var(--fs-meta);color:#a6a8ab;line-height:1.4}.op-selected-facts b{font-size:21px;font-weight:600;color:#e9eaed;font-variant-numeric:tabular-nums;line-height:1.2}.op-selected-facts small{font-size:var(--fs-meta);color:#b1b3b7;font-weight:400}.op-summary{padding:12px;border:1px solid #45474b;border-radius:7px;background:#232529}.op-summary.has-attention{border-color:#76603f;background:#292c2b}.op-summary.has-risk{border-color:#81515c;background:#2e2631}.op-summary-head{display:flex;justify-content:space-between;align-items:center;gap:7px}.op-summary-head h3{font-size:13px;font-weight:500;color:#e2e4e8}.op-summary-head>span{font-size:var(--fs-meta);color:#a9abaf}.op-summary p{margin-top:8px;font-size:var(--fs-meta);color:#c6c8cc;line-height:1.7}.op-active-events{display:flex;gap:5px;flex-wrap:wrap;margin-top:10px}.op-active-events button{display:flex;align-items:center;gap:5px;border:1px solid #a5813b66;border-radius:4px;padding:4px 6px;background:#96713811;color:#eac390;font-size:var(--fs-meta);line-height:1.35;text-align:left}.op-active-events button.risk{border-color:#a8647466;color:#f0b1ba;background:#95506711}.op-predictor{display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:var(--fs-meta);color:#a8aaad}.op-predictor>button{display:flex;align-items:center;gap:6px;font-size:var(--fs-meta);color:#c6c8cb;background:transparent;border:0;padding:0}.op-next-actions{margin-top:auto;display:grid;grid-template-columns:1fr 1fr;gap:7px}.op-next-actions>button{display:flex;justify-content:space-between;align-items:center;gap:6px;min-height:38px;padding:7px 9px;border:1px solid #47494c;border-radius:5px;background:#222427;color:#d2d4d7;text-align:left;font-size:var(--fs-meta);line-height:1.4}.op-next-actions>button:hover{background:#333538}.op-next-actions>.op-evidence{grid-column:1/-1;justify-content:center;border:0;min-height:26px;background:transparent;color:#b5b7ba;font-size:var(--fs-meta)}.op-tab-content{display:flex;flex-direction:column;height:405px;overflow:hidden}.op-tab-note{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:15px 19px;border-bottom:1px solid #3b3d41;color:#babcbf;font-size:var(--fs-meta);line-height:1.6}.op-tab-note>button{display:flex;align-items:center;gap:5px;padding:0;border:0;background:transparent;color:#a1b8da;font-size:var(--fs-meta);white-space:nowrap}.op-table-scroll,.op-event-scroll{flex:1;overflow:auto;scrollbar-width:thin;scrollbar-color:#465a78 #1f2125}.op-point-table{width:100%;border-collapse:collapse;font-size:13px;text-align:left;line-height:1.5}.op-point-table th{position:sticky;top:0;z-index:1;padding:10px 18px;border-bottom:1px solid #47494d;background:#2a2c2f;color:#bdbfc3;font-size:var(--fs-meta);font-weight:500;white-space:nowrap}.op-point-table td{padding:11px 18px;border-bottom:1px solid #393b3e;color:#d8dade}.op-point-table tr:last-child td{border-bottom:0}.op-point-table small{display:block;margin-top:3px;font-size:var(--fs-meta);color:#8395b1;font-variant-numeric:tabular-nums}.op-point-table .op-number{font-size:15px;font-variant-numeric:tabular-nums;color:#ebedf0;white-space:nowrap}.op-quality{font-size:var(--fs-meta);color:#bec0c4}.op-point-table .is-missing td,.op-point-table .is-missing .op-quality{color:#95979b}.op-point-table .is-missing .op-number{color:#b2b4b7}.op-events-note{display:block}.op-events-note b{display:block;font-weight:500;color:#dcdee1}.op-events-note span{display:block;margin-top:4px;font-size:var(--fs-meta)}.op-event-columns,.op-event-row{display:grid;grid-template-columns:minmax(180px,1fr) 106px 151px;align-items:center;gap:12px}.op-event-columns{position:sticky;top:0;z-index:1;padding:11px 18px;background:#2a2c2f;border-bottom:1px solid #47494d;font-size:var(--fs-meta);color:#bdbfc3}.op-event-list{list-style:none;margin:0;padding:0}.op-event-row{width:100%;padding:13px 18px;border:0;border-bottom:1px solid #393b3e;background:transparent;text-align:left;color:#d8dade;font-size:13px!important;min-height:57px}.op-event-row:hover{background:#1a2c48}.op-event-row.at-cursor{background:#2e3034;box-shadow:inset 3px 0 #6a92ce}.op-event-name{display:flex;align-items:center;gap:7px;flex-wrap:wrap;line-height:1.5}.op-event-name i{width:7px;height:7px;background:#dbb479;transform:rotate(45deg);flex:0 0 7px}.op-event-name i.risk{background:#e693a0}.op-event-name small{padding:2px 5px;border-radius:3px;color:#a1bae0;background:#50688b25;font-size:var(--fs-meta)}.op-event-time{font-size:var(--fs-meta);font-variant-numeric:tabular-nums;color:#c4c6c9;white-space:nowrap}.op-event-time small{font-size:var(--fs-meta);color:#a2a4a7}.op-event-state{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:var(--fs-meta);line-height:1.45;color:#91a3bf}.op-event-timeline{padding-bottom:16px}.op-chart-head{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:17px 20px 12px}.op-chart-head>div>span{display:block;font-size:var(--fs-meta);line-height:1.5;color:#8da0bc;margin-top:4px}.op-chart-head>button{display:flex;align-items:center;gap:8px;background:transparent;border:0;padding:4px 0;color:#9db1ce;font-size:var(--fs-meta);white-space:nowrap}.op-chart-head>button>b{min-width:22px;padding:2px 5px;text-align:center;font-size:var(--fs-meta);font-weight:500;border-radius:4px;background:#253854;color:#d4d6d9}.op-event-lanes{display:flex;flex-direction:column;gap:9px;padding:0 20px}.op-event-lane{display:grid;grid-template-columns:minmax(140px,190px) minmax(0,1fr);gap:15px;align-items:center}.op-event-lane>span{font-size:var(--fs-meta);color:#babcc0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.op-lane-track{position:relative;min-height:18px;border-radius:4px;background:repeating-linear-gradient(90deg,transparent 0,transparent calc(25% - 1px),#31466655 25%),#25272b}.op-lane-track>button{position:absolute;top:3px;height:12px;min-width:3px;border:1px solid #af91588c;border-radius:3px;background:#b6914866;padding:0;cursor:pointer}.op-lane-track>button.risk{background:#af657777;border-color:#d984968c}.op-lane-track>button.at-cursor{background:#dbb064aa;border-color:#efc992}.op-lane-track>button.at-cursor.risk{background:#d08698bb;border-color:#f1b3be}.op-lane-cursor{position:absolute;top:-3px;bottom:-3px;border-left:1px solid #f0f1f2;pointer-events:none;box-shadow:0 0 4px #c7daf655}.op-event-scale{display:grid;grid-template-columns:minmax(140px,190px) minmax(0,1fr);gap:15px;font-size:var(--fs-meta);color:#8095b5;margin-top:2px}.op-event-scale>div{display:flex;justify-content:space-between;font-variant-numeric:tabular-nums}.op-no-events{padding:4px 20px 0;font-size:13px;color:#adafb3}.op-trends{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}.op-trends :deep(.trend-wrap){padding:0 10px 8px}.op-trends :deep(.chart-tooltip){font-size:var(--fs-meta)}
@media(min-width:1700px){.op-main-grid{grid-template-columns:minmax(0,1fr) 350px}.op-inspector{padding:20px}.op-summary p{font-size:13px}.op-view-body,.op-process{min-height:366px}.op-kpi{padding:21px 24px 19px}.op-value{font-size:42px}}
@media(max-width:1250px){.op-main-grid{grid-template-columns:minmax(0,1fr) 292px;gap:16px}.op-kpis{gap:12px}.op-kpi{padding:16px}.op-value{font-size:32px}.op-value small{font-size:var(--fs-meta);margin-left:6px}.op-visual-head{padding:15px}.op-view-title>span{max-width:220px}.op-view-tabs button{padding:6px 9px}.op-inspector{padding:15px;gap:12px}.op-next-actions>button{padding:7px}.op-process-facts{padding-inline:15px;flex-wrap:wrap}.op-process-facts>span{max-width:100%}.op-process-facts>button{margin-left:auto}.op-play-status{display:none}.op-trends{gap:16px}.op-chart-head{padding-inline:16px}.op-event-columns,.op-event-row{grid-template-columns:minmax(156px,1fr) 82px 120px;gap:10px;padding-inline:14px}.op-event-state{font-size:var(--fs-meta)}.op-point-table td,.op-point-table th{padding-inline:13px}}
@media(max-width:1080px){.op-main-grid{grid-template-columns:minmax(0,1fr)}.op-inspector{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:13px 22px;padding:18px}.op-aside-head{grid-column:1}.op-boiler-list{grid-column:1;grid-row:2}.op-selected-title{grid-column:1;grid-row:3}.op-selected-facts{grid-column:1;grid-row:4}.op-summary{grid-column:2;grid-row:1/4}.op-predictor{grid-column:2;grid-row:4;align-self:start}.op-next-actions{grid-column:2;grid-row:4;align-self:end;padding-top:32px}.op-next-actions>.op-evidence{min-height:23px}.op-view-title>span{max-width:none}.op-process{min-height:335px}.op-view-body{min-height:335px}.op-kpi-label{font-size:var(--fs-meta)}.op-kpi-detail{font-size:var(--fs-meta)}.op-trends{grid-template-columns:1fr}.op-context{font-size:var(--fs-meta)}.op-event-columns,.op-event-row{grid-template-columns:minmax(160px,1fr) 105px 170px}}
@media(max-width:680px){.operator-workspace{gap:16px}.op-toolbar{align-items:stretch;flex-direction:column}.op-scenarios{width:100%}.op-scenarios button{flex:1;justify-content:center;gap:5px;padding:8px 6px;font-size:var(--fs-meta)}.op-scenarios button svg{display:none}.op-run-actions{justify-content:space-between;gap:10px}.op-context{font-size:var(--fs-meta)}.op-pending{order:3;width:100%}.op-run-actions .primary-button{font-size:var(--fs-meta);min-height:38px}.op-kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.op-kpi{padding:14px}.op-kpi:before{left:14px;width:28px}.op-kpi-label{font-size:var(--fs-meta);align-items:flex-start;min-height:34px}.op-kpi-label>svg{width:14px;height:14px}.op-method-link{min-width:20px;min-height:20px}.op-value{font-size:31px;margin:9px 0}.op-value small{font-size:var(--fs-meta);margin-left:5px}.op-kpi-detail{font-size:var(--fs-meta);gap:4px 8px}.op-visual-head{align-items:flex-start;padding:15px;gap:12px}.op-view-title h2{font-size:15px}.op-view-title>span{font-size:var(--fs-meta)}.op-view-tabs{width:100%;gap:3px}.op-view-tabs button{flex:1;padding:7px 5px;font-size:var(--fs-meta)}.op-view-body{min-height:355px}.op-process{min-height:355px}.op-process-facts{padding:12px 14px;font-size:var(--fs-meta);gap:8px}.op-process-facts>button{font-size:var(--fs-meta)}.op-playback{gap:6px;padding:10px;min-height:55px}.op-playback .play-toggle{width:30px;height:32px;flex-basis:30px}.op-reset{width:23px;flex-basis:23px}.op-timecode{font-size:var(--fs-meta);gap:4px}.op-timecode b{font-size:14px}.op-speed{min-width:32px}.op-playback .timeline{margin-inline:2px}.op-inspector{display:flex;padding:16px;gap:13px}.op-boiler-row{min-height:57px;padding:11px}.op-selected-facts{grid-template-columns:repeat(2,minmax(0,1fr));gap:15px}.op-summary p{font-size:13px}.op-next-actions{padding-top:0;width:100%;align-self:stretch}.op-predictor{align-self:stretch}.op-3d{padding:6px}.op-tab-content{height:450px}.op-tab-note{padding:13px;align-items:flex-start;flex-direction:column;gap:7px}.op-events-note{display:block}.op-point-table{font-size:var(--fs-meta);min-width:440px}.op-point-table td,.op-point-table th{padding:10px}.op-point-table small{font-size:var(--fs-meta)}.op-point-table .op-number{font-size:14px}.op-quality{font-size:var(--fs-meta)}.op-event-columns,.op-event-row{grid-template-columns:minmax(150px,1fr) 88px 133px;gap:10px;padding-inline:12px;min-width:414px}.op-event-row{font-size:var(--fs-meta)!important}.op-event-time{font-size:var(--fs-meta)}.op-event-name small{font-size:var(--fs-meta)}.op-event-state{font-size:var(--fs-meta)}.op-chart-head{padding:15px 14px 11px;align-items:flex-start}.op-chart-head h2{font-size:15px}.op-chart-head>div>span{font-size:var(--fs-meta)}.op-event-lanes{padding-inline:14px;gap:11px}.op-event-lane,.op-event-scale{grid-template-columns:105px minmax(0,1fr);gap:10px}.op-event-lane>span{font-size:var(--fs-meta)}.op-event-scale{font-size:var(--fs-meta)}.op-event-timeline .op-chart-head{gap:8px}.op-event-timeline .op-chart-head>div>span{font-size:var(--fs-meta)}.op-trends :deep(.trend-wrap){padding-inline:5px}.op-no-events{padding-inline:14px}}
@media(prefers-reduced-motion:reduce){.operator-workspace *{scroll-behavior:auto!important;transition:none!important}}

.operator-workspace.op-dashboard { gap: 16px; }
.op-dashboard .op-replay-context {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px 16px;
  min-width: 0; padding: 4px 0 8px; border-bottom: 1px solid var(--op-line);
  font-size: var(--fs-meta); color: #aeb0b3;
}
.op-replay-position { display: flex; align-items: center; gap: 8px; min-width: 0; }
.op-replay-position > svg { flex: 0 0 auto; color: #bbbdc0; }
.op-replay-position > span { display: flex; flex-wrap: wrap; gap: 3px 9px; line-height: 1.5; }
.op-replay-position b { color: #ebecef; font-weight:500; font-variant-numeric: tabular-nums; white-space: nowrap; }
.op-dashboard .op-replay-action {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 44px;
  padding: 8px 18px; border: 1px solid transparent; border-radius: 6px; background: var(--accent-strong, #2f74e0); color: #fff;
  font-size: 14px; font-weight: 600; line-height: 1.4;
}
.op-dashboard .op-replay-action:hover:not(:disabled) { background: #3b82f0; }
.op-replay-source { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 4px; margin-left: auto; padding: 6px 9px; border: 1px solid #86633b; border-radius: 5px; background: #30271c; color: #e8c993; line-height: 1.5; }
.op-replay-source > svg { flex: 0 0 auto; }
.op-headline { display: flex; align-items: flex-start; gap: 12px; margin: 2px 0 -4px; }
.op-headline > i { flex: 0 0 auto; width: 10px; height: 10px; margin-top: 10px; border-radius: 50%; background: var(--ok, #3dbe8b); }
.op-headline[data-tone=attention] > i { background: var(--warn, #f0a43a); }
.op-headline[data-tone=risk] > i { background: var(--alarm, #f2655a); }
.op-headline[data-tone=unknown] > i { background: var(--idle, #80868e); }
.op-headline-text { margin: 0; font-size: 21px; line-height: 1.45; font-weight: 600; color: var(--text-primary, #eceef0); }
.op-headline-detail { margin: 3px 0 0; font-size: 14px; line-height: 1.6; color: var(--text-secondary, #c2c6cb); }
.op-dashboard .op-controls { display: grid; gap: 8px; min-width: 0; }
.operator-workspace.op-dashboard .op-toolbar { gap: 8px 16px; }
.operator-workspace.op-dashboard .op-scenarios { padding: 2px; gap: 2px; }
.operator-workspace.op-dashboard .op-scenarios button { min-height: 44px; padding: 6px 12px; }
.operator-workspace.op-dashboard .op-run-actions { gap: 10px; }
.operator-workspace.op-dashboard .op-run-actions .primary-button { min-height: 44px; }
.operator-workspace.op-dashboard .op-record-context {
  margin: 0; padding: 2px 0; border: 0; background: transparent; gap: 4px 18px;
  color: #a5a7aa; font-size: var(--fs-meta);
}
.operator-workspace.op-dashboard .op-kpi { padding: 12px 16px 14px; border-radius: 8px; }
.operator-workspace.op-dashboard .op-kpi-label { min-height: 44px; align-items: center; }
.operator-workspace.op-dashboard .op-value { margin: 4px 0 9px; }
.operator-workspace.op-dashboard .op-method-link,
.operator-workspace.op-dashboard .op-chart-head > button { min-width: 44px; min-height: 44px; justify-content: center; }
.operator-workspace.op-dashboard .op-chart-head { padding-top: 14px; padding-bottom: 8px; }
.operator-workspace.op-dashboard .op-view-tabs button { min-height: 44px; }
@media (max-width: 680px) {
  .operator-workspace.op-dashboard { gap: 14px; }
  .op-dashboard .op-replay-context { gap: 4px 10px; }
  .op-replay-position { flex: 1; }
  .op-replay-source { flex-basis: 100%; margin-left: 0; font-size: var(--fs-meta); }
  .operator-workspace.op-dashboard .op-kpis { gap: 10px; }
  .operator-workspace.op-dashboard .op-kpi { padding: 9px 12px 12px; }
  .operator-workspace.op-dashboard .op-kpi-label { font-size: var(--fs-meta); gap: 4px; }
  .operator-workspace.op-dashboard .op-value { margin: 3px 0 7px; font-size: 29px; line-height: 1.25; }
  .operator-workspace.op-dashboard .op-kpi-detail { gap: 3px 8px; }
  .operator-workspace.op-dashboard .op-scenarios button { padding: 6px; font-size: var(--fs-meta); }
  .operator-workspace.op-dashboard .op-run-actions { justify-content: flex-end; }
  .operator-workspace.op-dashboard .op-pending { order: 0; width: auto; margin-right: auto; }
  .operator-workspace.op-dashboard .op-record-context { font-size: var(--fs-meta); gap: 3px 12px; }
}

.op-factory-workspace{min-width:0;scroll-margin-top:90px}.op-factory-view-switch{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}.op-factory-view-switch button{display:flex;align-items:center;justify-content:center;gap:8px;min-height:44px;padding:9px 16px;border:1px solid #3c4f6b;border-radius:5px;background:#282a2e;color:#bcbec2;font:inherit;font-size:var(--fs-meta);cursor:pointer}.op-factory-view-switch button[aria-pressed=true]{border-color:#90a9ce;background:#2d4364;color:#eaecf0}.op-factory-view-switch button:focus-visible,.op-factory-workspace:focus-visible{outline:2px solid #9ab4da;outline-offset:3px}@media(max-width:600px){.op-factory-view-switch button{flex:1;min-width:0;padding:9px 10px;font-size:var(--fs-meta)}.op-factory-view-switch button svg{flex-shrink:0}}

/* 2026-10-14 restructure: one replay bar, on-demand boiler detail */
.op-replay-bar{position:sticky;top:72px;z-index:6;display:flex;align-items:center;gap:10px;flex-wrap:wrap;min-height:56px;padding:8px 14px;margin-bottom:16px;border:1px solid var(--op-line);border-radius:8px;background:#1f2124f2;-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px)}
.op-replay-bar .op-replay-action{display:inline-flex;align-items:center;gap:7px;width:auto;height:auto;flex:0 0 auto;min-height:40px;padding:0 14px;white-space:nowrap;border:1px solid #2f74e0;border-radius:6px;background:#2f74e0;color:#fff;font-weight:600;font-size:13px;cursor:pointer}
.op-replay-bar .op-replay-action:disabled{opacity:.5;cursor:not-allowed}
.op-replay-bar .op-reset,.op-replay-bar .op-speed{min-width:40px;min-height:40px;border:1px solid #45474b;border-radius:6px;background:#26282b;color:#d2d4d7;cursor:pointer}
.op-replay-bar .timeline{flex:1 1 220px;min-width:120px;accent-color:#6fa8ff}
.op-replay-bar .op-timecode{font-variant-numeric:tabular-nums;color:#d2d4d7;white-space:nowrap}
.op-record-tag{display:inline-flex;align-items:center;gap:8px;font-size:var(--fs-meta);color:#aeb2b8;white-space:nowrap}
.op-record-tag .op-pending{color:#f0a43a}
.op-boiler-detail{margin-top:20px}
.op-detail-grid{display:grid;grid-template-columns:minmax(0,1fr) 300px;min-width:0}
.op-detail-facts{border-left:1px solid var(--op-line)}
.op-next-row{display:flex;flex-wrap:wrap;gap:8px;margin-top:20px}
.op-next-row>button{display:inline-flex;align-items:center;gap:8px;min-height:44px;padding:8px 14px;border:1px solid #47494c;border-radius:6px;background:#222427;color:#d2d4d7;font-size:13px;cursor:pointer}
.op-next-row>button:hover{background:#333538}
@media(max-width:900px){.op-detail-grid{grid-template-columns:minmax(0,1fr)}.op-detail-facts{border-left:0;border-top:1px solid var(--op-line)}.op-replay-bar{position:static;gap:8px;padding:8px 10px}.op-replay-bar .timeline{order:5;flex-basis:100%}.op-record-tag{order:6;flex-basis:100%;white-space:normal}}
</style>
