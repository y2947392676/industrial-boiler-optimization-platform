<script setup lang="ts">
import { chartColor } from '../chart-colors'
// Knowledge graph and simulation test, first version (2026-11-26). The teacher asked for: an AI agent built on a
// knowledge graph, knowledge that comes from learning, learning from datasets, and a simulation that demonstrates
// what was learned. View "graph" shows the graph learned from the public Zhejiang boiler record (backend/kgraph);
// view "sim" injects one synthetic sensor fault into held-out data, diagnoses it with the graph and with the
// existing mean-shift ranking, and shows the score of both methods on 280 simulated faults.
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { route, go } from '../router'
import { value as fmt } from '../format'
import Explain from '../components/Explain.vue'
import KnowledgeGraph, { type KgEdge } from '../components/KnowledgeGraph.vue'

const TrendChart = defineAsyncComponent(() => import('../../components/TrendChart.vue'))

type Edge = KgEdge & { gain_train: number; gain_blocks: number[]; xcorr: number; direction_basis: string; both_directions: boolean; on_skeleton: boolean; method: string }
type Summary = { cases: number; graph_top1: number; graph_top3: number; baseline_top1: number; baseline_top3: number; graph_part: number; detected: number; median_delay_s: number | null }
type Graph = {
  version: string; built_at: string; edges: Edge[]; points: { key: string; part: string; best_candidate?: { source: string; target: string; gain_test: number } | null }[]
  dataset: { title: string; kind: string; license: string; url: string; samples_30s: number; train_samples: number; test_samples: number }
  parameters: { step_s: number; horizon_s: number }; detection: { threshold: number; target_false_alarm: number }
  models: Record<string, { parents: string[] }>
  evaluation: { overall: Summary; by_type: Record<string, Summary>; false_alarm_rate: number; normal_windows: number; magnitudes_sigma: Record<string, number> }
}
type Rank = { point: string; score?: number; z?: number; shift?: number }
type Sim = {
  point: string; type: string; start: number; max_start: number; minutes: number[]; clean: (number | null)[]; faulted: (number | null)[]; expected: (number | null)[]
  residual_point: (number | null)[]; residual_others: (number | null)[]; residual_all: Record<string, (number | null)[]>
  fault_index: number; diagnosis_index: number; detected_index: number | null
  detected_at_min: number | null; threshold: number; missing: Record<string, number>
  graph: { ranking: Rank[]; root: string; path: string[]; top1: boolean; top3: boolean; rank: number }
  baseline: { ranking: Rank[]; top1: boolean; top3: boolean; rank: number }
}

const { t, locale } = useI18n()
const view = computed(() => route.value.params.get('view') === 'sim' ? 'sim' : 'graph')
const graph = ref<Graph | null>(null), failed = ref(false)
const selEdge = ref<string | null>(null), selNode = ref<string | null>(null)
const TYPES = ['step', 'drift', 'noise', 'oscillation', 'spike_train', 'freeze', 'dropout']
const form = ref({ point: 'oxygen_left', type: 'drift', magnitude: 10, start: 600 })
const sim = ref<Sim | null>(null), simBusy = ref(false), simFailed = ref(false)

onMounted(async () => {
  try { graph.value = await request<Graph>('kgraph/', undefined, { timeoutMs: 30000 }) } catch { failed.value = true }
})
watch(() => form.value.type, k => { const m = graph.value?.evaluation.magnitudes_sigma[k]; if (m !== undefined) form.value.magnitude = m })

const edges = computed(() => graph.value?.edges || [])
const high = computed(() => edges.value.filter(e => e.confidence === 'high').length)
const points = computed(() => graph.value?.points.map(p => p.key) || [])
const edge = computed(() => edges.value.find(e => e.id === selEdge.value) || null)
const node = computed(() => selNode.value ? {
  key: selNode.value,
  parents: edges.value.filter(e => e.target === selNode.value), children: edges.value.filter(e => e.source === selNode.value),
} : null)
const pct = (v: number | null | undefined, d = 0) => v === null || v === undefined ? '—' : fmt(v * 100, locale.value, d) + '%'
function pickEdge(id: string) { selEdge.value = id; selNode.value = null }
function pickNode(key: string) { selNode.value = selNode.value === key ? null : key; selEdge.value = null }

// Playback: the computed case is replayed in time, so the fault develops, the residuals grow on the graph, the alarm
// fires and only then the diagnosis appears. Nothing new is calculated during playback.
const frame = ref(0), playing = ref(false), speed = ref(2)
let timer: ReturnType<typeof setInterval> | undefined
function stop() { playing.value = false; if (timer) { clearInterval(timer); timer = undefined } }
function play() {
  const s = sim.value
  if (!s) return
  if (frame.value >= s.minutes.length - 1) frame.value = 0
  stop(); playing.value = true
  timer = setInterval(() => {
    const last = (sim.value?.minutes.length || 1) - 1
    frame.value = Math.min(last, frame.value + speed.value)
    if (frame.value >= last) stop()
  }, 80)
}
function replay() { frame.value = 0; play() }
function skip() { stop(); frame.value = (sim.value?.minutes.length || 1) - 1 }
onUnmounted(stop)


async function run() {
  simBusy.value = true; simFailed.value = false
  const f = form.value
  stop()
  try {
    sim.value = await request<Sim>(`kgraph/simulate/?point=${f.point}&type=${f.type}&magnitude=${f.magnitude}&start=${f.start}`, undefined, { timeoutMs: 60000 })
    frame.value = Math.max(0, sim.value.fault_index - 40)
    play()
  } catch { simFailed.value = true } finally { simBusy.value = false }
}
watch(view, v => { if (v === 'sim' && !sim.value) void run() }, { immediate: true })
const reveal = (values: (number | null)[]) => values.map((v, i) => i <= frame.value ? v : null)
const lastFrame = computed(() => (sim.value?.minutes.length || 1) - 1)
const detected = computed(() => !!sim.value && sim.value.detected_index !== null && frame.value >= sim.value.detected_index)
const diagnosed = computed(() => !!sim.value && frame.value >= sim.value.diagnosis_index)
const faultOn = computed(() => !!sim.value && frame.value >= sim.value.fault_index)
const clock = computed(() => sim.value ? sim.value.minutes[frame.value] : 0)
const phase = computed(() => !sim.value ? 'normal' : diagnosed.value ? 'diagnosed' : detected.value ? 'alarm' : faultOn.value ? 'fault' : 'normal')
const weak = computed(() => node.value ? graph.value?.points.find(p => p.key === node.value!.key)?.best_candidate || null : null)
function randomWindow() {
  const max = sim.value?.max_start ?? 3800
  form.value.start = Math.floor(Math.random() * (max / 30)) * 30
  void run()
}
const simZ = computed(() => {
  const s = sim.value
  if (!s) return undefined
  // Live tint: the largest residual of each point over the last 2.5 minutes of playback.
  const lo = Math.max(0, frame.value - 5)
  return Object.fromEntries(Object.entries(s.residual_all).map(([k, v]) => [k, Math.max(0, ...v.slice(lo, frame.value + 1).map(x => x ?? 0))]))
})
const chartSeries = computed(() => sim.value ? [
  { name: t('kg.sim.clean'), values: sim.value.clean, color: chartColor.faded },
  { name: t('kg.sim.faulted'), values: reveal(sim.value.faulted), color: chartColor.main },
  { name: t('kg.sim.expected'), values: reveal(sim.value.expected), color: chartColor.model, dashed: true },
] : [])
const residualSeries = computed(() => sim.value ? [
  { name: t('kg.sim.residualPoint', { p: t('kg.points.' + sim.value.point) }), values: reveal(sim.value.residual_point), color: chartColor.main },
  { name: t('kg.sim.residualOthers'), values: reveal(sim.value.residual_others), color: chartColor.faded },
] : [])
const chartEvents = computed(() => {
  const s = sim.value
  if (!s) return []
  if (!faultOn.value) return []
  return [{ start: s.fault_index, end: frame.value, label: t('kg.sim.faultWindow'), color: chartColor.tour }]
})
const scoreRows = computed(() => graph.value ? TYPES.map(k => ({ k, s: graph.value!.evaluation.by_type[k] })).filter(r => r.s) : [])
</script>

<template>
  <div class="kg-page">
    <header class="page-head">
      <h1>{{ t('kg.title') }} <span class="tag">{{ t('kg.firstVersion') }}</span></h1>
      <p class="meta">{{ t('kg.intro') }}</p>
    </header>

    <div class="views" role="tablist" :aria-label="t('kg.views.label')">
      <button v-for="v in (['graph', 'sim'] as const)" :id="'kg-tab-' + v" :key="v" type="button" role="tab" class="view-tab"
              :class="{ on: view === v }" :aria-selected="view === v" :aria-controls="'kg-view-' + v" :data-v2-kg-tab="v"
              @click="go('knowledge', v === 'sim' ? { view: 'sim' } : {})">
        <span class="view-name">{{ t('kg.views.' + v) }}</span><span class="view-hint">{{ t('kg.views.' + v + 'Hint') }}</span>
      </button>
    </div>

    <p v-if="failed" class="meta warn" role="alert">{{ t('kg.unavailable') }}</p>
    <p v-else-if="!graph" class="meta" role="status">{{ t('common.loading') }}</p>

    <!-- Graph -->
    <section v-if="graph && view === 'graph'" id="kg-view-graph" role="tabpanel" aria-labelledby="kg-tab-graph" class="layout">
      <div class="panel">
        <div class="panel-head"><h2>{{ t('kg.graph.title') }}</h2></div>
        <div class="panel-body">
          <KnowledgeGraph :edges="edges" :selected-edge="selEdge" :selected-node="selNode" @edge="pickEdge" @node="pickNode" />
          <div class="legend">
            <span><i class="sw solid" />{{ t('kg.graph.legendHigh') }}</span>
            <span><i class="sw dashed" />{{ t('kg.graph.legendLow') }}</span>
            <span>{{ t('kg.graph.legendWidth') }}</span>
          </div>
        </div>
      </div>
      <aside class="panel side">
        <div class="panel-body body">
          <template v-if="edge">
            <h3>{{ t('kg.points.' + edge.source) }} → {{ t('kg.points.' + edge.target) }}</h3>
            <dl class="facts">
              <div><dt>{{ t('kg.edge.gain') }}</dt><dd><b class="num">{{ pct(edge.gain_test) }}</b> {{ t('kg.edge.gainHint') }}</dd></div>
              <div><dt>{{ t('kg.edge.lag') }}</dt><dd><b class="num">{{ fmt(edge.lag_s / 60, locale, 1) }}</b> {{ t('kg.edge.minutes') }}</dd></div>
              <div><dt>{{ t('kg.edge.sign') }}</dt><dd>{{ edge.sign > 0 ? t('kg.edge.same') : t('kg.edge.opposite') }}</dd></div>
              <div><dt>{{ t('kg.edge.blocks') }}</dt><dd class="num">{{ edge.gain_blocks.map(v => pct(v)).join(' · ') }}</dd></div>
              <div><dt>{{ t('kg.edge.direction') }}</dt><dd>{{ t('kg.edge.basis.' + edge.direction_basis) }}</dd></div>
              <div><dt>{{ t('kg.edge.skeleton') }}</dt><dd :class="edge.on_skeleton ? '' : 'warn'">{{ edge.on_skeleton ? t('kg.edge.onSkeleton') : t('kg.edge.offSkeleton') }}</dd></div>
            </dl>
            <p class="meta">{{ t('kg.edge.source', { title: graph.dataset.title }) }}</p>
            <button type="button" class="btn ghost" @click="selEdge = null">{{ t('kg.back') }}</button>
          </template>
          <template v-else-if="node">
            <h3>{{ t('kg.points.' + node.key) }}</h3>
            <p class="meta">{{ t('kg.parts.' + (graph.points.find(p => p.key === node!.key)?.part || '')) }}</p>
            <h4>{{ t('kg.node.parents') }}</h4>
            <ul class="links"><li v-for="e in node.parents" :key="e.id"><button type="button" class="linkish" @click="pickEdge(e.id)">{{ t('kg.points.' + e.source) }}</button> <span class="meta">{{ pct(e.gain_test) }}{{ e.confidence === 'low' ? ' · ' + t('kg.edge.offSkeletonShort') : '' }}</span></li><li v-if="!node.parents.length" class="meta">{{ t('kg.node.none') }}</li></ul>
            <h4>{{ t('kg.node.children') }}</h4>
            <ul class="links"><li v-for="e in node.children" :key="e.id"><button type="button" class="linkish" @click="pickEdge(e.id)">{{ t('kg.points.' + e.target) }}</button> <span class="meta">{{ pct(e.gain_test) }}{{ e.confidence === 'low' ? ' · ' + t('kg.edge.offSkeletonShort') : '' }}</span></li><li v-if="!node.children.length" class="meta">{{ t('kg.node.none') }}</li></ul>
            <p v-if="!node.parents.length && !node.children.length && weak" class="meta warn" data-kg-weak>{{ t('kg.node.weak', { a: t('kg.points.' + weak.source), b: t('kg.points.' + weak.target), g: pct(weak.gain_test, 1), min: '5%' }) }}</p>
            <button type="button" class="btn ghost" @click="selNode = null">{{ t('kg.back') }}</button>
          </template>
          <template v-else>
            <dl class="facts">
              <div><dt>{{ t('kg.summary.edges') }}</dt><dd><b class="num">{{ edges.length }}</b> {{ t('kg.summary.edgesHint', { n: high }) }}</dd></div>
              <div><dt>{{ t('kg.summary.data') }}</dt><dd>{{ t('kg.summary.dataV', { n: graph.dataset.samples_30s, test: graph.dataset.test_samples }) }}</dd></div>
              <div><dt>{{ t('kg.summary.score') }}</dt><dd><b class="num">{{ pct(graph.evaluation.overall.graph_top3) }}</b> {{ t('kg.summary.scoreV', { b: pct(graph.evaluation.overall.baseline_top3) }) }}</dd></div>
            </dl>
            <p class="meta">{{ t('kg.summary.click') }}</p>
            <button type="button" class="btn" @click="go('knowledge', { view: 'sim' })">{{ t('kg.summary.toSim') }}</button>
          </template>
        </div>
      </aside>
      <div class="panel wide"><div class="panel-body">
        <Explain>
          <p>{{ t('kg.explain.chain') }}</p>
          <p>{{ t('kg.explain.skeleton') }}</p>
          <p>{{ t('kg.explain.learning') }}</p>
          <p>{{ t('kg.explain.limits') }}</p>
          <p>{{ t('kg.explain.source', { title: graph.dataset.title, license: graph.dataset.license, version: graph.version }) }}</p>
        </Explain>
      </div></div>
    </section>

    <!-- Simulation -->
    <section v-if="graph && view === 'sim'" id="kg-view-sim" role="tabpanel" aria-labelledby="kg-tab-sim" class="sim">
      <div class="panel">
        <div class="panel-head"><h2>{{ t('kg.sim.title') }}</h2></div>
        <div class="panel-body body">
          <p class="meta">{{ t('kg.sim.intro') }}</p>
          <form class="controls" @submit.prevent="run">
            <label>{{ t('kg.sim.point') }}<select v-model="form.point" data-kg-sim-point><option v-for="p in points" :key="p" :value="p">{{ t('kg.points.' + p) }}</option></select></label>
            <label>{{ t('kg.sim.type') }}<select v-model="form.type" data-kg-sim-type><option v-for="k in TYPES" :key="k" :value="k">{{ t('kg.faults.' + k) }}</option></select></label>
            <label>{{ t('kg.sim.magnitude') }}<input v-model.number="form.magnitude" type="number" min="0" max="20" step="1" :disabled="form.type === 'freeze' || form.type === 'dropout'" /></label>
            <label>{{ t('kg.sim.window') }}<input v-model.number="form.start" type="number" min="0" :max="sim?.max_start ?? 3800" step="30" /></label>
            <div class="buttons">
              <button type="submit" class="btn" :disabled="simBusy" data-kg-sim-run>{{ simBusy ? t('common.loading') : t('kg.sim.run') }}</button>
              <button type="button" class="btn ghost" :disabled="simBusy" @click="randomWindow">{{ t('kg.sim.random') }}</button>
            </div>
          </form>
          <p v-if="simFailed" class="meta warn" role="alert">{{ t('kg.sim.failed') }}</p>
          <template v-if="sim">
            <div class="playback" data-kg-sim-playback>
              <button type="button" class="btn" @click="playing ? stop() : play()">{{ playing ? t('kg.sim.pause') : t('kg.sim.play') }}</button>
              <button type="button" class="btn ghost" @click="replay">{{ t('kg.sim.replay') }}</button>
              <button type="button" class="btn ghost" @click="skip">{{ t('kg.sim.skip') }}</button>
              <label class="speed">{{ t('kg.sim.speed') }}<select v-model.number="speed"><option :value="1">1×</option><option :value="2">2×</option><option :value="4">4×</option></select></label>
              <input v-model.number="frame" class="scrub" type="range" min="0" :max="lastFrame" step="1" :aria-label="t('kg.sim.timeline')" @input="stop()" />
              <span class="clock num">{{ t('kg.sim.clock', { m: fmt(clock, locale, 1) }) }}</span>
              <span :class="['phase', phase]" role="status" aria-live="polite">{{ t('kg.sim.phase.' + phase) }}</span>
            </div>
            <div class="verdicts" role="status" data-kg-sim-verdict>
              <div :class="['verdict', !diagnosed ? 'wait' : sim.graph.top1 ? 'ok' : sim.graph.top3 ? 'near' : 'bad']">
                <span class="v-name">{{ t('kg.sim.graphMethod') }}</span>
                <template v-if="diagnosed"><b>{{ t('kg.sim.rank', { n: sim.graph.rank }) }}</b>
                <span>{{ t('kg.sim.suspect') }}: {{ t('kg.points.' + sim.graph.root) }}</span></template>
                <b v-else>{{ t('kg.sim.waiting') }}</b>
              </div>
              <div :class="['verdict', !diagnosed ? 'wait' : sim.baseline.top1 ? 'ok' : sim.baseline.top3 ? 'near' : 'bad']">
                <span class="v-name">{{ t('kg.sim.baseMethod') }}</span>
                <template v-if="diagnosed"><b>{{ t('kg.sim.rank', { n: sim.baseline.rank }) }}</b>
                <span>{{ t('kg.sim.suspect') }}: {{ t('kg.points.' + sim.baseline.ranking[0].point) }}</span></template>
                <b v-else>{{ t('kg.sim.waiting') }}</b>
              </div>
              <div :class="['verdict', detected ? 'bad' : 'info']">
                <span class="v-name">{{ t('kg.sim.detection') }}</span>
                <b>{{ detected ? t('kg.sim.detectedAfter', { m: fmt(sim.detected_at_min ?? 0, locale, 1) }) : frame >= lastFrame ? t('kg.sim.notDetected') : t('kg.sim.monitoring') }}</b>
                <span v-if="faultOn">{{ t('kg.sim.truth') }}: {{ t('kg.points.' + sim.point) }}</span>
              </div>
            </div>
            <div class="sim-grid">
              <div>
                <h3>{{ t('kg.sim.chartTitle', { p: t('kg.points.' + sim.point) }) }}</h3>
                <TrendChart :series="chartSeries" :x-values="sim.minutes" :events="chartEvents" :cursor="frame" :zoom="false" :height="260" :locale="locale" :x-label="t('kg.sim.minutesAxis')" />
                <h3>{{ t('kg.sim.residualTitle', { th: fmt(sim.threshold, locale, 1) }) }}</h3>
                <TrendChart :series="residualSeries" :x-values="sim.minutes" :events="chartEvents" :bounds="[sim.threshold]" :cursor="frame" :zoom="false" :height="200" :locale="locale" :x-label="t('kg.sim.minutesAxis')" />
              </div>
              <div>
                <h3>{{ t('kg.sim.graphTitle') }}</h3>
                <KnowledgeGraph :edges="edges" :z="simZ" :threshold="sim.threshold" :root="diagnosed ? sim.graph.root : null" :truth="faultOn ? sim.point : null" :path="diagnosed ? sim.graph.path : []" />
                <p class="meta">{{ t('kg.sim.graphHint') }}</p>
              </div>
            </div>
            <div v-if="diagnosed" class="table-wrap">
              <table>
                <caption class="cap meta">{{ t('kg.sim.rankCaption') }}</caption>
                <thead><tr><th>#</th><th>{{ t('kg.sim.graphMethod') }}</th><th>{{ t('kg.sim.score') }}</th><th>{{ t('kg.sim.baseMethod') }}</th><th>{{ t('kg.sim.shift') }}</th></tr></thead>
                <tbody>
                  <tr v-for="(r, i) in sim.graph.ranking.slice(0, 5)" :key="r.point">
                    <td class="num">{{ i + 1 }}</td>
                    <td :class="{ hit: r.point === sim.point }">{{ t('kg.points.' + r.point) }}</td>
                    <td class="num">{{ fmt(r.score ?? 0, locale, 2) }} · z {{ fmt(r.z ?? 0, locale, 1) }}</td>
                    <td :class="{ hit: sim.baseline.ranking[i].point === sim.point }">{{ t('kg.points.' + sim.baseline.ranking[i].point) }}</td>
                    <td class="num">{{ fmt(sim.baseline.ranking[i].shift ?? 0, locale, 1) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </div>
      </div>

      <div class="panel">
        <div class="panel-head"><h2>{{ t('kg.score.title') }}</h2></div>
        <div class="panel-body body">
          <p class="meta">{{ t('kg.score.intro', { n: graph.evaluation.overall.cases }) }}</p>
          <div class="table-wrap">
            <table data-kg-score>
              <thead><tr><th>{{ t('kg.score.type') }}</th><th>{{ t('kg.score.g1') }}</th><th>{{ t('kg.score.g3') }}</th><th>{{ t('kg.score.b1') }}</th><th>{{ t('kg.score.b3') }}</th><th>{{ t('kg.score.det') }}</th></tr></thead>
              <tbody>
                <tr v-for="r in scoreRows" :key="r.k"><th>{{ t('kg.faults.' + r.k) }}</th><td class="num">{{ pct(r.s.graph_top1) }}</td><td class="num">{{ pct(r.s.graph_top3) }}</td><td class="num">{{ pct(r.s.baseline_top1) }}</td><td class="num">{{ pct(r.s.baseline_top3) }}</td><td class="num">{{ pct(r.s.detected) }}</td></tr>
                <tr class="total"><th>{{ t('kg.score.all') }}</th><td class="num">{{ pct(graph.evaluation.overall.graph_top1) }}</td><td class="num">{{ pct(graph.evaluation.overall.graph_top3) }}</td><td class="num">{{ pct(graph.evaluation.overall.baseline_top1) }}</td><td class="num">{{ pct(graph.evaluation.overall.baseline_top3) }}</td><td class="num">{{ pct(graph.evaluation.overall.detected) }}</td></tr>
              </tbody>
            </table>
          </div>
          <p class="meta">{{ t('kg.score.falseAlarm', { r: pct(graph.evaluation.false_alarm_rate), n: graph.evaluation.normal_windows, target: pct(graph.detection.target_false_alarm) }) }}</p>
          <Explain>
            <p>{{ t('kg.explain.sim') }}</p>
            <p>{{ t('kg.explain.diagnosis') }}</p>
            <p>{{ t('kg.explain.baseline') }}</p>
            <p>{{ t('kg.explain.simLimits') }}</p>
          </Explain>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.kg-page { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; max-width: 1280px; }
.page-head { display: grid; gap: 4px; }
.page-head h1 { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.tag { font-size: var(--fs-caption); font-weight: 500; padding: 2px 8px; border-radius: var(--radius-pill); border: 1px solid var(--line); color: var(--muted); }
.views { display: flex; gap: 8px; flex-wrap: wrap; }
.view-tab { display: grid; gap: 2px; text-align: left; padding: 8px 14px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); color: var(--text-2); cursor: pointer; min-height: 44px; }
.view-tab.on { border-color: var(--accent); background: var(--accent-soft); color: var(--text); }
.view-name { font-weight: 600; }
.view-hint { font-size: var(--fs-caption); color: var(--muted); }
.layout { display: grid; grid-template-columns: minmax(0, 2fr) minmax(260px, 1fr); gap: 16px; align-items: start; }
.layout .wide { grid-column: 1 / -1; }
.body { display: grid; gap: 12px; min-width: 0; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: var(--fs-meta); color: var(--text-2); padding-top: 6px; }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.sw { display: inline-block; width: 22px; border-top: 3px solid var(--accent); }
.sw.dashed { border-top: 2px dashed var(--muted); }
.facts { display: grid; gap: 8px; margin: 0; }
.facts div { background: var(--surface-2); border-radius: var(--radius); padding: 8px 12px; }
dt { font-size: var(--fs-caption); color: var(--muted); }
dd { margin: 2px 0 0; }
dd b { font-size: var(--fs-lead); margin-right: 6px; }
h3 { margin: 0; font-size: var(--fs-h3); }
h4 { margin: 4px 0 0; font-size: var(--fs-meta); color: var(--muted); font-weight: 500; }
.links { margin: 0; padding-left: 18px; display: grid; gap: 4px; }
.linkish { background: none; border: 0; padding: 0; color: var(--accent); cursor: pointer; font: inherit; text-decoration: underline; }
.warn { color: var(--alarm-medium); }
.sim { display: grid; gap: 16px; }
.controls { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: end; }
.controls label { display: grid; gap: 4px; font-size: var(--fs-caption); color: var(--muted); }
.controls select, .controls input { min-height: 38px; min-width: 150px; }
.controls input[type=number] { min-width: 100px; width: 110px; }
.buttons { display: flex; gap: 8px; }
.buttons .btn { min-height: 38px; }
.verdicts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 8px; }
.verdict { display: grid; gap: 2px; padding: 10px 12px; border-radius: var(--radius); background: var(--surface-2); border-left: 4px solid var(--line); }
.verdict.ok { border-left-color: var(--ok-text); }
.verdict.near { border-left-color: var(--tour); }
.verdict.bad { border-left-color: var(--alarm-high); }
.verdict.info { border-left-color: var(--accent); }
.verdict.wait { border-left-color: var(--line); opacity: .8; }
.playback { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 8px 12px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface-2); }
.playback .btn { min-height: 36px; }
.speed { display: inline-flex; align-items: center; gap: 6px; font-size: var(--fs-caption); color: var(--muted); }
.scrub { flex: 1 1 200px; min-width: 160px; accent-color: var(--accent); }
.clock { font-size: var(--fs-meta); color: var(--text-2); min-width: 110px; }
.phase { font-size: var(--fs-meta); padding: 2px 10px; border-radius: var(--radius-pill); background: var(--surface); border: 1px solid var(--line); }
.phase.fault { border-color: var(--tour); color: var(--tour); }
.phase.alarm { border-color: var(--alarm-high); color: var(--alarm-high); }
.phase.diagnosed { border-color: var(--ok-text); color: var(--ok-text); }
.verdict b { font-size: var(--fs-lead); }
.v-name { font-size: var(--fs-caption); color: var(--muted); }
.sim-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 16px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: var(--fs-meta); }
th, td { text-align: left; padding: 6px 10px; border-bottom: 1px solid var(--line); }
thead th { color: var(--muted); font-weight: 500; }
tbody th { font-weight: 500; }
td.hit { color: var(--ok-text); font-weight: 600; }
tr.total { background: var(--accent-soft); }
.cap { caption-side: top; text-align: left; padding-bottom: 6px; }
@media (max-width: 900px) { .layout { grid-template-columns: minmax(0, 1fr); } }
</style>
