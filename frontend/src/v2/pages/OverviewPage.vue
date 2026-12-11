<script setup lang="ts">
// L1 overview: the live 3D boiler house fills the stage and the operator panels float over it — status, headline
// readings (short trend + recent band + limits), each boiler, active alarms (click to locate in 3D) and a legend.
// Values hang on their parts and pipes of measured systems carry flow light. Narrow screens stack the panels below.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '../../components/AppIcon.vue'
import { request } from '../../workbench'
import { href } from '../router'
import { state, selectedSource, openAssistant, canAsk, dataName } from '../state'
import { siteDateTime, value as fmt, unit } from '../format'
import PriorityBadge from '../components/PriorityBadge.vue'
import AlarmState from '../components/AlarmState.vue'
import Freshness from '../components/Freshness.vue'
import Explain from '../components/Explain.vue'
import PlantTwin, { type Mark, type BoilerLabel, type ValueTag, type Flow, type Fire } from '../components/PlantTwin.vue'
import { boilerIndex, partOf, targetOf, BOILER_EQUIPMENT, BOILER_PARTS, KPI_ROLES, type Target } from '../plant-binding'
import { sceneCount } from '../plant-scenes'
import PlantTwinV3 from '../components/PlantTwinV3.vue'
import { previewEnabled, v3Kind, v3Available, v3Target } from '../plant-v3'
import { XCOLOR } from '../plant-xray'

type Observation = { value: number | null; quality: string; sample_index: number | null; observed_at: string | null }
type Card = { key: string; name: string; unit: string; asset_key: string; asset_name: string; latest_observation: Observation | null; freshness: { status: string } }
type Screen = {
  generated_at: string; source: { key: string; name: string; nature: string; metadata: Record<string, unknown> } | null
  assets: { key: string; name: string; kind: string }[]; points: Card[]; series: Observation[]
  freshness: { status: string }; monitor: { status: string }; trainer: { status: string }
}
type Alarm = { key: string; id: number; priority: 'high' | 'medium' | 'low'; active: boolean; acknowledged: boolean | null; revision: number | null
  kind: string; type: string; detected_at: string | null; trigger: { value: number | null; sample_index: number | null }
  asset: { key: string; name: string }; point: { key: string; name: string; unit: string } }
type Reading = { key: string; trend: (number | null)[]; band: { low: number; high: number; samples: number } | null; limits: { kind: string; threshold: number }[] }

const { t, te, locale } = useI18n()
const screen = ref<Screen | null>(null), activeAlarms = ref<Alarm[]>([]), unacked = ref(0), failed = ref(false)
const readings = ref<Record<string, Reading>>({}), acking = ref(false), ackError = ref(false)
const twin = ref<{ resetView: () => void } | null>(null)
const twinFailed = ref(false)
const focus = ref<{ alarm?: string; unit?: string; part?: string; node?: string } | null>(null)
let timer: ReturnType<typeof setInterval> | undefined

const overrides = computed(() => (screen.value?.source?.metadata?.plant_binding ?? {}) as Record<string, string>)
const bound = computed(() => boilerIndex(screen.value?.assets ?? []))
const boundIndexes = computed(() => [...bound.value.values()])
// As many boilers as the source has (one Blender scene per count), so no empty boiler is drawn.
const boilerCount = computed(() => sceneCount(bound.value.size))
/* Per-source 3D (default; ?plant3d=old for the old scene): coal / refinery / hot-water scene by the source's boilers; otherwise the DKVR scene. */
const preview = previewEnabled()
const v3 = computed(() => { const kind = preview ? v3Kind(screen.value?.assets ?? []) : null; return v3Available(kind) ? kind : null })
const bind = (assetKey: string, point: { key: string; name?: string }) => v3.value ? v3Target(v3.value, assetKey, point, bound.value, overrides.value) : targetOf(assetKey, point, bound.value, overrides.value)
const target = (a: Alarm) => bind(a.asset.key, a.point)
const synthetic = computed(() => selectedSource.value?.metadata?.synthetic_faults === true || screen.value?.source?.metadata?.synthetic_faults === true)
const position = computed(() => [...(screen.value?.series ?? [])].reverse().find(row => row.sample_index !== null)?.sample_index ?? null)
const pointAlarm = (key: string) => activeAlarms.value.find(a => a.point.key === key) ?? null

function partName(part: string) { return part ? (te('plant.parts.' + part) ? t('plant.parts.' + part) : part) : t('plant.twin.whole') }
function boilerName(index: number) {
  const asset = (screen.value?.assets ?? []).find(a => bound.value.get(a.key) === index)
  return asset?.name ? dataName(asset.name, locale.value) : t('plant.boiler', { n: index + 1 })
}
function where(tg: Target | null, a?: Alarm) { return tg ? `${boilerName(Number(tg.unit.split('-')[1]))} · ${partName(tg.part)}` : dataName(a?.asset.name, locale.value) }
function show(value: number | null | undefined) { return value === null || value === undefined ? '—' : fmt(value, locale.value, 1) }
function reading(card: Card) { return show(card.latest_observation?.value) }
/* Headline value: the newest sample, or, when that sample is missing, the newest valid value of the short trend,
   shown dimmed and labelled (2026-11-25: a public record ending on missing samples showed a column of dashes). */
function headline(card: Card) {
  const value = card.latest_observation?.value
  if (value !== null && value !== undefined) return { text: show(value), lastValid: false }
  const trend = readings.value[card.key]?.trend ?? []
  const last = [...trend].reverse().find((v): v is number => typeof v === 'number')
  return last === undefined ? { text: '—', lastValid: false } : { text: show(last), lastValid: true }
}

/* Headline readings: one point per role in the order of KPI_ROLES, else the first points. */
const kpis = computed(() => {
  const points = screen.value?.points ?? []
  const picked = [...new Set(KPI_ROLES.map(r => points.find(p => r.test.test(p.key + ' ' + p.name))).filter((p): p is Card => !!p))]
  return (picked.length ? picked : points).slice(0, 4)
})
/* Flow light: a system flows when the source has its flow point; speed is the latest value relative to the recent band. */
const FLOW_POINTS: { system: string; test: RegExp }[] = [
  { system: 'steam', test: /steam_flow|主蒸汽流量/i }, { system: 'air', test: /primary_air_flow|air_flow|一次风/i },
  { system: 'water', test: /feed_?water_flow|给水流量/i }, { system: 'gas', test: /fuel_flow|gas_flow|燃料量|燃气流量/i }]
const flowCards = computed(() => FLOW_POINTS.flatMap(f => { const card = (screen.value?.points ?? []).find(p => f.test.test(p.key + ' ' + p.name)); return card ? [{ system: f.system, card }] : [] }))
const flows = computed<Flow[]>(() => flowCards.value.map(({ system, card }) => {
  const value = card.latest_observation?.value, band = readings.value[card.key]?.band
  const speed = value === null || value === undefined ? 0 : band && band.high > 0 ? Math.max(0, value / band.high) : value > 0 ? 1 : 0
  const owner = bound.value.get(card.asset_key)
  return { system, speed, boilers: owner === undefined ? [] : [owner] }
}))
/* Burner flame per bound boiler (2026-12-02): its firing point, else fuel or steam flow, relative to the recent band.
   A boiler without such a point gets no flame rather than an invented one. */
const FIRE_ROLES = [/fir(e|ing)_?rate|燃烧率/i, /fuel_flow|gas_flow|燃料量|燃气流量/i, /steam_flow|主蒸汽流量/i]
const fires = computed<(Fire & { stale?: boolean })[]>(() => {
  const out: (Fire & { stale?: boolean })[] = []
  for (const index of boundIndexes.value) {
    const own = (screen.value?.points ?? []).filter(p => bound.value.get(p.asset_key) === index)
    const card = FIRE_ROLES.map(r => own.find(p => r.test(p.key + ' ' + p.name))).find(Boolean)
    if (!card) continue
    const latest = card.latest_observation?.value
    const value = latest ?? [...(readings.value[card.key]?.trend ?? [])].reverse().find((v): v is number => typeof v === 'number')
    const band = readings.value[card.key]?.band
    if (value === null || value === undefined) continue
    out.push({ boiler: index, level: band && band.high > 0 ? Math.max(0, value / band.high) : value > 0 ? 1 : 0, stale: latest === null || latest === undefined })
  }
  return out
})
/* Flow on pipes (2026-12-02): measured systems as before. Combustion-side systems that every fired boiler has (fuel gas,
   air, flue gas, water circulation) but that have no flow point here follow the firing level instead, marked inferred.
   Steam, blowdown and condensate are never inferred: a hot-water source has no steam. */
const INFERRED_SYSTEMS = ['gas', 'air', 'flue', 'water']
const allFlows = computed<Flow[]>(() => {
  const firing = fires.value.filter(f => f.level > 0.02)
  if (v3.value === 'hotwater') {
    // Hot-water hall: each boiler's built-in pump runs while it fires (Raypak 8652): supply/return water, gas, vent and
    // combustion air move then. Fixed speed: the firing rate shows that it runs, not how much flows.
    const running = firing.map(f => f.boiler)
    return running.length ? ['supply', 'return', 'gas', 'flue', 'air'].map(system => ({ system, speed: 0.6, boilers: running, inferred: true })) : []
  }
  if (!firing.length) return flows.value
  const level = Math.max(...firing.map(f => f.level))
  const inferred = v3.value === 'coal' ? [...INFERRED_SYSTEMS, 'coal'] : INFERRED_SYSTEMS
  return [...flows.value, ...inferred.filter(system => !flows.value.some(f => f.system === system))
    .map(system => ({ system, speed: level, boilers: firing.map(f => f.boiler), inferred: true }))]
})
const inferredSystems = computed(() => v3.value === 'hotwater' ? [] : allFlows.value.filter(f => f.inferred).map(f => f.system))
const hotWaterFlowing = computed(() => v3.value === 'hotwater' && allFlows.value.length > 0)
const hotWaterStale = computed(() => fires.value.some(f => f.level > 0.02 && f.stale))
/* Movie-mode captions: up to three "name value unit" lines per scene node. */
const nodeValues = computed(() => {
  const out: Record<string, string[]> = {}
  for (const p of screen.value?.points ?? []) {
    const tg = bind(p.asset_key, p)
    if (!tg) continue
    const list = (out[tg.node] ??= []), h = headline(p)
    if (list.length < 3) list.push(v3.value ? `${dataName(p.name, locale.value)}  ${h.text}${h.text === '—' ? '' : ' ' + unit(p.unit)}${h.lastValid ? ' · ' + t('overview.lastValid') : ''}`.trim()
      : `${dataName(p.name, locale.value)}  ${h.text} ${unit(p.unit)}`.trim())
  }
  return out
})
/* Hide the floating panels so the 3D fills the stage (for showing on a projector). Remembered per browser; shown by default. */
const PANELS_KEY = 'boiler-overview-panels'
const panelsHidden = ref((() => { try { return localStorage.getItem(PANELS_KEY) === 'hidden' } catch { return false } })())
const hidePanels = computed(() => panelsHidden.value && wide.value)
function togglePanels() { panelsHidden.value = !panelsHidden.value; try { localStorage.setItem(PANELS_KEY, panelsHidden.value ? 'hidden' : 'shown') } catch { /* private mode */ } }
const flowingSystems = computed(() => flows.value.filter(f => f.speed > 0 && f.boilers.length).map(f => f.system))

const marks = computed<Mark[]>(() => activeAlarms.value.flatMap(a => { const tg = target(a); return tg ? [{ node: tg.node, level: a.priority, unacked: a.acknowledged === false }] : [] }))
/* Value tags on parts: points in alarm always; all points of a focused boiler. At most two per part. */
const tags = computed<ValueTag[]>(() => {
  const perNode = new Map<string, number>(), out: ValueTag[] = []
  const points = [...(screen.value?.points ?? [])].sort((a, b) => Number(!!pointAlarm(b.key)) - Number(!!pointAlarm(a.key)))
  for (const p of points) {
    const tg = bind(p.asset_key, p)
    if (!tg || !tg.part) continue
    if (!pointAlarm(p.key) && focusBoiler.value !== tg.unit) continue
    const n = perNode.get(tg.node) ?? 0
    if (n >= 2) continue
    perNode.set(tg.node, n + 1)
    out.push({ key: p.key, node: tg.node, name: p.name, value: reading(p), unit: unit(p.unit), level: pointAlarm(p.key)?.priority ?? null })
  }
  return out
})
const boilers = computed<BoilerLabel[]>(() => Array.from({ length: boilerCount.value }, (_, index) => {
  const mine = activeAlarms.value.filter(a => target(a)?.unit === `boiler-${index}`)
  const level = (['high', 'medium', 'low'] as const).find(l => mine.some(a => a.priority === l)) ?? null
  return { index, name: boilerName(index), bound: boundIndexes.value.includes(index), alarms: mine.length, unacked: mine.filter(a => a.acknowledged === false).length, level }
}))
function boilerPoints(index: number) {
  const asset = (screen.value?.assets ?? []).find(a => bound.value.get(a.key) === index)
  return asset ? (screen.value?.points ?? []).filter(p => p.asset_key === asset.key) : []
}
const top = computed(() => activeAlarms.value.find(a => a.acknowledged === false) ?? activeAlarms.value[0] ?? null)
const services = computed(() => [screen.value?.monitor?.status, screen.value?.trainer?.status])
const servicesOk = computed(() => services.value.every(s => s === 'ready'))
const serviceWorst = computed(() => services.value.find(s => s !== 'ready') ?? 'ready')
/* Panels float over the 3D on wide screens; tell the scene how much of each side they cover. */
const wide = ref(window.innerWidth > 1100 && window.innerHeight >= 700)
const inset = computed(() => wide.value ? { left: 372, right: 352 } : { left: 0, right: 0 })
function onResize() { wide.value = window.innerWidth > 1100 && window.innerHeight >= 700 }

/* Range bar geometry for a headline reading: band, limits and the current value on one scale. */
function scale(card: Card) {
  const r = readings.value[card.key], value = card.latest_observation?.value
  const alarm = pointAlarm(card.key), trigger = alarm?.type === 'rule' ? alarm.trigger.value : null
  const numbers = [value, trigger, r?.band?.low, r?.band?.high, ...(r?.limits ?? []).map(l => l.threshold), ...(r?.trend ?? [])].filter((v): v is number => typeof v === 'number')
  if (!numbers.length) return null
  let lo = Math.min(...numbers), hi = Math.max(...numbers)
  const pad = (hi - lo || Math.abs(hi) || 1) * 0.1; lo -= pad; hi += pad
  const at = (v: number) => `${((v - lo) / (hi - lo)) * 100}%`
  return { band: r?.band ? { left: at(r.band.low), width: `${((r.band.high - r.band.low) / (hi - lo)) * 100}%` } : null,
    limits: (r?.limits ?? []).map(l => ({ ...l, left: at(l.threshold) })), mark: typeof value === 'number' ? at(value) : null,
    trigger: typeof trigger === 'number' ? at(trigger) : null }
}
function spark(card: Card) {
  const values = (readings.value[card.key]?.trend ?? []).filter((v): v is number => typeof v === 'number')
  if (values.length < 2) return ''
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1
  return values.map((v, i) => `${(i / (values.length - 1)) * 110},${22 - ((v - lo) / span) * 20}`).join(' ')
}
function limitText(card: Card) {
  const a = pointAlarm(card.key), limit = a?.type === 'rule' ? readings.value[card.key]?.limits.find(l => l.kind === a.kind) : null
  if (!a) return ''
  if (!limit) return t('kind.' + a.kind)
  // The alarm was raised at its trigger value; the reading beside it may since have moved back inside the limit.
  if (a.trigger.value !== null) return t(a.kind === 'below' ? 'overview.triggeredBelow' : 'overview.triggeredAbove', { p: show(a.trigger.value), v: show(limit.threshold) })
  return t(a.kind === 'below' ? 'overview.belowLimit' : 'overview.aboveLimit', { v: show(limit.threshold) })
}

/* ---- Side panels in data-wall style (2026-12-09, teacher's request): every figure below comes from the same screen,
   readings and alarm data as before; nothing is invented to fill a tile. ---- */
const alarmCounts = computed(() => (['high', 'medium', 'low'] as const).map(level => ({ level, n: activeAlarms.value.filter(a => a.priority === level).length })))
const alarmMax = computed(() => Math.max(1, ...alarmCounts.value.map(c => c.n)))
/* Where the current value sits in its recent band (0..1), for the ring on each headline tile. */
function bandPos(card: Card) {
  const band = readings.value[card.key]?.band, value = card.latest_observation?.value
  if (!band || typeof value !== 'number' || band.high <= band.low) return null
  return Math.max(0, Math.min(1, (value - band.low) / (band.high - band.low)))
}
const RING = 2 * Math.PI * 22
function ringDash(card: Card) { const k = bandPos(card); return k === null ? null : `${(k * RING).toFixed(1)} ${RING.toFixed(1)}` }
/* Media moving now: one row per system, measured or inferred, with its speed (relative to the recent band). */
const flowRows = computed(() => {
  const rows = new Map<string, { system: string; speed: number; inferred: boolean }>()
  // Hot-water hall: the 3D uses a fixed pump speed (no flow point); the bar follows the firing level instead of showing that constant.
  const firing = Math.max(0, ...fires.value.map(f => f.level))
  for (const f of allFlows.value) if (!rows.has(f.system)) rows.set(f.system, { system: f.system, speed: Math.min(1.2, v3.value === 'hotwater' ? firing : f.speed), inferred: !!f.inferred })
  return [...rows.values()]
})
function colour(system: string) { const c = XCOLOR[system]; return c === undefined ? '#8fa3b8' : '#' + c.toString(16).padStart(6, '0') }
function fireOf(index: number) { return fires.value.find(f => f.boiler === index) ?? null }
/* Trend panel: one headline reading at a time, with its recent band. */
const trendKey = ref<string | null>(null)
const trendCard = computed(() => kpis.value.find(c => c.key === trendKey.value) ?? kpis.value[0] ?? null)
const trendChart = computed(() => {
  const card = trendCard.value; if (!card) return null
  const r = readings.value[card.key], values = (r?.trend ?? []).map(v => typeof v === 'number' ? v : null)
  const nums = [...values, r?.band?.low, r?.band?.high].filter((v): v is number => typeof v === 'number')
  if (values.filter(v => v !== null).length < 2) return null
  let lo = Math.min(...nums), hi = Math.max(...nums); const pad = (hi - lo || Math.abs(hi) || 1) * 0.12; lo -= pad; hi += pad
  const W = 300, H = 96, x = (i: number) => (i / (values.length - 1)) * W, y = (v: number) => H - ((v - lo) / (hi - lo)) * H
  const pts = values.map((v, i) => v === null ? null : `${x(i).toFixed(1)},${y(v).toFixed(1)}`).filter(Boolean) as string[]
  const first = values.findIndex(v => v !== null), last = values.length - 1 - [...values].reverse().findIndex(v => v !== null)
  return { W, H, line: pts.join(' '), area: `${x(first).toFixed(1)},${H} ${pts.join(' ')} ${x(last).toFixed(1)},${H}`,
    band: r?.band ? { y: y(r.band.high), h: y(r.band.low) - y(r.band.high) } : null, lo, hi }
})

/** 3D node for a clicked unit/part (boiler part, per-boiler equipment, or shared equipment). */
function nodeOf(unitId: string, part = '') {
  const index = unitId.startsWith('boiler-') ? unitId.split('-')[1] : null
  if (index !== null && BOILER_EQUIPMENT[part]) return `${BOILER_EQUIPMENT[part]}-${index}`
  if (index !== null && (BOILER_PARTS as readonly string[]).includes(part)) return `${unitId}__${part}`
  return unitId
}
const focusBoiler = computed(() => focus.value?.unit?.startsWith('boiler-') ? focus.value.unit : focusAlarm.value ? target(focusAlarm.value)?.unit ?? null : null)
const focusAlarm = computed(() => focus.value?.alarm ? activeAlarms.value.find(a => a.key === focus.value!.alarm) ?? null : null)
const focusNode = computed(() => focusAlarm.value ? target(focusAlarm.value)?.node ?? null : focus.value?.node ?? (focus.value?.unit ? nodeOf(focus.value.unit, focus.value.part) : null))
const focusAlarmsHere = computed(() => activeAlarms.value.filter(a => { const node = target(a)?.node; return !!node && (node === focusNode.value || node.startsWith(focusNode.value + '__')) }))
const focusPoints = computed(() => {
  const f = focus.value; if (!f?.unit?.startsWith('boiler-') || focusAlarm.value) return []
  return boilerPoints(Number(f.unit.split('-')[1])).filter(p => !f.part || (v3.value ? bind(p.asset_key, p)?.part ?? '' : partOf(p, overrides.value)?.part ?? '') === f.part)
})
function pick(hit: { unit: string; part: string; node?: string }) {
  const node = v3.value && hit.node ? hit.node : nodeOf(hit.unit, hit.part)
  const alarm = activeAlarms.value.find(a => target(a)?.node === node)
  focus.value = alarm ? { alarm: alarm.key } : v3.value ? { unit: hit.unit, part: hit.part, node } : { unit: hit.unit, part: hit.part }
}
function locate(a: Alarm) { focus.value = { alarm: a.key } }
function resetView() { focus.value = null; twin.value?.resetView() }
async function acknowledge(a: Alarm) {
  if (a.type !== 'rule' || a.revision === null) return
  acking.value = true; ackError.value = false
  try { await request(`alerts/episodes/${a.id}/actions/`, { action: 'acknowledge', expected_revision: a.revision, note: '' }); await load() }
  catch { ackError.value = true } finally { acking.value = false }
}

async function load() {
  if (!state.source) return
  try {
    const [data, list] = await Promise.all([
      request<Screen>('forecasting/screen/?' + new URLSearchParams({ source: state.source })),
      request<{ alarms: Alarm[]; counts: { active_unacknowledged: number } }>('alerts/unified/?' + new URLSearchParams({ source: state.source, state: 'active', limit: '100' })),
    ])
    screen.value = data; activeAlarms.value = list.alarms; unacked.value = list.counts.active_unacknowledged
    failed.value = false
    const keys = [...new Set([...kpis.value.map(c => c.key), ...flowCards.value.map(f => f.card.key)])].slice(0, 8)
    if (keys.length) {
      const body = await request<{ readings: Reading[] }>('forecasting/readings/?' + new URLSearchParams({ source: state.source, points: keys.join(',') }))
      readings.value = Object.fromEntries(body.readings.map(r => [r.key, r]))
    }
  } catch { failed.value = true }
}

onMounted(() => { void load(); timer = setInterval(() => { if (!document.hidden) void load() }, 10000); addEventListener('resize', onResize) })
onUnmounted(() => { clearInterval(timer); removeEventListener('resize', onResize) })
</script>

<template>
  <div class="overview" data-v2-overview>
    <h1 class="sr-only">{{ t('overview.title') }}</h1>
    <div class="stage">
      <component :is="v3 ? PlantTwinV3 : PlantTwin" v-if="screen && !twinFailed" :key="v3 ? 'v3-' + v3 : boilerCount" ref="twin" :kind="v3 ?? undefined" :count="boilerCount" :boilers="boilers" :marks="marks" :focus="focusNode" :tags="tags" :flows="allFlows" :fires="fires" :values="nodeValues" :inset="hidePanels ? { left: 0, right: 0 } : inset"
        @pick="pick" @clear="focus = null" @fallback="twinFailed = true">
        <template #tools>
          <button type="button" class="btn ghost" @click="resetView">{{ t('plant.twin.reset') }}</button>
          <button v-if="wide" type="button" class="btn ghost" :aria-pressed="hidePanels" data-view-panels @click="togglePanels">{{ hidePanels ? t('plant.view.showPanels') : t('plant.view.hidePanels') }}</button>
          <a v-if="hidePanels && activeAlarms.length" class="btn chip" :class="top?.priority ?? ''" :href="href('alarms')" data-view-alarm-chip>⚠ {{ t('plant.twin.alarmCount', { n: activeAlarms.length }) }}</a>
        </template>
        <template #info>
          <div class="notes" data-v2-legend>
            <p v-if="inferredSystems.length" data-v2-legend-inferred>{{ t('overview.flow.inferred', { list: inferredSystems.map(s => t('overview.flow.name.' + s)).join('、') }) }}</p>
            <p v-if="hotWaterFlowing" data-v2-legend-inferred>{{ t('overview.flow.hotwater') }}<template v-if="hotWaterStale">{{ t('overview.flow.lastValid') }}</template></p>
            <p>{{ t('overview.flow.alarms') }}</p>
            <p>{{ t('plant.v3.note.' + v3) }}</p>
          </div>
        </template>
        <template #callout>
          <template v-if="focusAlarm">
            <button type="button" class="x" :aria-label="t('plant.twin.close')" @click="focus = null">×</button>
            <span class="row start"><PriorityBadge :priority="focusAlarm.priority" /><AlarmState :active="focusAlarm.active" :acknowledged="focusAlarm.acknowledged" /></span>
            <b>{{ where(target(focusAlarm), focusAlarm) }}</b>
            <span>{{ t('kind.' + focusAlarm.kind) }} · {{ dataName(focusAlarm.point.name, locale) }}<template v-if="focusAlarm.trigger.value !== null"> · <span class="num">{{ show(focusAlarm.trigger.value) }}</span> {{ unit(focusAlarm.point.unit) }}</template></span>
            <span class="meta">{{ siteDateTime(focusAlarm.detected_at, locale) }}</span>
            <span v-if="target(focusAlarm)?.approx" class="meta">{{ t('plant.approx') }}</span>
            <span v-if="ackError" class="meta warn">{{ t('overview.ackFailed') }}</span>
            <span class="actions">
              <button v-if="focusAlarm.type === 'rule' && focusAlarm.acknowledged === false && canAsk" type="button" class="btn primary" data-twin-ack :disabled="acking" @click="acknowledge(focusAlarm)">{{ t('alarms.detail.acknowledge') }}</button>
              <a class="btn" :href="href('alarms', { alarm: focusAlarm.key })">{{ t('plant.twin.details') }}</a>
              <button type="button" class="btn ghost" @click="openAssistant(focusAlarm.key)">{{ t('plant.twin.ask') }}</button>
              <a class="btn ghost" :href="href('trends', { point: focusAlarm.point.key })">{{ t('plant.twin.trend') }}</a>
            </span>
          </template>
          <template v-else-if="focus">
            <button type="button" class="x" :aria-label="t('plant.twin.close')" @click="focus = null">×</button>
            <b>{{ focus.unit?.startsWith('boiler-') ? boilerName(Number(focus.unit.split('-')[1])) + ' · ' + partName(focus.part ?? '') : partName(focus.part ?? '') }}</b>
            <span class="meta">{{ focusAlarmsHere.length ? t('plant.twin.alarmCount', { n: focusAlarmsHere.length }) : t('plant.twin.noAlarmHere') }}</span>
            <ul v-if="focusPoints.length" class="mini">
              <li v-for="p in focusPoints" :key="p.key"><a :href="href('trends', { point: p.key })">{{ dataName(p.name, locale) }}</a><span class="num">{{ reading(p) }} {{ unit(p.unit) }}</span></li>
            </ul>
          </template>
        </template>
      </component>
      <p v-else-if="screen && twinFailed" class="failed3d" role="status">{{ t('plant.twin.failed') }}</p>
    </div>

    <p v-if="!state.source" class="glass empty" aria-live="polite">{{ state.sourcesLoaded ? t('overview.noSource') : t('overview.loadingSources') }}</p>

    <template v-if="screen">
      <div v-show="!hidePanels" class="left">
      <section class="glass scr status-panel" role="status" :class="{ alert: !!top }" data-v2-status>
        <div class="phead"><h2>{{ t('overview.screen.status') }}</h2><Freshness :status="screen.freshness?.status" /></div>
        <p class="line">
          <span v-if="top" class="sq" :class="top.priority" aria-hidden="true" /><Icon v-else name="check" :size="18" />
          <span v-if="top" class="status">{{ where(target(top), top) }} · {{ t('kind.' + top.kind) }}<template v-if="top.acknowledged === false"> · {{ t('plant.twin.unacked') }}</template></span>
          <span v-else class="status">{{ t('overview.statusOk') }}</span>
        </p>
        <div class="tiles">
          <span class="tile"><b class="num glow">{{ boundIndexes.length }}<small> / {{ boilerCount }}</small></b><small>{{ t('overview.boilersWithData') }}</small></span>
          <span class="tile"><b class="num glow" :class="top?.priority ?? ''">{{ activeAlarms.length }}</b><small>{{ t('overview.screen.active') }}</small></span>
          <span class="tile"><b class="num glow" :class="{ medium: unacked > 0 }">{{ unacked }}</b><small>{{ t('plant.twin.unacked') }}</small></span>
          <span class="tile"><b :class="servicesOk ? 'ok' : 'warn'">{{ t('overview.serviceState.' + (['ready', 'unavailable', 'degraded', 'stopped'].includes(serviceWorst ?? '') ? serviceWorst : 'unknown')) }}</b><small>{{ t('overview.services') }}</small></span>
        </div>
        <p class="meta context">
          <template v-if="activeAlarms.length > 1">{{ t('overview.moreAlarms', { n: activeAlarms.length - 1 }) }} · </template>
          <span v-if="position !== null" class="num">{{ t('overview.position', { n: position }) }}</span>
          <span>{{ t('overview.updated', { t: siteDateTime(screen.generated_at, locale) }) }}</span>
        </p>
        <p v-if="synthetic" class="meta synthetic">{{ t('overview.synthetic') }}</p>
        <p v-if="failed" class="meta warn">{{ t('overview.loadFailed') }}</p>
      </section>

      <section class="glass scr kpis" :aria-label="t('overview.points')">
        <div class="phead"><h2>{{ t('overview.screen.kpis') }}</h2><Explain><p>{{ t('overview.bandNote') }}</p><p>{{ t('overview.screen.ringNote') }}</p></Explain></div>
        <div class="kgrid">
          <a v-for="card in kpis" :key="card.key" class="kpi" :class="pointAlarm(card.key)?.priority ?? ''" :href="href('trends', { point: card.key })" :data-kpi="card.key">
            <span class="kpi-head"><span class="name">{{ dataName(card.name, locale) }}</span></span>
            <span class="kpi-body">
              <svg class="ring" viewBox="0 0 52 52" aria-hidden="true">
                <circle cx="26" cy="26" r="22" class="track" />
                <circle v-if="ringDash(card)" cx="26" cy="26" r="22" class="fill" :class="pointAlarm(card.key)?.priority ?? ''" :stroke-dasharray="ringDash(card)!" />
              </svg>
              <span class="kpi-value">
                <span class="num big glow" :class="[pointAlarm(card.key)?.priority ?? '', { dim: headline(card).lastValid }]">{{ headline(card).text }}</span>
                <span class="unit">{{ unit(card.unit) || t('overview.unitUnknown') }}</span>
              </span>
            </span>
            <span v-if="pointAlarm(card.key)" :class="['lim', pointAlarm(card.key)!.priority]">{{ limitText(card) }}</span>
            <span v-else-if="headline(card).lastValid" class="lim stale" data-kpi-last-valid>{{ t('overview.lastValid') }}</span>
            <span v-else-if="card.latest_observation && card.latest_observation.quality !== 'good'" class="lim stale" data-kpi-quality>{{ t('overview.quality.' + card.latest_observation.quality) }}</span>
            <Freshness v-else :status="card.freshness?.status" />
            <span v-if="scale(card)" class="range" aria-hidden="true">
              <i v-if="scale(card)!.band" class="band" :style="scale(card)!.band!" />
              <i v-for="l in scale(card)!.limits" :key="l.kind + l.threshold" class="limit" :style="{ left: l.left }" />
              <i v-if="scale(card)!.trigger" class="trig" :class="pointAlarm(card.key)?.priority ?? ''" :style="{ left: scale(card)!.trigger! }" data-kpi-trigger />
              <i v-if="scale(card)!.mark" class="mark" :class="pointAlarm(card.key)?.priority ?? ''" :style="{ left: scale(card)!.mark! }" />
            </span>
          </a>
        </div>
      </section>

      <section v-if="trendCard" class="glass scr trend-panel" data-v2-trend>
        <div class="phead"><h2>{{ t('overview.screen.trend') }}</h2><a :href="href('trends', { point: trendCard.key })">{{ t('plant.twin.trend') }}</a></div>
        <div class="tabs" role="group" :aria-label="t('overview.screen.trend')">
          <button v-for="card in kpis" :key="card.key" type="button" :aria-pressed="trendCard.key === card.key" :class="{ on: trendCard.key === card.key }" @click="trendKey = card.key">{{ dataName(card.name, locale) }}</button>
        </div>
        <svg v-if="trendChart" class="chart" :viewBox="`0 0 ${trendChart.W} ${trendChart.H}`" preserveAspectRatio="none" role="img" :aria-label="dataName(trendCard.name, locale)">
          <defs><linearGradient id="ov-area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color: var(--wall-blue)" stop-opacity=".45" /><stop offset="1" style="stop-color: var(--wall-blue)" stop-opacity="0" /></linearGradient></defs>
          <rect v-if="trendChart.band" x="0" :y="trendChart.band.y" :width="trendChart.W" :height="trendChart.band.h" class="cband" />
          <polygon :points="trendChart.area" fill="url(#ov-area)" />
          <polyline :points="trendChart.line" class="cline" />
        </svg>
        <p v-else class="meta empty-chart">{{ t('overview.screen.noTrend') }}</p>
        <p v-if="trendChart" class="meta axis"><span class="num">{{ show(trendChart.lo) }}</span><span>{{ t('overview.screen.bandLegend') }}</span><span class="num">{{ show(trendChart.hi) }}</span></p>
      </section>
      </div>

      <div v-if="!twinFailed && !v3" class="glass tools" role="group">
        <button type="button" class="btn ghost" @click="resetView">{{ t('plant.twin.reset') }}</button>
        <button v-if="wide" type="button" class="btn ghost" :aria-pressed="hidePanels" data-view-panels @click="togglePanels">{{ hidePanels ? t('plant.view.showPanels') : t('plant.view.hidePanels') }}</button>
        <a v-if="hidePanels && activeAlarms.length" class="btn chip" :class="top?.priority ?? ''" :href="href('alarms')" data-view-alarm-chip>⚠ {{ t('plant.twin.alarmCount', { n: activeAlarms.length }) }}</a>
      </div>

      <aside v-show="!hidePanels" class="right">
        <section class="glass scr boilers-panel">
          <div class="phead"><h2>{{ t('overview.boilers') }}</h2><span v-if="bound.size > boilerCount" class="meta">{{ t('overview.moreBoilers3d', { n: bound.size - boilerCount }) }}</span></div>
          <ul class="boilers">
            <li v-for="b in boilers" :key="b.index" :class="b.level ?? ''">
              <button type="button" class="boiler" :data-boiler="b.index" @click="focus = { unit: 'boiler-' + b.index, part: '' }">
                <span class="row"><b>{{ dataName(b.name, locale) }}</b>
                  <span class="state pill" :class="b.level ?? (b.bound ? 'ok' : 'none')">{{ !b.bound ? t('plant.twin.unbound') : b.alarms ? '⚠ ' + t('plant.twin.alarmCount', { n: b.alarms }) : t('plant.twin.normal') }}</span></span>
                <span v-if="fireOf(b.index)" class="fire-row">
                  <small>{{ t('overview.screen.firing') }}</small>
                  <span class="bar"><i :style="{ width: Math.min(100, fireOf(b.index)!.level * 100) + '%' }" /></span>
                  <b class="num">{{ Math.round(fireOf(b.index)!.level * 100) }}%</b>
                </span>
              </button>
            </li>
          </ul>
        </section>
        <section class="glass scr flows-panel" data-v2-flows>
          <div class="phead"><h2>{{ t('overview.screen.flows') }}</h2><Explain><p>{{ t('overview.screen.flowNote') }}</p></Explain></div>
          <ul v-if="flowRows.length" class="flows">
            <li v-for="f in flowRows" :key="f.system">
              <i class="dot" :style="{ background: colour(f.system), color: colour(f.system) }" />
              <span class="fname">{{ t('plant.xray.sys.' + f.system) }}</span>
              <span class="bar"><i :style="{ width: Math.min(100, f.speed * 100) + '%', background: colour(f.system) }" /></span>
              <span class="tag" :class="{ inf: f.inferred }">{{ f.inferred ? t('overview.screen.inferred') : t('overview.screen.measured') }}</span>
            </li>
          </ul>
          <p v-else class="panel-body meta">{{ t('overview.screen.noFlow') }}</p>
        </section>
        <section class="glass scr alarms-panel">
          <div class="phead"><h2>{{ t('overview.alarmsTitle') }}</h2><a :href="href('alarms')">{{ t('overview.allAlarms') }}</a></div>
          <div class="acounts" data-v2-alarm-counts>
            <span v-for="c in alarmCounts" :key="c.level" class="acount" :class="c.level">
              <b class="num">{{ c.n }}</b><small>{{ t('priority.' + c.level) }}</small>
              <span class="abar"><i :style="{ height: (c.n / alarmMax) * 100 + '%' }" /></span>
            </span>
          </div>
          <ul v-if="activeAlarms.length" class="alarm-list">
            <li v-for="a in activeAlarms" :key="a.key" :class="{ on: focus?.alarm === a.key }">
              <button type="button" class="alarm-btn" :data-alarm="a.key" @click="locate(a)">
                <span class="row start"><PriorityBadge :priority="a.priority" /><AlarmState :active="a.active" :acknowledged="a.acknowledged" /></span>
                <span class="what">{{ where(target(a), a) }}</span>
                <span class="meta">{{ t('kind.' + a.kind) }} · {{ dataName(a.point.name, locale) }} · {{ siteDateTime(a.detected_at, locale) }}</span>
              </button>
            </li>
          </ul>
          <p v-else class="panel-body meta">{{ t('overview.noAlarms') }}</p>
          <p v-if="activeAlarms.length" class="meta foot">{{ t('overview.clickToLocate') }}</p>
        </section>
      </aside>

      <div v-if="!twinFailed && !hidePanels && !v3" class="glass legend" data-v2-legend>
        <template v-if="!v3"><span v-for="system in ['steam', 'air', 'water'].filter(s => flowingSystems.includes(s))" :key="system">
          <i :class="'sys-' + system" />{{ t('overview.flow.' + system) }}</span></template>
        <span v-if="inferredSystems.length" data-v2-legend-inferred>{{ t('overview.flow.inferred', { list: inferredSystems.map(s => t('overview.flow.name.' + s)).join('、') }) }}</span>
        <span v-if="hotWaterFlowing" data-v2-legend-inferred>{{ t('overview.flow.hotwater') }}<template v-if="hotWaterStale">{{ t('overview.flow.lastValid') }}</template></span>
        <span>{{ t('overview.flow.alarms') }}</span>
        <span class="ref">{{ v3 ? t('plant.v3.note.' + v3) : t('plant.twin.note') }}</span>
      </div>
    </template>
  </div>
</template>

<style scoped>
.overview { position: relative; margin: -20px -24px -40px; height: calc(100vh - var(--header-h)); overflow: hidden; background: var(--stage-bg); }
.stage { position: absolute; inset: 0; }
.glass { position: absolute; z-index: 2; background: var(--overlay); border: 1px solid var(--line); border-radius: var(--radius); backdrop-filter: blur(6px); }
.glass .panel-head { padding: 8px 14px; }
.glass .panel-head h2 { font-size: var(--fs-h3); }
.empty { left: 16px; top: 16px; padding: 12px 16px; margin: 0; color: var(--alarm-medium); }
.left { position: absolute; z-index: 2; left: 16px; top: 16px; bottom: 16px; width: 340px; display: flex; flex-direction: column; gap: 12px; pointer-events: none; }
.left > .glass { position: relative; pointer-events: auto; }
.status-panel { padding: 10px 14px; display: grid; gap: 4px; flex: none; }
.status-panel p { margin: 0; }
.status-panel .line { display: flex; align-items: center; gap: 8px; font-size: var(--fs-h3); font-weight: 600; }
.status-panel.alert .line { color: var(--alarm-high); }
.status-panel .line:has(.medium) { color: var(--alarm-medium); }
.status-panel .line:has(.low) { color: var(--alarm-low); }
.sq { width: 12px; height: 12px; border-radius: var(--radius-sm); flex: none; background: currentColor; }
.context { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 8px; }
.synthetic { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.warn { color: var(--alarm-medium); }
.kpis { min-height: 0; overflow-y: auto; padding: 4px 0; }
.kpi { display: grid; gap: 4px; padding: 8px 14px; border-bottom: 1px solid var(--line); color: var(--text); text-decoration: none; }
.kpi:hover { background: var(--surface-2); }
.kpi-head { display: flex; justify-content: space-between; gap: 8px; min-width: 0; color: var(--text-2); font-size: var(--fs-meta); }
.kpi-head .name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lim { font-size: var(--fs-caption); white-space: nowrap; }
.lim.stale { color: var(--stale); border: 1px dashed var(--line-strong); border-radius: var(--radius-sm); padding: 0 6px; }
.kpi-value { display: flex; align-items: baseline; gap: 6px; min-width: 0; }
.big { font-size: var(--fs-value); font-weight: 500; }
.unit { color: var(--text-2); font-size: var(--fs-meta); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; min-width: 0; }
.spark { flex: none; align-self: center; }
.spark polyline { fill: none; stroke: var(--text-2); stroke-width: 1.5; }
.range { position: relative; height: 6px; background: var(--surface-3); border-radius: var(--radius-sm); }
.range i { position: absolute; top: 0; bottom: 0; }
.range .band { background: var(--line-strong); border-radius: var(--radius-sm); }
.range .limit { width: 2px; top: -3px; bottom: -3px; background: var(--muted); }
.range .mark { width: 3px; top: -4px; bottom: -4px; background: var(--text); border-radius: var(--radius-sm); transform: translateX(-1px); }
.high { color: var(--alarm-high); } .medium { color: var(--alarm-medium); } .low { color: var(--alarm-low); }
/* Hollow tick: the value at which the alarm was raised (the solid tick is the current reading). */
.range .trig { width: 7px; top: -4px; bottom: -4px; border: 1.5px solid currentColor; border-radius: var(--radius-sm); transform: translateX(-3.5px); box-sizing: border-box; }
.range .mark.high { background: var(--alarm-high); } .range .mark.medium { background: var(--alarm-medium); } .range .mark.low { background: var(--alarm-low); }
.spark polyline.high { stroke: var(--alarm-high); } .spark polyline.medium { stroke: var(--alarm-medium); } .spark polyline.low { stroke: var(--alarm-low); }
.foot { margin: 0; padding: 6px 14px; font-size: var(--fs-caption); }
.big.dim { opacity: .55; }
.kpi-pair { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; padding: 6px 14px 8px; border-top: 1px solid var(--line); }
.kpi-pair small { display: block; color: var(--text-2); font-size: var(--fs-caption); }
.kpi-pair b { font-weight: 500; }
.tools { left: 50%; top: 16px; transform: translateX(-50%); display: flex; gap: 4px; padding: 4px; }
.notes { display: grid; gap: 4px; } .notes p { margin: 0; }
.tools .chip, .stage :deep(.chip) { border: 1px solid currentColor; text-decoration: none; font-weight: 600; }
.right { position: absolute; z-index: 2; right: 16px; top: 16px; bottom: 16px; width: 320px; display: grid; grid-template-rows: auto auto minmax(0, 1fr); gap: 12px; pointer-events: none; }
.right > * { position: relative; pointer-events: auto; }
.boilers, .alarm-list, .mini { list-style: none; margin: 0; padding: 0; }
.boilers li { border-top: 1px solid var(--line); }
.boilers li.high { box-shadow: inset 3px 0 0 var(--alarm-high); }
.boilers li.medium { box-shadow: inset 3px 0 0 var(--alarm-medium); }
.boilers li.low { box-shadow: inset 3px 0 0 var(--alarm-low); }
.boiler, .alarm-btn { width: 100%; display: grid; gap: 3px; padding: 8px 14px; background: none; border: 0; color: var(--text); text-align: left; cursor: pointer; }
.boiler:hover, .alarm-btn:hover { background: var(--surface-2); }
.row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.row.start { justify-content: flex-start; }
.state { font-size: var(--fs-meta); color: var(--text-2); }
.state.none { color: var(--stale); }
.figs { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }
.figs small { display: block; color: var(--text-2); font-size: var(--fs-caption); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.alarms-panel { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; min-height: 0; align-self: start; max-height: 100%; }
.alarm-list { overflow-y: auto; min-height: 0; }
.alarm-list li { border-top: 1px solid var(--line); content-visibility: auto; contain-intrinsic-size: auto 72px; }
.alarm-list li.on { box-shadow: inset 3px 0 0 var(--accent); background: var(--surface-2); }
.what { font-weight: 600; }
.legend { left: 352px; right: 332px; bottom: 16px; display: flex; flex-wrap: wrap; gap: 4px 16px; align-items: center; padding: 6px 12px; font-size: var(--fs-caption); color: var(--text-2); }
.legend i { display: inline-block; width: 18px; height: 4px; border-radius: var(--radius-sm); vertical-align: middle; margin-right: 6px; }
.legend .off { opacity: .6; }
.legend .ref { flex-basis: 100%; }
.sys-steam { background: var(--text-strong); } .sys-air { background: var(--media-air); } .sys-water { background: var(--media-water); }
.sys-supply { background: var(--media-supply); } .sys-return { background: var(--media-return); }
.x { position: absolute; top: 6px; right: 6px; background: none; border: 0; color: var(--text-2); font-size: var(--fs-lead); line-height: 1; cursor: pointer; padding: 4px 8px; }
.stage :deep(.bubble) { padding-right: 34px; width: 320px; }
.actions { display: flex; flex-wrap: wrap; gap: 6px; }
.mini li { display: flex; justify-content: space-between; gap: 8px; font-size: var(--fs-meta); padding: 2px 0; }
.failed3d { position: absolute; inset: 0; display: grid; place-items: center; margin: 0; padding: 24px; color: var(--alarm-medium); text-align: center; }
/* ---- Data-wall panels (2026-12-09) ---- */
.scr { background: var(--wall-panel); border: 1px solid rgb(var(--wall-rgb) / .3); border-radius: var(--radius-sm);
  box-shadow: inset 0 0 24px rgb(var(--wall-rgb) / .08), 0 6px 20px var(--overlay-weak); }
.scr::before, .scr::after { content: ''; position: absolute; width: 12px; height: 12px; pointer-events: none; border-color: var(--wall-blue); border-style: solid; }
.scr::before { left: -1px; top: -1px; border-width: 2px 0 0 2px; }
.scr::after { right: -1px; bottom: -1px; border-width: 0 2px 2px 0; }
.phead { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 12px 6px; border-bottom: 1px solid rgb(var(--wall-rgb) / .3);
  background: linear-gradient(90deg, rgb(var(--wall-rgb) / .3), rgb(var(--wall-rgb) / 0) 75%); }
.phead h2 { margin: 0; display: flex; align-items: center; gap: 8px; font-size: var(--fs-h3); font-weight: 600; letter-spacing: .08em; color: var(--wall-title); }
.phead h2::before { content: ''; width: 4px; height: 14px; border-radius: var(--radius-sm); background: var(--wall-blue); box-shadow: 0 0 8px var(--wall-blue); }
.phead a { font-size: var(--fs-caption); color: var(--wall-blue); }
.glow { color: var(--wall-value); text-shadow: 0 0 10px rgb(var(--wall-rgb) / .45); }
.glow.high { color: var(--alarm-high); text-shadow: none; } .glow.medium { color: var(--alarm-medium); text-shadow: none; } .glow.low { color: var(--alarm-low); text-shadow: none; }
.status-panel { padding: 0 0 8px; }
.status-panel > p { padding: 0 12px; }
.status-panel .line { padding-top: 8px; font-size: var(--fs-body); }
.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; padding: 4px 12px; }
.tile { display: grid; justify-items: center; gap: 2px; padding: 6px 2px; border-radius: var(--radius-sm); background: rgb(var(--wall-rgb) / .12); border: 1px solid rgb(var(--wall-rgb) / .18); text-align: center; }
.tile b { font-size: var(--fs-lead); line-height: 1.1; } .tile b small { font-size: var(--fs-caption); color: var(--text-2); }
.tile > small { font-size: var(--fs-tiny); color: var(--wall-text); line-height: 1.25; }
.tile .ok { color: var(--ok); font-size: var(--fs-body); } .tile .warn { font-size: var(--fs-body); }
.kgrid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; padding: 8px 10px 10px; }
.kpis .kpi { display: grid; gap: 4px; padding: 8px; border: 1px solid rgb(var(--wall-rgb) / .18); border-bottom: 1px solid rgb(var(--wall-rgb) / .18); border-radius: var(--radius-sm); background: rgb(var(--wall-rgb) / .14); }
.kpis .kpi:hover { background: rgb(var(--wall-rgb) / .22); }
.kpis .kpi.high { border-color: var(--alarm-high); } .kpis .kpi.medium { border-color: var(--alarm-medium); } .kpis .kpi.low { border-color: var(--alarm-low); }
.kpis .kpi-head .name { white-space: normal; line-height: 1.3; min-height: 2.6em; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; color: var(--wall-text); font-size: var(--fs-caption); }
.kpi-body { display: flex; align-items: center; gap: 6px; min-width: 0; }
.ring { width: 38px; height: 38px; flex: none; transform: rotate(-90deg); }
.ring circle { fill: none; stroke-width: 5; }
.ring .track { stroke: rgb(var(--wall-rgb) / .15); }
.ring .fill { stroke: var(--wall-blue); stroke-linecap: round; filter: drop-shadow(0 0 3px var(--wall-blue)); }
.ring .fill.high { stroke: var(--alarm-high); } .ring .fill.medium { stroke: var(--alarm-medium); } .ring .fill.low { stroke: var(--alarm-low); }
.kpis .kpi-value { display: grid; gap: 0; min-width: 0; }
.kpis .big { font-size: var(--fs-value-sm); line-height: 1.1; }
.kpis .unit { font-size: var(--fs-tiny); color: var(--wall-text); }
.kpis .range { height: 4px; }
.kpis { flex: none; overflow: visible; padding: 0; }
.trend-panel { flex: 1 1 auto; min-height: 150px; display: grid; grid-template-rows: auto auto minmax(0, 1fr) auto; }
.tabs { display: flex; gap: 4px; padding: 6px 10px 0; overflow-x: auto; }
.tabs button { flex: none; max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 2px 8px; border-radius: var(--radius-sm); border: 1px solid rgb(var(--wall-rgb) / .25); background: transparent; color: var(--wall-text); font: inherit; font-size: var(--fs-tiny); cursor: pointer; }
.tabs button.on { background: rgb(var(--wall-rgb) / .22); border-color: var(--wall-blue); color: var(--text-strong); }
.chart { width: calc(100% - 20px); height: 100%; min-height: 70px; margin: 6px 10px 0; }
.cline { fill: none; stroke: var(--wall-blue); stroke-width: 1.6; vector-effect: non-scaling-stroke; filter: drop-shadow(0 0 3px rgb(var(--wall-rgb) / .6)); }
.cband { fill: var(--wall-fill); }
.axis { display: flex; justify-content: space-between; gap: 8px; margin: 0; padding: 2px 10px 8px; font-size: var(--fs-tiny); }
.empty-chart { padding: 10px 12px; margin: 0; }
.boilers-panel .boilers li { border-top: 1px solid rgb(var(--wall-rgb) / .14); }
.boilers-panel .boiler { gap: 6px; }
.pill { padding: 1px 8px; border-radius: var(--radius-pill); border: 1px solid currentColor; font-size: var(--fs-caption); }
.pill.ok { color: var(--ok); }
.fire-row { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 8px; }
.fire-row small { color: var(--wall-text); font-size: var(--fs-tiny); }
.fire-row b { font-size: var(--fs-meta); color: var(--tour); }
.bar { position: relative; height: 6px; border-radius: var(--radius-sm); background: rgb(var(--wall-rgb) / .14); overflow: hidden; }
.bar i { position: absolute; left: 0; top: 0; bottom: 0; border-radius: var(--radius-sm); background: linear-gradient(90deg, var(--fire-from), var(--fire-to)); }
.flows { list-style: none; margin: 0; padding: 6px 12px 8px; display: grid; gap: 7px; }
.flows li { display: grid; grid-template-columns: auto 64px 1fr auto; align-items: center; gap: 8px; font-size: var(--fs-caption); }
.flows .dot { width: 8px; height: 8px; border-radius: 50%; box-shadow: 0 0 6px currentColor; }
.flows .fname { color: var(--wall-title); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.flows .bar i { opacity: .9; }
.flows .tag { font-size: var(--fs-tiny); padding: 0 6px; border-radius: var(--radius-sm); color: var(--ok); border: 1px solid color-mix(in srgb, var(--ok) 50%, transparent); }
.flows .tag.inf { color: var(--wall-text); border: 1px dashed color-mix(in srgb, var(--wall-text) 60%, transparent); }
.acounts { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; padding: 8px 12px; }
.acount { position: relative; display: grid; grid-template-columns: 1fr auto; align-items: end; gap: 2px 6px; padding: 6px 8px; border-radius: var(--radius-sm); background: rgb(var(--wall-rgb) / .1); border: 1px solid rgb(var(--wall-rgb) / .16); overflow: hidden; }
.acount b { font-size: var(--fs-value-sm); line-height: 1; } .acount small { grid-column: 1; font-size: var(--fs-tiny); color: var(--wall-text); }
.acount .abar { grid-row: 1 / 3; grid-column: 2; position: relative; width: 6px; height: 34px; border-radius: var(--radius-sm); background: var(--hairline-weak); }
.acount .abar i { position: absolute; left: 0; right: 0; bottom: 0; border-radius: var(--radius-sm); background: currentColor; }
.acount.high { color: var(--alarm-high); } .acount.medium { color: var(--alarm-medium); } .acount.low { color: var(--alarm-low); }
.acount b, .acount small { color: inherit; } .acount small { opacity: .85; }
/* Narrow or short screens: 3D on top, panels stacked below in normal flow. */
@media (max-width: 1100px), (max-height: 699px) {
  .overview { margin: 0; height: auto; overflow: visible; background: none; display: grid; gap: 12px; }
  .stage { position: relative; height: 440px; border-radius: var(--radius); overflow: hidden; }
  .left { position: relative; inset: auto; width: auto; order: -1; }
  .glass, .right, .tools { position: relative; inset: auto; left: auto; right: auto; top: auto; bottom: auto; transform: none; width: auto; max-height: none; }
  .right { display: grid; gap: 12px; }
  .alarm-list { max-height: 360px; }
}
</style>
