<script setup lang="ts">
// L2 equipment view: one asset at a time with all its points, their freshness and quality, and its alarms.
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { route, go, href } from '../router'
import { state, openAssistant, dataName } from '../state'
import { useScreen } from '../screen'
import { siteDateTime, value as fmt, unit } from '../format'
import Freshness from '../components/Freshness.vue'
import PriorityBadge from '../components/PriorityBadge.vue'
import AlarmState from '../components/AlarmState.vue'
import PlantModel3D from '../components/PlantModel3D.vue'
import HeatLossPanel from '../components/HeatLossPanel.vue'
import Explain from '../components/Explain.vue'
import { sceneCount } from '../plant-scenes'

type Alarm = { key: string; priority: 'high' | 'medium' | 'low'; active: boolean; acknowledged: boolean | null; kind: string; detected_at: string | null; asset: { key: string }; point: { name: string } }
type Indicator = { key: string; missing: string[]; summary?: { mean: number; min: number; max: number; samples: number } | null; reference_p5_p95?: [number, number] | null }
const INDICATOR_UNITS: Record<string, string> = { excess_air: '%', o2_imbalance: '% O₂', spray_ratio: '%', mass_balance: '%', thermal_output: 'MW',
  condensing_share: '%', low_load_share: '%', water_delta_t: 'K', flue_gas_loss: '%', combustion_efficiency: '%' }
const { t, locale } = useI18n()
const { screen, failed } = useScreen()
const alarms = ref<Alarm[]>([])
const asset = ref(route.value.params.get('asset') || '')
const assets = computed(() => screen.value?.assets ?? [])
const current = computed(() => assets.value.find(a => a.key === asset.value) ?? assets.value[0] ?? null)
const points = computed(() => (screen.value?.points ?? []).filter(p => p.asset_key === current.value?.key))
const boilerAssets = computed(() => assets.value.filter(a => /boiler|котел|котёл|锅炉/i.test(a.kind + ' ' + a.name)))
const boilerIndex = computed(() => { const i = boilerAssets.value.findIndex(a => a.key === current.value?.key); return i < 0 ? null : i })
const assetAlarms = computed(() => alarms.value.filter(a => a.asset.key === current.value?.key))
// Efficiency and combustion indicators of the selected asset; inputs it lacks are listed instead of a number.
const indicatorData = ref<{ assets: { key: string; indicators: Indicator[] }[] } | null>(null), indicatorsFailed = ref(false)
const indicators = computed(() => indicatorData.value?.assets.find(a => a.key === current.value?.key)?.indicators ?? [])
const computedIndicators = computed(() => indicators.value.filter(row => !row.missing.length && row.summary))
const pendingIndicators = computed(() => indicators.value.filter(row => row.missing.length))
const roles = (list: string[]) => list.map(role => t('indicators.roles.' + role)).join(locale.value === 'zh' ? '、' : ', ')
async function loadIndicators() {
  if (!state.source) return
  try {
    indicatorData.value = await request('industrial/indicators/?' + new URLSearchParams({ source: state.source, hours: '24' }))
    indicatorsFailed.value = false
  } catch { indicatorsFailed.value = true }
}

watch(asset, value => go('assets', { asset: value }))
watch(() => state.source, () => { indicatorData.value = null; void loadIndicators() })
onMounted(() => { void loadIndicators() })
onMounted(async () => {
  try {
    const data = await request<{ alarms: Alarm[] }>('alerts/unified/?' + new URLSearchParams({ source: state.source, state: 'active', limit: '100' }))
    alarms.value = data.alarms
  } catch { alarms.value = [] }
})
</script>

<template>
  <div class="assets">
    <header class="page-head">
      <h1>{{ t('assets.title') }}</h1>
      <p v-if="screen?.source" class="meta">{{ dataName(screen.source.name, locale) }} · {{ t('header.nature.' + screen.source.nature) }}</p>
    </header>
    <p v-if="failed" class="meta warn" role="status">{{ t('overview.loadFailed') }}</p>
    <p v-if="screen && !assets.length" class="meta">{{ t('assets.empty') }}</p>

    <div v-if="assets.length > 1" class="chooser" role="tablist" :aria-label="t('assets.title')">
      <button v-for="a in assets" :key="a.key" type="button" role="tab" :aria-selected="a.key === current?.key" class="btn" :class="{ on: a.key === current?.key }" @click="asset = a.key">{{ dataName(a.name, locale) }}</button>
    </div>

    <div v-if="current" class="grid">
      <section class="panel">
        <div class="panel-head">
          <h2>{{ dataName(current.name, locale) }} <span class="meta">· {{ t('assets.pointsCount', { n: points.length }, points.length) }}</span></h2>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr>
              <th scope="col">{{ t('assets.columns.point') }}</th><th scope="col">{{ t('assets.columns.value') }}</th>
              <th scope="col">{{ t('assets.columns.quality') }}</th><th scope="col">{{ t('assets.columns.freshness') }}</th>
              <th scope="col">{{ t('assets.columns.time') }}</th><th scope="col"><span class="sr-only">{{ t('assets.openTrend') }}</span></th>
            </tr></thead>
            <tbody>
              <tr v-for="p in points" :key="p.key">
                <th scope="row">{{ dataName(p.name, locale) }}</th>
                <td class="num">{{ p.latest_observation ? fmt(p.latest_observation.value, locale, 3) : '—' }} <span class="meta">{{ unit(p.unit) || t('overview.unitUnknown') }}</span></td>
                <td :class="{ bad: p.latest_observation && p.latest_observation.quality !== 'good' }">{{ p.latest_observation ? t('overview.quality.' + p.latest_observation.quality) : '—' }}</td>
                <td><Freshness :status="p.freshness?.status" /></td>
                <td class="num meta">#{{ p.latest_observation?.sample_index ?? '—' }}</td>
                <td><a :href="href('trends', { point: p.key })">{{ t('assets.openTrend') }}</a></td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="screen?.points_truncated" class="panel-body meta">{{ t('assets.truncated') }}</p>
      </section>

      <section class="panel">
        <div class="panel-head"><h2>{{ t('assets.alarms') }}</h2></div>
        <ul v-if="assetAlarms.length" class="alarm-list">
          <li v-for="a in assetAlarms" :key="a.key">
            <a :href="href('alarms', { alarm: a.key })" class="alarm-link">
              <span class="row"><PriorityBadge :priority="a.priority" /><AlarmState :active="a.active" :acknowledged="a.acknowledged" /></span>
              <span>{{ t('kind.' + a.kind) }} · {{ dataName(a.point.name, locale) }}</span>
              <span class="meta">{{ siteDateTime(a.detected_at, locale) }}</span>
            </a>
            <button type="button" class="btn ghost ask" @click="openAssistant(a.key)">{{ t('alarms.detail.askAssistant') }}</button>
          </li>
        </ul>
        <p v-else class="panel-body meta">{{ t('assets.noAlarms') }}</p>
      </section>
    </div>
    <section v-if="current" class="panel indicators" aria-labelledby="v2-indicators">
      <div class="panel-head"><h2 id="v2-indicators">{{ t('indicators.title') }}</h2></div>
      <div class="panel-body">
        <p v-if="!indicatorData && !indicatorsFailed" class="meta">{{ t('indicators.loading') }}</p>
        <p v-else-if="indicatorsFailed" class="meta warn">{{ t('overview.loadFailed') }}</p>
        <template v-else>
          <p v-if="!computedIndicators.length" class="meta">{{ t('indicators.none') }}</p>
          <div v-else class="cards">
            <article v-for="row in computedIndicators" :key="row.key" class="card">
              <h3>{{ t('indicators.names.' + row.key) }}</h3>
              <p class="big num">{{ fmt(row.summary!.mean, locale, 2) }} <span class="meta">{{ INDICATOR_UNITS[row.key] ?? '' }}</span></p>
              <dl>
                <div><dt>{{ t('indicators.range') }}</dt><dd class="num">{{ fmt(row.summary!.min, locale, 2) }} – {{ fmt(row.summary!.max, locale, 2) }}</dd></div>
                <div v-if="row.reference_p5_p95"><dt>{{ t('indicators.reference') }}</dt><dd class="num">{{ fmt(row.reference_p5_p95[0], locale, 2) }} – {{ fmt(row.reference_p5_p95[1], locale, 2) }}</dd></div>
              </dl>
              <Explain><p>{{ t('indicators.notes.' + row.key) }}</p></Explain>
            </article>
          </div>
          <details v-if="pendingIndicators.length">
            <summary>{{ t('indicators.notComputed', { n: pendingIndicators.length }) }}</summary>
            <ul class="pending"><li v-for="row in pendingIndicators" :key="row.key"><b>{{ t('indicators.names.' + row.key) }}</b> · {{ t('indicators.missing', { roles: roles(row.missing) }) }}</li></ul>
          </details>
          <Explain><p>{{ t('indicators.scope') }}</p></Explain>
        </template>
      </div>
    </section>
    <!-- Efficiency by the heat-loss method, moved here from Optimization & control (2026-11-25): it describes one
         boiler from its own flue-gas readings, which belongs with that boiler's points and indicators. -->
    <HeatLossPanel />
    <PlantModel3D v-if="screen" :key="sceneCount(boilerAssets.length)" :count="sceneCount(boilerAssets.length)" :focus="boilerIndex" />
  </div>
</template>

<style scoped>
.assets { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; max-width: 1500px; }
.page-head { display: grid; gap: 4px; }
.warn { color: var(--alarm-medium); }
.chooser { display: flex; flex-wrap: wrap; gap: 8px; }
.chooser .on { border-color: var(--accent); background: var(--accent-soft); }
.grid { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 16px; align-items: start; }
.table-wrap { overflow-x: auto; position: relative; } /* keeps visually hidden header text inside the scroll area */
table { width: 100%; border-collapse: collapse; min-width: 560px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
.bad { color: var(--alarm-medium); }
.alarm-list { list-style: none; margin: 0; padding: 0; }
.alarm-list li { display: flex; align-items: center; gap: 8px; border-bottom: 1px solid var(--line); padding: 10px 12px 10px 16px; }
.alarm-link { flex: 1; display: grid; gap: 4px; text-decoration: none; color: var(--text); min-width: 0; }
.alarm-link .row { display: flex; gap: 8px; flex-wrap: wrap; }
.ask { font-size: var(--fs-meta); }
.indicators .panel-body { display: grid; gap: 12px; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; }
.card { background: var(--surface-2); border-radius: var(--radius); padding: 10px 12px; display: grid; gap: 6px; align-content: start; min-width: 0; }
.card h3 { margin: 0; font-size: var(--fs-body); }
.card .big { margin: 0; font-size: var(--fs-value-sm); font-weight: 600; }
.card dl { display: grid; gap: 4px; margin: 0; }
.card dl div { display: flex; justify-content: space-between; gap: 8px; }
.card dt { color: var(--muted); font-size: var(--fs-caption); }
.card dd { margin: 0; }
.pending { margin: 6px 0 0; padding-left: 20px; font-size: var(--fs-meta); color: var(--text-2); }
@media (max-width: 1100px) { .grid { grid-template-columns: minmax(0, 1fr); } }
</style>
