<script setup lang="ts">
import { chartColor } from '../chart-colors'
// Historical browsing for one point: measured values against the one-step forecast, plus an honest model card
// that compares the model with the persistence baseline on held-out test data.
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { dataName, state } from '../state'
import { route, go } from '../router'
import DemandForecastPanel from '../components/DemandForecastPanel.vue'
import Explain from '../components/Explain.vue'
import { useScreen } from '../screen'
import { siteDateTime, sourceTimeAxis, value as fmt, unit } from '../format'
import { errorText } from '../errors'

const TrendChart = defineAsyncComponent(() => import('../../components/TrendChart.vue'))
const { t, te, locale } = useI18n()
const { screen, failed, point, select, load } = useScreen()
if (route.value.params.get('point')) point.value = route.value.params.get('point')!
// Two views (2026-11-25): per-point trends with the model behind each forecast, and the station's 24-hour steam
// demand forecast (moved here from Optimization & control). The view is in the URL so it survives a reload.
const view = computed(() => route.value.params.get('view') === 'demand' ? 'demand' : 'points')
function setView(next: 'points' | 'demand') { go('trends', next === 'demand' ? { view: 'demand' } : point.value ? { point: point.value } : {}) }
watch(point, value => { if (value && view.value === 'points' && value !== route.value.params.get('point')) go('trends', { point: value }) })

const current = computed(() => screen.value?.points.find(p => p.key === point.value) ?? null)
const task = computed(() => screen.value?.tasks.find(item => item.point_key === point.value) ?? null)
const model = computed(() => task.value?.latest_model ?? null)
const metrics = computed(() => {
  const report = model.value?.report
  const mae = report?.test_metrics?.mae, base = report?.persistence_test_metrics?.mae
  if (typeof mae !== 'number' || typeof base !== 'number' || base <= 0) return null
  return { mae, base, samples: report?.test_metrics?.samples ?? 0, change: Math.round((mae - base) / base * 1000) / 10 }
})
// Measured share of test residuals inside the band, next to the nominal level; older models did not record it.
const coverage = computed(() => {
  const calibration = model.value?.report?.calibration
  const mean = calibration?.test_coverage?.mean, nominal = calibration?.quantile
  return typeof mean === 'number' && typeof nominal === 'number' ? `${fmt(mean * 100, locale.value, 1)}% / ${fmt(nominal * 100, locale.value, 1)}%` : null
})
// Other points of the same boiler that the selected model reads (names where the snapshot has them).
const inputs = computed(() => {
  const keys = model.value?.algorithm === 'ridge_exo' ? model.value?.report?.exogenous?.points ?? [] : []
  return keys.map(key => dataName(screen.value?.points.find(p => p.key === key)?.name, locale.value) || key).join(locale.value === 'zh' ? '、' : ', ')
})
const guarded = computed(() => {
  const guard = model.value?.report?.calibration_guard
  return guard && !guard.passed ? algorithm(guard.candidate) : ''
})
// The newest saved forecast of the current model continues to the right of the last measurement. A model
// retrained on unchanged historical data has no point-by-point scores yet, but it does have this forecast.
const ahead = computed(() => {
  const series = screen.value?.series ?? [], forecast = screen.value?.forecast
  const last = series[series.length - 1]?.sample_index
  if (typeof last !== 'number' || !forecast || forecast.is_current_model === false) return []
  return (forecast.forecast ?? []).filter(step => typeof step.sample_index === 'number' && step.sample_index > last
    && [step.predicted, step.lower, step.upper].every(v => typeof v === 'number' && Number.isFinite(v)))
})
const chart = computed(() => {
  const series = screen.value?.series ?? []
  const history = new Map((screen.value?.prediction_history ?? []).map(row => [row.sample_index, row.predicted]))
  const x = [...series.map((row, index) => row.sample_index ?? index), ...ahead.value.map(step => step.sample_index as number)]
  const blankAhead = ahead.value.map(() => null), blankPast = series.map(() => null)
  const lines = [{ name: t('trends.measured'), values: [...series.map(row => row.value), ...blankAhead], color: chartColor.main }]
  if (history.size) lines.push({ name: t('trends.predicted'), values: x.map(index => history.get(index) ?? null), color: chartColor.model, dashed: true } as any)
  if (ahead.value.length) {
    lines.push({ name: t('trends.ahead'), values: [...blankPast, ...ahead.value.map(step => step.predicted)], color: chartColor.model },
      { name: t('trends.bandLower'), values: [...blankPast, ...ahead.value.map(step => step.lower)], color: chartColor.band, dashed: true } as any,
      { name: t('trends.bandUpper'), values: [...blankPast, ...ahead.value.map(step => step.upper)], color: chartColor.band, dashed: true } as any)
  }
  return { x, lines, hasHistory: history.size > 0, hasAhead: ahead.value.length > 0 }
})
// The x coordinate stays the source sample index; labels show the source clock when every row has one.
const axis = computed(() => sourceTimeAxis(screen.value?.series ?? [], screen.value?.source?.time_semantics, ahead.value))
// Every candidate the trainer compared on the validation block, best first, against persistence. Selection uses
// this block; the test block above reports only the chosen model and persistence.
const candidates = computed(() => {
  const report = model.value?.report, table = report?.candidate_metrics
  const base = table?.persistence?.mae
  if (!table || typeof base !== 'number') return []
  return Object.entries(table).filter(([, m]) => typeof m.mae === 'number')
    .map(([name, m]) => ({ name, mae: m.mae, change: base > 0 ? (m.mae - base) / base * 100 : null,
      selected: name === model.value?.algorithm, best: name === report?.best_validation_candidate,
      // Why the validation winner is not in use: it failed the calibration re-check, or it beat persistence by less than 2%.
      reason: report?.calibration_guard?.candidate === name && !report.calibration_guard.passed ? 'bestGuard' : 'bestMargin',
      converged: name === 'mlp' ? m.converged : undefined, iterations: m.iterations, maxIterations: m.max_iterations }))
    .sort((a, b) => a.mae - b.mae)
})
// One row per point of the source: whether a forecast task exists and how its model does against persistence.
const overview = computed(() => (screen.value?.points ?? []).map(p => {
  const item = screen.value?.tasks.find(entry => entry.point_key === p.key) ?? null
  const report = item?.latest_model?.report
  const mae = report?.test_metrics?.mae, base = report?.persistence_test_metrics?.mae
  return { key: p.key, name: p.name, asset: p.asset_name, task: item, algorithm: item?.latest_model?.algorithm,
    change: typeof mae === 'number' && typeof base === 'number' && base > 0 ? Math.round((mae - base) / base * 1000) / 10 : null }
}))
const modelled = computed(() => overview.value.filter(row => row.algorithm).length)
const isAdmin = computed(() => state.user?.role === 'admin')
const creating = ref(false), createError = ref(''), createdFor = ref('')
async function createTask() {
  const source = screen.value?.source?.key, target = current.value
  if (!source || !target || creating.value) return
  creating.value = true; createError.value = ''
  try {
    await request('forecasting/tasks/', { name: target.name + ' forecast', source_key: source, point_key: target.key })
    createdFor.value = target.key
    await load()
  } catch (error) { createError.value = (error as { code?: string }).code ?? 'unspecified_error' }
  finally { creating.value = false }
}
function pick(key: string) { select(key); window.scrollTo({ top: 0, behavior: 'smooth' }) }
const algorithm = (name?: string) => name && te('trends.algorithms.' + name) ? t('trends.algorithms.' + name) : (name ?? '—')
const trainStatus = (name?: string) => name && te('trends.trainStatus.' + name) ? t('trends.trainStatus.' + name) : (name ?? '—')
</script>

<template>
  <div class="trends">
    <header class="page-head">
      <h1>{{ t('trends.title') }}</h1>
      <p v-if="screen?.source" class="meta">{{ dataName(screen.source.name, locale) }} · {{ t('header.nature.' + screen.source.nature) }}</p>
    </header>
    <p v-if="failed" class="meta warn" role="status">{{ t('overview.loadFailed') }}</p>

    <div class="views" role="tablist" :aria-label="t('trends.views.label')">
      <button v-for="v in (['points', 'demand'] as const)" :id="'trends-tab-' + v" :key="v" type="button" role="tab" class="view-tab"
              :class="{ on: view === v }" :aria-selected="view === v" :aria-controls="'trends-view-' + v" :data-v2-trends-tab="v" @click="setView(v)">
        <span class="view-name">{{ t('trends.views.' + v) }}</span><span class="view-hint">{{ t('trends.views.' + v + 'Hint') }}</span>
      </button>
    </div>

    <div v-show="view === 'demand'" id="trends-view-demand" role="tabpanel" aria-labelledby="trends-tab-demand">
      <DemandForecastPanel />
    </div>

    <div v-show="view === 'points'" id="trends-view-points" class="view" role="tabpanel" aria-labelledby="trends-tab-points">
    <div v-if="screen" class="grid">
      <nav class="panel points" :aria-label="t('trends.point')">
        <button v-for="p in screen.points" :key="p.key" type="button" :aria-current="p.key === point ? 'true' : undefined" :class="{ on: p.key === point }" @click="select(p.key)">
          <span>{{ dataName(p.name, locale) }}</span><span class="meta">{{ dataName(p.asset_name, locale) }}</span>
        </button>
      </nav>

      <div class="main">
        <section class="panel">
          <div class="panel-head"><h2>{{ current?.name ? dataName(current.name, locale) : '—' }}</h2><span class="meta">{{ unit(current?.unit) || t('overview.unitUnknown') }}</span></div>
          <div class="panel-body">
            <TrendChart v-if="chart.x.length" :series="chart.lines" :x-values="chart.x" :unit="unit(current?.unit)" :locale="locale" :height="320"
              :labels="axis?.labels" :x-formatter="axis?.format" :x-label="axis ? t(axis.utc ? 'trends.axisSourceTimeUtc' : 'trends.axisSourceTime') : undefined" />
            <p v-if="!chart.hasHistory" class="meta">{{ chart.hasAhead ? t('trends.aheadNote') : t('trends.noHistory') }}</p>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><h2>{{ t('trends.model.title') }}</h2></div>
          <div class="panel-body card">
            <template v-if="!task">
              <p class="meta">{{ t('trends.model.noTask') }}</p>
              <p class="meta">{{ t('trends.model.noTaskWhy') }}</p>
              <div v-if="isAdmin" class="create">
                <button type="button" class="btn primary" :disabled="creating || !current" data-v2-create-task @click="createTask">{{ creating ? t('trends.model.creating') : t('trends.model.create') }}</button>
                <span class="meta">{{ t('trends.model.createNote') }}</span>
              </div>
              <p v-else class="meta">{{ t('trends.model.askAdmin') }}</p>
              <p v-if="createError" class="meta warn" role="alert">{{ t('trends.model.createFailed', { reason: errorText(createError, locale) }) }}</p>
            </template>
            <template v-else>
              <dl>
                <div><dt>{{ t('trends.model.task') }}</dt><dd>{{ task.name }} · {{ task.enabled ? t('trends.model.enabled') : t('trends.model.disabled') }}</dd></div>
                <div><dt>{{ t('trends.model.algorithm') }}</dt><dd>{{ model ? algorithm(model.algorithm) : t('trends.model.none') }}</dd></div>
                <div><dt>{{ t('trends.model.training') }}</dt><dd>{{ trainStatus(task.train_status) }}</dd></div>
                <div><dt>{{ t('trends.model.lastCheck') }}</dt><dd class="num">{{ siteDateTime(task.last_checked_at, locale) }}</dd></div>
                <template v-if="metrics">
                  <div><dt>{{ t('trends.model.testMae') }}</dt><dd class="num">{{ fmt(metrics.mae, locale, 4) }}</dd></div>
                  <div><dt>{{ t('trends.model.baselineMae') }}</dt><dd class="num">{{ fmt(metrics.base, locale, 4) }}</dd></div>
                  <div class="wide"><dt>&nbsp;</dt><dd :class="metrics.change < 0 ? 'good' : 'warn'">{{ metrics.change < 0 ? t('trends.model.better', { p: Math.abs(metrics.change) }) : t('trends.model.worse', { p: metrics.change }) }} · {{ t('trends.model.samples', { n: metrics.samples }) }}</dd></div>
                </template>
                <div v-if="model"><dt>{{ t('trends.model.threshold') }}</dt><dd class="num">{{ fmt(model.threshold, locale, 4) }}</dd></div>
                <div v-if="coverage"><dt>{{ t('trends.model.coverage') }}</dt><dd class="num">{{ coverage }}</dd></div>
                <div v-if="inputs" class="wide" data-v2-model-inputs><dt>{{ t('trends.model.inputs') }}</dt><dd>{{ inputs }}</dd></div>
              </dl>
              <p v-if="guarded" class="meta" data-v2-model-guard>{{ t('trends.model.guarded', { m: guarded }) }}</p>
              <p v-if="task.latest_training?.status === 'failed'" class="meta warn">{{ t('trends.model.error', { reason: errorText(task.latest_training.error_code, locale) }) }}</p>
              <p v-if="createdFor === task.point_key && !model" class="meta" role="status">{{ t('trends.model.created') }}</p>
              <Explain><p>{{ t('trends.model.note') }}</p></Explain>
            </template>
          </div>
        </section>

        <section v-if="candidates.length" class="panel" data-v2-model-compare aria-labelledby="v2-compare-title">
          <div class="panel-head"><h2 id="v2-compare-title">{{ t('trends.compare.title') }}</h2></div>
          <div class="panel-body card">
            <div class="table-wrap">
              <table>
                <thead><tr><th scope="col">{{ t('trends.compare.method') }}</th><th scope="col">{{ t('trends.compare.mae') }}</th>
                  <th scope="col">{{ t('trends.compare.change') }}</th><th scope="col">{{ t('trends.compare.status') }}</th></tr></thead>
                <tbody>
                  <tr v-for="row in candidates" :key="row.name" :class="{ chosen: row.selected }" :data-v2-candidate="row.name">
                    <th scope="row">{{ algorithm(row.name) }}<small v-if="row.name === 'mlp'" class="meta block">{{ t('trends.compare.annShape') }}</small></th>
                    <td class="num">{{ fmt(row.mae, locale, 4) }}</td>
                    <td class="num">{{ row.name === 'persistence' ? t('trends.compare.baseline') : row.change === null ? '—' : (row.change > 0 ? '+' : '') + fmt(row.change, locale, 2) + '%' }}</td>
                    <td>
                      <span v-if="row.selected" class="tag on">{{ t('trends.compare.selected') }}</span>
                      <span v-else-if="row.best" class="tag">{{ t('trends.compare.' + row.reason) }}</span>
                      <span v-if="row.converged === false" class="meta"> {{ t('trends.compare.notConverged', { n: row.iterations, m: row.maxIterations }) }}</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <Explain>
              <p>{{ t('trends.compare.intro') }}</p>
              <p>{{ t('trends.compare.rule') }}</p>
            </Explain>
          </div>
        </section>
      </div>
    </div>

    <section v-if="screen && overview.length" class="panel" data-v2-model-overview aria-labelledby="v2-overview-title">
      <div class="panel-head"><h2 id="v2-overview-title">{{ t('trends.overview.title') }}</h2><span class="meta">{{ t('trends.overview.count', { n: modelled, total: overview.length }) }}</span></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th scope="col">{{ t('trends.point') }}</th><th scope="col">{{ t('trends.overview.asset') }}</th><th scope="col">{{ t('trends.overview.state') }}</th>
            <th scope="col">{{ t('trends.model.algorithm') }}</th><th scope="col">{{ t('trends.overview.vsBaseline') }}</th></tr></thead>
          <tbody>
            <tr v-for="row in overview" :key="row.key" :class="{ chosen: row.key === point }">
              <th scope="row"><button type="button" class="link" :aria-current="row.key === point ? 'true' : undefined" @click="pick(row.key)">{{ dataName(row.name, locale) }}</button></th>
              <td>{{ dataName(row.asset, locale) }}</td>
              <td>{{ row.task ? trainStatus(row.task.train_status) : t('trends.overview.noTask') }}</td>
              <td>{{ row.algorithm ? algorithm(row.algorithm) : '—' }}</td>
              <td class="num" :class="row.change !== null && row.change < 0 ? 'good' : ''">{{ row.algorithm === 'persistence' ? t('trends.overview.isBaseline') : row.change === null ? '—' : row.change < 0 ? t('trends.model.better', { p: Math.abs(row.change) }) : t('trends.model.worse', { p: row.change }) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="panel-body"><Explain><p>{{ t('trends.overview.note') }}</p></Explain></div>
    </section>
    </div>
  </div>
</template>

<style scoped>
.trends { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; max-width: 1500px; }
.page-head { display: grid; gap: 4px; }
.warn { color: var(--alarm-medium); }
.good { color: var(--text); font-weight: 600; }
.grid { display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: 16px; align-items: start; }
.points { display: grid; padding: 6px; max-height: calc(100vh - 200px); overflow: auto; }
.points button { display: grid; text-align: left; gap: 2px; padding: 8px 10px; border: 0; background: none; border-radius: var(--radius); cursor: pointer; color: var(--text-2); min-height: 44px; }
.points button:hover { background: var(--surface-2); color: var(--text); }
.points button.on { background: var(--accent-soft); color: var(--text); box-shadow: inset 3px 0 0 var(--accent); }
.main { display: grid; gap: 16px; min-width: 0; }
.card { display: grid; gap: 10px; }
dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px; margin: 0; }
dl div { background: var(--surface-2); border-radius: var(--radius); padding: 6px 10px; }
dl .wide { grid-column: 1 / -1; }
dt { font-size: var(--fs-caption); color: var(--muted); }
dd { margin: 0; }
.view { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.views { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 8px; }
.view-tab { display: grid; gap: 2px; text-align: left; padding: 10px 14px; min-height: 44px; border: 1px solid var(--line); border-bottom: 3px solid transparent;
  border-radius: var(--radius); background: var(--surface); color: var(--text); cursor: pointer; font: inherit; }
.view-tab:hover { border-color: var(--line-strong); }
.view-tab.on { border-color: var(--accent); border-bottom-color: var(--accent); background: var(--accent-soft); }
.view-tab:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.view-name { font-weight: 600; }
.view-hint { font-size: var(--fs-caption); color: var(--muted); }
.create { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; }
.create .btn { min-height: 44px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: var(--fs-meta); }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); vertical-align: top; }
thead th { color: var(--muted); font-weight: 500; }
tbody th { font-weight: 500; }
tr.chosen { background: var(--accent-soft); }
.block { display: block; font-weight: 400; }
.tag { display: inline-block; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); padding: 0 6px; color: var(--text-2); }
.tag.on { border-color: var(--accent); color: var(--text); }
.link { border: 0; background: none; padding: 0; color: var(--text); text-decoration: underline; text-underline-offset: 3px; cursor: pointer; font: inherit; text-align: left; min-height: 32px; }
.link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
@media (max-width: 900px) {
  .grid { grid-template-columns: minmax(0, 1fr); }
  .points { display: flex; overflow-x: auto; max-height: none; }
  .points button { flex: 0 0 auto; }
}
</style>
