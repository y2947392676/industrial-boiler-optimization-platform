<script setup lang="ts">
import { chartColor } from '../chart-colors'
// One alarm list (rule warnings and forecast deviations), ordered by handling priority, with a detail panel.
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Explain from '../components/Explain.vue'
import Icon from '../../components/AppIcon.vue'
import { request } from '../../workbench'
import { route, go } from '../router'
import { state, canAsk, openAssistant, dataName } from '../state'
import { siteDateTime, duration, value as fmt, unit } from '../format'
import PriorityBadge from '../components/PriorityBadge.vue'
import AlarmState from '../components/AlarmState.vue'

import RootCausePanel from '../components/RootCausePanel.vue'
import ShiftSummary from '../components/ShiftSummary.vue'
const TrendChart = defineAsyncComponent(() => import('../../components/TrendChart.vue'))
type Alarm = {
  key: string; id: number; type: 'rule' | 'forecast'; kind: string; name: string | null; priority: 'high' | 'medium' | 'low'
  active: boolean; acknowledged: boolean | null; revision: number | null; detected_at: string | null; recovered_at: string | null
  trigger: { sample_index: number | null; value: number | null }
  source: { key: string; name: string; nature: string; synthetic_faults: boolean }; asset: { name: string }; point: { key: string; name: string; unit: string }
  shelved_until?: string | null; partner?: { key: string; name: string } | null
}
// Calibrated signal-pattern checks; their evidence carries a detector statistic instead of a set threshold.
const DETECTORS = ['frozen', 'volatility', 'jump', 'pair']
const SHELVE_HOURS = [1, 4, 8, 24, 72]

const { t, locale } = useI18n()
const alarms = ref<Alarm[]>([]), total = ref(0), hasMore = ref(false), failed = ref(false), loading = ref(false)
const stateFilter = ref(route.value.params.get('state') || 'all')
const typeFilter = ref(route.value.params.get('type') || 'all')
const sourceFilter = ref(route.value.params.get('source') ?? state.source)
const selectedKey = ref(route.value.params.get('alarm') || '')
const selected = computed(() => alarms.value.find(alarm => alarm.key === selectedKey.value) ?? detailFallback.value)
const detailFallback = ref<Alarm | null>(null)
const detail = ref<Record<string, any> | null>(null), evidence = ref<{ values: (number | null)[]; x: number[]; trigger: number | null } | null>(null)
const ackError = ref(false), acking = ref(false)
const current = ref<number | null>(null)
const quality = ref<Record<string, any> | null>(null)
const shelveHours = ref(8), shelveReason = ref(''), shelving = ref(false), shelveError = ref(false)
let timer: ReturnType<typeof setInterval> | undefined

async function loadQuality() {
  try { quality.value = await request('alerts/kpi/?' + new URLSearchParams({ hours: '24', ...(sourceFilter.value ? { source: sourceFilter.value } : {}) })) }
  catch { quality.value = null }
}

function params(offset = 0) {
  return new URLSearchParams({ state: stateFilter.value, type: typeFilter.value, limit: '50', offset: String(offset), ...(sourceFilter.value ? { source: sourceFilter.value } : {}) })
}
async function load(append = false) {
  loading.value = true
  try {
    const data = await request<{ alarms: Alarm[]; total: number; has_more: boolean }>('alerts/unified/?' + params(append ? alarms.value.length : 0))
    alarms.value = append ? [...alarms.value, ...data.alarms] : data.alarms
    total.value = data.total; hasMore.value = data.has_more; failed.value = false
  } catch { failed.value = true } finally { loading.value = false }
}
function syncUrl() {
  go('alarms', { state: stateFilter.value === 'all' ? '' : stateFilter.value, type: typeFilter.value === 'all' ? '' : typeFilter.value,
    source: sourceFilter.value === state.source ? '' : sourceFilter.value, alarm: selectedKey.value })
}
watch([stateFilter, typeFilter, sourceFilter], () => { syncUrl(); void load(); void loadQuality() })

async function open(alarm: Alarm | null, key = alarm?.key ?? '') {
  selectedKey.value = key; syncUrl()
  detail.value = null; evidence.value = null; ackError.value = false; current.value = null
  if (!key) return
  const [type, id] = key.split(':')
  try {
    detail.value = await request(type === 'rule' ? `alerts/episodes/${id}/` : `forecasting/episodes/${id}/`)
    if (!alarm) detailFallback.value = fromDetail(type as 'rule' | 'forecast', detail.value!)
    void loadCurrent(selected.value!)
    await loadEvidence(selected.value!)
  } catch { detail.value = { failed: true } }
}
function fromDetail(type: 'rule' | 'forecast', d: Record<string, any>): Alarm {
  return { key: `${type}:${d.id}`, id: d.id, type, kind: type === 'rule' ? d.kind : 'forecast_deviation', name: d.rule_name ?? null,
    priority: type === 'rule' ? (d.severity === 'critical' ? 'high' : 'medium') : 'low', active: d.condition_active,
    acknowledged: type === 'rule' ? d.acknowledged : null, revision: d.revision ?? null, detected_at: d.detected_at, recovered_at: d.recovered_at,
    trigger: { sample_index: d.trigger_position?.sample_index ?? d.trigger_run?.data_position?.sample_index ?? null, value: d.trigger_value ?? null },
    source: { key: d.source_key, name: d.source_name, nature: d.source_nature, synthetic_faults: false }, asset: { name: d.asset_name },
    point: { key: d.point_key, name: d.point_name, unit: d.unit } }
}
async function loadEvidence(alarm: Alarm) {
  const index = alarm.trigger.sample_index
  if (index === null || index === undefined) return
  const offset = Math.max(0, index - 40)
  const data = await request<{ observations: { value: number | null; sample_index: number | null }[] }>(
    'industrial/observations/?' + new URLSearchParams({ source: alarm.source.key, point: alarm.point.key, offset: String(offset), limit: '80' }))
  evidence.value = { values: data.observations.map(row => row.value), x: data.observations.map((row, i) => row.sample_index ?? offset + i), trigger: index }
}
/** Latest reading of the alarm's point, shown beside the trigger value and the limit. */
async function loadCurrent(alarm: Alarm) {
  try {
    const body = await request<{ readings: { key: string; trend: (number | null)[] }[] }>(
      'forecasting/readings/?' + new URLSearchParams({ source: alarm.source.key, points: alarm.point.key }))
    const trend = body.readings.find(r => r.key === alarm.point.key)?.trend ?? []
    current.value = [...trend].reverse().find((v): v is number => typeof v === 'number') ?? null
  } catch { current.value = null }
}
async function acknowledge() {
  const alarm = selected.value
  if (!alarm || alarm.type !== 'rule' || detail.value?.revision === undefined) return
  acking.value = true; ackError.value = false
  try {
    await request(`alerts/episodes/${alarm.id}/actions/`, { action: 'acknowledge', expected_revision: detail.value.revision, note: '' })
    await load(); await open(alarms.value.find(item => item.key === alarm.key) ?? null, alarm.key)
  } catch { ackError.value = true } finally { acking.value = false }
}
async function shelve(action: 'shelve' | 'unshelve') {
  const alarm = selected.value
  if (!alarm || alarm.type !== 'rule' || detail.value?.revision === undefined) return
  shelving.value = true; shelveError.value = false
  try {
    await request(`alerts/episodes/${alarm.id}/actions/`, action === 'shelve'
      ? { action, expected_revision: detail.value.revision, hours: shelveHours.value, note: shelveReason.value.trim() }
      : { action, expected_revision: detail.value.revision, note: '' })
    shelveReason.value = ''
    await Promise.all([load(), loadQuality()]); await open(alarms.value.find(item => item.key === alarm.key) ?? null, alarm.key)
  } catch { shelveError.value = true } finally { shelving.value = false }
}
const triggerEvents = computed(() => {
  const ev = evidence.value
  if (!ev || ev.trigger === null) return []
  const position = ev.x.indexOf(ev.trigger)
  return position < 0 ? [] : [{ start: position, end: position, label: t('alarms.detail.triggerMarker'), color: chartColor.event }]
})

onMounted(() => {
  void load().then(() => { if (selectedKey.value) void open(alarms.value.find(a => a.key === selectedKey.value) ?? null, selectedKey.value) })
  void loadQuality()
  timer = setInterval(() => { if (!document.hidden) { void load(); void loadQuality() } }, 15000)
})
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="alarms" :class="{ 'has-detail': !!selectedKey, squeezed: state.assistantOpen }">
    <header class="page-head">
      <h1>{{ t('alarms.title') }}</h1>
      <p class="meta">{{ t('alarms.count', { n: total }) }} · {{ t('alarms.time') }}</p>
    </header>

    <div class="filters" role="group" :aria-label="t('alarms.title')">
      <label>{{ t('alarms.filters.state') }}
        <select v-model="stateFilter" class="field">
          <option value="all">{{ t('alarms.filters.all') }}</option>
          <option value="active_unacknowledged">{{ t('alarms.filters.unack') }}</option>
          <option value="active">{{ t('alarms.filters.active') }}</option>
          <option value="cleared">{{ t('alarms.filters.cleared') }}</option>
          <option value="shelved">{{ t('alarms.filters.shelved') }}</option>
        </select>
      </label>
      <label>{{ t('alarms.filters.type') }}
        <select v-model="typeFilter" class="field">
          <option value="all">{{ t('alarms.filters.all') }}</option>
          <option value="rule">{{ t('alarms.filters.rule') }}</option>
          <option value="forecast">{{ t('alarms.filters.forecast') }}</option>
        </select>
      </label>
      <label>{{ t('alarms.filters.source') }}
        <select v-model="sourceFilter" class="field">
          <option value="">{{ t('alarms.filters.allSources') }}</option>
          <option v-for="source in state.sources" :key="source.key" :value="source.key">{{ dataName(source.name, locale) }}</option>
        </select>
      </label>
    </div>

    <p v-if="failed" class="meta warn" role="status">{{ t('overview.loadFailed') }}</p>

    <div class="layout">
      <section class="panel list">
        <div class="table-wrap">
          <table>
            <thead><tr>
              <th scope="col">{{ t('alarms.columns.priority') }}</th><th scope="col">{{ t('alarms.columns.state') }}</th>
              <th scope="col">{{ t('alarms.columns.where') }}</th><th scope="col">{{ t('alarms.columns.type') }}</th>
              <th scope="col">{{ t('alarms.columns.detected') }}</th><th scope="col">{{ t('alarms.columns.duration') }}</th>
            </tr></thead>
            <tbody>
              <tr v-for="alarm in alarms" :key="alarm.key" :class="{ current: alarm.key === selectedKey, unack: alarm.acknowledged === false && alarm.active }">
                <td class="c-pri"><PriorityBadge :priority="alarm.priority" /></td>
                <td class="c-state"><AlarmState :active="alarm.active" :acknowledged="alarm.acknowledged" /><span v-if="alarm.shelved_until" class="tag">{{ t('alarms.filters.shelved') }}</span></td>
                <td class="c-what"><button type="button" class="link" :aria-current="alarm.key === selectedKey ? 'true' : undefined" @click="open(alarm)">
                  <b>{{ t('kind.' + alarm.kind) }} · {{ dataName(alarm.point.name, locale) }}</b><span class="meta">{{ dataName(alarm.asset.name, locale) }} · #{{ alarm.id }}</span>
                </button></td>
                <td class="meta c-type">{{ t('alarmType.' + alarm.type) }}<template v-if="alarm.source.synthetic_faults"> · {{ t('alarmType.synthetic') }}</template></td>
                <td class="meta num c-time">{{ siteDateTime(alarm.detected_at, locale) }}</td>
                <td class="meta c-dur">{{ duration(alarm.detected_at, alarm.active ? null : alarm.recovered_at, t) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="!alarms.length && !loading" class="panel-body meta">{{ t('alarms.empty') }}</p>
        <div v-if="hasMore" class="panel-body"><button type="button" class="btn" :disabled="loading" @click="load(true)">{{ t('alarms.more') }}</button></div>
      </section>

      <aside v-if="selectedKey" class="panel detail" aria-labelledby="v2-alarm-detail">
        <div class="panel-head">
          <h2 id="v2-alarm-detail">{{ t('alarms.detail.title') }}</h2>
          <button type="button" class="btn ghost" :aria-label="t('alarms.detail.close')" @click="open(null, '')"><Icon name="close" :size="18" /></button>
        </div>
        <div v-if="!selected || !detail" class="panel-body meta">{{ t('alarms.detail.loading') }}</div>
        <div v-else class="panel-body facts">
          <div class="row"><PriorityBadge :priority="selected.priority" /><AlarmState :active="selected.active" :acknowledged="selected.acknowledged" /></div>
          <h3>{{ t('kind.' + selected.kind) }} · {{ dataName(selected.point.name, locale) }}</h3>
          <p class="meta">{{ dataName(selected.asset.name, locale) }} · {{ dataName(selected.source.name, locale) }} · {{ t('header.nature.' + selected.source.nature) }}</p>
          <div class="act" data-alarm-actions>
          <div class="buttons">
            <button v-if="selected.type === 'rule' && canAsk && selected.acknowledged === false" type="button" class="btn primary" :disabled="acking" @click="acknowledge">
              <Icon name="check" :size="18" />{{ t('alarms.detail.acknowledge') }}</button>
            <button type="button" class="btn" @click="openAssistant(selected.key)"><Icon name="robot" :size="18" />{{ t('alarms.detail.askAssistant') }}</button>
          </div>
          <p v-if="selected.type === 'rule' && canAsk && selected.acknowledged === false" class="meta">{{ t('alarms.detail.ackNote') }}</p>
          <p v-if="ackError" class="meta warn" role="alert">{{ t('alarms.detail.ackFailed') }}</p>
          <details v-if="selected.type === 'rule' && canAsk && selected.active && !detail.shelved_until" class="shelve-box">
            <summary>{{ t('alarms.detail.shelve') }}</summary>
          <form class="shelve" @submit.prevent="shelve('shelve')">
            <label>{{ t('alarms.detail.shelveHours') }}
              <select v-model.number="shelveHours" class="field"><option v-for="h in SHELVE_HOURS" :key="h" :value="h">{{ t('alarms.detail.hours', { n: h }) }}</option></select>
            </label>
            <label>{{ t('alarms.detail.shelveReason') }}<input v-model="shelveReason" class="field" maxlength="200" required /></label>
            <button type="submit" class="btn" :disabled="shelving || !shelveReason.trim()">{{ t('alarms.detail.shelve') }}</button>
          </form>
            <p class="meta">{{ t('alarms.detail.shelveNote') }}</p>
          </details>
          <button v-if="selected.type === 'rule' && canAsk && detail.shelved_until" type="button" class="btn" :disabled="shelving" @click="shelve('unshelve')">{{ t('alarms.detail.unshelve') }}</button>
          <p v-if="shelveError" class="meta warn" role="alert">{{ t('alarms.detail.shelveFailed') }}</p>
          </div>
          <dl>
            <div><dt>{{ t('alarms.columns.detected') }}</dt><dd class="num">{{ siteDateTime(selected.detected_at, locale) }}</dd></div>
            <div><dt>{{ t('alarms.detail.trigger') }}</dt><dd class="num">#{{ selected.trigger.sample_index ?? '—' }}</dd></div>
            <div v-if="current !== null" data-alarm-current><dt>{{ t('alarms.detail.current') }}</dt><dd class="num">{{ fmt(current, locale, 3) }} {{ unit(selected.point.unit) }}</dd></div>
            <div v-if="selected.type === 'rule'"><dt>{{ t('alarms.detail.value') }}</dt><dd class="num">{{ fmt(selected.trigger.value, locale, 3) }} {{ unit(selected.point.unit) }}</dd></div>
            <div v-if="selected.type === 'rule' && typeof detail.rule_snapshot?.threshold === 'number'" data-alarm-limit><dt>{{ t('alarms.detail.limit') }}</dt><dd class="num">{{ fmt(detail.rule_snapshot.threshold, locale, 3) }} {{ unit(selected.point.unit) }}</dd></div>
            <template v-if="selected.type === 'forecast' && detail.trigger_run">
              <div><dt>{{ t('alarms.detail.actual') }}</dt><dd class="num">{{ fmt(detail.trigger_run.actual, locale, 3) }}</dd></div>
              <div><dt>{{ t('alarms.detail.predicted') }}</dt><dd class="num">{{ fmt(detail.trigger_run.predicted, locale, 3) }}</dd></div>
              <div><dt>{{ t('alarms.detail.residual') }}</dt><dd class="num">{{ fmt(detail.trigger_run.residual, locale, 3) }}</dd></div>
              <div><dt>{{ t('alarms.detail.threshold') }}</dt><dd class="num">{{ fmt(detail.trigger_run.threshold, locale, 3) }}</dd></div>
            </template>
          </dl>
          <template v-if="DETECTORS.includes(selected.kind) && detail.evidence">
            <dl>
              <div><dt>{{ t('alarms.detail.score') }}</dt><dd class="num">{{ fmt(detail.evidence.peak_score ?? detail.evidence.score, locale, 2) }}</dd></div>
              <div><dt>{{ t('alarms.detail.detectorThreshold') }}</dt><dd class="num">{{ fmt(detail.evidence.threshold, locale, 2) }}</dd></div>
              <div><dt>{{ t('alarms.detail.naturalMax') }}</dt><dd class="num">{{ fmt(detail.evidence.natural_max, locale, 2) }}</dd></div>
              <div v-if="detail.evidence.partner_name"><dt>{{ t('alarms.detail.partner') }}</dt><dd>{{ detail.evidence.partner_name }}</dd></div>
            </dl>
            <Explain><p>{{ t('alarms.detail.detectorNote') }}</p></Explain>
          </template>
          <Explain v-if="selected.type === 'forecast'"><p>{{ t('alarms.detail.forecastNote') }}</p></Explain>
          <p v-if="detail.shelved_until" class="meta note">{{ t('alarms.detail.shelvedUntil', { time: siteDateTime(detail.shelved_until, locale) }) }} · {{ detail.shelved_reason }}</p>

          <h3>{{ t('alarms.detail.evidence') }}</h3>
          <TrendChart v-if="evidence" :series="[{ name: dataName(selected.point.name, locale), values: evidence.values, color: chartColor.main }]" :x-values="evidence.x"
            :events="triggerEvents" :unit="unit(selected.point.unit)" :locale="locale" :height="200" :show-legend="false" :zoom="false" />

          <RootCausePanel v-if="selected.type === 'rule'" :episode-id="selected.id" />

          <template v-if="selected.type === 'rule'">
            <h3>{{ t('alarms.detail.actions') }}</h3>
            <ul v-if="detail.actions?.length" class="actions">
              <li v-for="item in detail.actions" :key="item.id"><span class="num">{{ siteDateTime(item.created_at, locale) }}</span> · {{ item.actor ?? '—' }} · {{ item.action }}<template v-if="item.note"> · {{ item.note }}</template></li>
            </ul>
            <p v-else class="meta">{{ t('alarms.detail.noActions') }}</p>
            <details v-if="detail.guidance">
              <summary>{{ t('alarms.detail.guidance') }}</summary>
              <ul><li v-for="text in [...detail.guidance.possible_causes, ...detail.guidance.checks]" :key="text">{{ text }}</li></ul>
            </details>
          </template>

        </div>
      </aside>
    </div>

    <ShiftSummary :source="sourceFilter" />

    <section v-if="quality" class="panel quality" aria-labelledby="v2-alarm-quality">
      <div class="panel-body">
        <h2 id="v2-alarm-quality" class="q-title">{{ t('alarms.quality.title') }}</h2>
        <dl class="q-grid">
          <div><dt>{{ t('alarms.quality.alarms') }}</dt><dd class="num">{{ quality.alarms }}</dd></div>
          <div :class="{ over: quality.average_per_10_minutes > quality.targets.acceptable_per_10_minutes }"><dt>{{ t('alarms.quality.average') }}</dt>
            <dd class="num">{{ fmt(quality.average_per_10_minutes, locale, 2) }} <span class="meta">{{ t('alarms.quality.target', { n: quality.targets.acceptable_per_10_minutes }) }}</span></dd></div>
          <div :class="{ over: quality.peak_per_10_minutes > quality.targets.flood_per_10_minutes }"><dt>{{ t('alarms.quality.peak') }}</dt><dd class="num">{{ quality.peak_per_10_minutes }}</dd></div>
          <div :class="{ over: quality.flood_periods > 0 }"><dt>{{ t('alarms.quality.flood') }}</dt><dd class="num">{{ quality.flood_periods }}</dd></div>
          <div :class="{ over: quality.standing > quality.targets.standing_alarms }"><dt>{{ t('alarms.quality.standing') }}</dt><dd class="num">{{ quality.standing }}</dd></div>
          <div :class="{ over: quality.chattering > 0 }"><dt>{{ t('alarms.quality.chattering') }}</dt><dd class="num">{{ quality.chattering }}</dd></div>
          <div><dt>{{ t('alarms.quality.shelved') }}</dt><dd class="num">{{ quality.shelved }}</dd></div>
        </dl>
        <details v-if="quality.bad_actors.length">
          <summary>{{ t('alarms.quality.badActors') }}</summary>
          <ol class="bad"><li v-for="row in quality.bad_actors" :key="row.key">{{ t('kind.' + row.kind) }} · {{ row.point }} · <span class="num">{{ row.alarms }}</span></li></ol>
        </details>
        <Explain><p>{{ t('alarms.quality.basis') }}</p></Explain>
      </div>
    </section>
  </div>
</template>

<style scoped>
.alarms { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; max-width: 1600px; }
.page-head { display: grid; gap: 4px; }
.filters { display: flex; flex-wrap: wrap; gap: 12px; }
.filters label { display: grid; grid-template-columns: minmax(0, auto); gap: 4px; font-size: var(--fs-meta); color: var(--text-2); min-width: 0; max-width: 100%; }
.filters select { max-width: 100%; text-overflow: ellipsis; } /* long source names must not widen the page */
.warn { color: var(--alarm-medium); }
.layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; align-items: start; }
.has-detail .layout { grid-template-columns: minmax(0, 1fr) minmax(360px, 480px); }
.table-wrap { overflow-x: auto; position: relative; } /* keeps visually hidden header text inside the scroll area */
table { width: 100%; border-collapse: collapse; min-width: 720px; }
th { text-align: left; font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); padding: 10px 12px; border-bottom: 1px solid var(--line); white-space: nowrap; }
td { padding: 8px 12px; border-bottom: 1px solid var(--line); vertical-align: middle; }
tr.unack td:first-child { box-shadow: inset 3px 0 0 var(--text); }
tr.current td { background: var(--surface-2); }
.link { display: grid; gap: 2px; text-align: left; background: none; border: 0; padding: 4px 0; cursor: pointer; color: var(--text); min-height: 36px; }
.link:hover b { text-decoration: underline; }
.detail { position: sticky; top: calc(var(--header-h) + 16px); max-height: calc(100vh - var(--header-h) - 32px); overflow: auto; }
.facts { display: grid; gap: 10px; }
.facts .row { display: flex; gap: 8px; flex-wrap: wrap; }
dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 0; }
dl div { background: var(--surface-2); border-radius: var(--radius); padding: 6px 10px; }
dt { font-size: var(--fs-caption); color: var(--muted); }
dd { margin: 0; }
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.actions { margin: 0; padding-left: 18px; font-size: var(--fs-meta); }
details summary { cursor: pointer; color: var(--text-2); font-size: var(--fs-meta); }
details ul { font-size: var(--fs-meta); color: var(--text-2); }
.buttons { display: flex; gap: 8px; flex-wrap: wrap; }
.quality .panel-body { display: grid; gap: 8px; }
.q-title { font-size: var(--fs-body); margin: 0; }
.q-grid { grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); }
.q-grid .over { box-shadow: inset 3px 0 0 var(--alarm-medium); }
.bad { margin: 6px 0 0; padding-left: 20px; font-size: var(--fs-meta); }
.tag { margin-left: 6px; font-size: var(--fs-caption); color: var(--text-2); border: 1px solid var(--line-strong); border-radius: var(--radius); padding: 0 4px; }
.shelve { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; }
.shelve label { display: grid; gap: 4px; font-size: var(--fs-meta); color: var(--text-2); min-width: 0; }
.shelve input { min-width: 0; width: 100%; }
.act { display: grid; gap: 8px; padding: 10px; border: 1px solid var(--line); border-radius: var(--radius); }
.shelve-box > summary { min-height: 32px; display: flex; align-items: center; }
.shelve-box .shelve { margin: 6px 0; }
/* Phones: one card per alarm instead of a table that scrolls sideways. */
@media (max-width: 700px) {
  table { min-width: 0; display: block; }
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  tbody { display: block; }
  tr { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 12px; padding: 10px 12px; border-bottom: 1px solid var(--line); }
  td { padding: 0; border: 0; min-width: 0; }
  tr.unack td:first-child { box-shadow: none; }
  tr.unack { box-shadow: inset 3px 0 0 var(--text); }
  tr.current { background: var(--surface-2); }
  .c-what { flex: 1 1 100%; }
  .c-what .link { width: 100%; }
}
@media (max-width: 1100px) {
  .has-detail .layout { grid-template-columns: minmax(0, 1fr); }
  .detail { position: static; max-height: none; order: -1; }
}
/* With the assistant drawer open there is no room for table and detail side by side: stack them. */
@media (max-width: 1799px) {
  .squeezed.has-detail .layout { grid-template-columns: minmax(0, 1fr); }
  .squeezed .detail { position: static; max-height: none; order: -1; }
}
</style>
