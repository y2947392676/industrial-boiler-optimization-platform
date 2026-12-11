<script setup lang="ts">
// Methods & evidence (2026-11-25): the questions raised at the last presentation, each answered on one card
// with the key numbers, the mathematics and a link to the page where the live result can be seen. Numbers that the
// platform computes are fetched live from the same endpoints the other pages use; numbers from offline studies are
// fixed text with their source. Nothing here is plant evidence: the cards say which data each number comes from.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { href } from '../router'
import { value as fmt } from '../format'
import FormulaBlock from '../../components/FormulaBlock.vue'
import Explain from '../components/Explain.vue'

type Demand = { series: { unit: string }; model: { test_mae_h: Record<string, number>; coverage: { all: number }
  candidates: Record<string, { test_mae_h: Record<string, number> }>; blocks: { test: { origins: number } } } }
type TriPoint = { id: number; fuel: number; fast_reserve: number; steam: number }
type Tri = { status: string; points: TriPoint[]; full_demand: { meets_demand: boolean; cheapest_id: number; recommended_id: number } }
type Example = { optimized: { fuel_total: number; fuel_unit?: string }; baselines: Record<string, { fuel_total: number }> }

const { t, locale } = useI18n()
const demand = ref<Demand | null>(null), tri = ref<Tri | null>(null), example = ref<Example | null>(null)
const failed = ref<Record<string, boolean>>({})
const HORIZONS = ['1', '6', '12', '24']

async function load(key: string, fn: () => Promise<void>) {
  try { await fn() } catch { failed.value = { ...failed.value, [key]: true } }
}
onMounted(() => {
  void load('demand', async () => { demand.value = await request<Demand>('optimization/demand/b305_heat_load/', undefined, { timeoutMs: 60000 }) })
  void load('tri', async () => { tri.value = (await request<{ tri_objective: Tri }>('optimize/reference/?demand=46', undefined, { timeoutMs: 60000 })).tri_objective })
  void load('example', async () => { example.value = await request<Example>('optimization/commitment/example/?config=teaching-3', undefined, { timeoutMs: 60000 }) })
})

const triNumbers = computed(() => {
  const v = tri.value
  if (!v || !v.full_demand?.meets_demand) return null
  const cheap = v.points.find(p => p.id === v.full_demand.cheapest_id), rec = v.points.find(p => p.id === v.full_demand.recommended_id)
  if (!cheap || !rec || cheap.fuel <= 0 || cheap.fast_reserve <= 0) return null
  return { fuel: (rec.fuel - cheap.fuel) / cheap.fuel * 100, reserve: (rec.fast_reserve - cheap.fast_reserve) / cheap.fast_reserve * 100, n: v.points.length }
})
const saving = computed(() => {
  const e = example.value
  if (!e) return null
  const opt = e.optimized.fuel_total, all = e.baselines.all_on?.fuel_total, pri = e.baselines.priority?.fuel_total
  const pct = (base?: number) => typeof base === 'number' && base > 0 ? (base - opt) / base * 100 : null
  return { allOn: pct(all), priority: pct(pri) }
})

// Mathematics shown on the cards. They follow the code: backend/optimization/demand.py, backend/api/engine.py
// (tri_objective, economic_mpc_action), backend/optimization/commitment.py and backend/optimization/heatloss.py.
const F = {
  efficiency: [
    String.raw`\eta_{\text{direct}}=\frac{Q_{\text{heat}}}{V_{\text{gas}}\cdot \mathrm{HHV}}`,
    String.raw`\eta_{\text{indirect}}=100-(q_2+q_3+q_4+q_5+q_6),\quad q_2=\frac{(t_{\text{flue}}-t_{\text{air}})\sum_j V_j\,\bar c_{p,j}}{\mathrm{LHV}}\cdot 100`,
  ],
  forecast: [
    String.raw`\hat y_{o+h}=f_h(\mathbf x_o),\quad \mathbf x_o=\big(y_{o-23},\dots,y_o,\ \sin\tfrac{2\pi H}{24},\cos\tfrac{2\pi H}{24},\ \mathbb 1_{\text{weekday}}\big),\quad h=1,\dots,24`,
    String.raw`f_h^{\text{ridge}}(\mathbf x)=\mathbf w_h^{\top}\mathbf x+b_h,\qquad f_h^{\text{ANN}}(\mathbf x)=\mathbf w_{2}^{\top}\max(0,\,W_{1}\mathbf x+\mathbf b_{1})+b_{2}`,
    String.raw`f_h^{*}=\arg\min_{f\in\{\text{persistence},\,\text{yesterday},\,\text{ridge},\,\text{ANN}\}}\ \mathrm{MAE}_{\text{validation}}(f)`,
  ],
  pareto: [
    String.raw`\min_{u}\ F(u)=\sum_i F_i(u_i)\quad\text{s.t.}\quad \sum_i C_i u_i \ge \varepsilon_1,\qquad R(u)=\sum_i C_i(1-u_i)\big(1-e^{-T/\tau_i(u_i)}\big)\ge \varepsilon_2`,
    String.raw`0.12\le u_i\le 1,\qquad (\varepsilon_1,\varepsilon_2)\ \text{swept over a grid; dominated points removed}`,
  ],
  formulas: [
    String.raw`\min\ \sum_{t}\sum_{i}\big(F_i(q_{it})\,\Delta t+S_i\,y_{it}\big)\ \ \text{s.t.}\ \ \sum_i q_{it}\ge D_t,\ \ \sum_i u_{it}Q_i^{\max}-\sum_i q_{it}\ge R_t,\ \ u_{it}Q_i^{\min}\le q_{it}\le u_{it}Q_i^{\max},\ \ y_{it}\ge u_{it}-u_{i,t-1}`,
    String.raw`F_i(q)=\frac{q\,\Delta h}{\mathrm{LHV}\,\eta_i(q)}\ \ \text{(piecewise linear, HiGHS MILP)}`,
    String.raw`J=\sum_k m_{\text{fuel},k}-\frac{\Delta E_{\text{stored}}}{h_{\text{useful}}}+c_u\sum_k s_k+w_r\,\overline{\max(0,p_{\text{ref}}-p_k)^2}+w_m\sum_k\|\Delta u_k\|^2,\qquad |\Delta u|\le 0.14`,
  ],
}
function jump(key: string) { document.getElementById('ev-' + key)?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }
const COMPARE = ['split', 'commitment', 'combustion', 'field', 'checked', 'licence'] as const
</script>

<template>
  <div class="evidence">
    <header class="page-head">
      <h1>{{ t('evidence.title') }}</h1>
      <p class="meta">{{ t('evidence.intro') }}</p>
    </header>

    <nav class="toc" :aria-label="t('evidence.toc')">
      <a v-for="k in ['efficiency', 'forecast', 'pareto', 'formulas', 'compare', 'effect']" :key="k" class="btn ghost" :href="'#ev-' + k"
         @click.prevent="jump(k)">{{ t('evidence.cards.' + k + '.short') }}</a>
    </nav>

    <!-- 1 Efficiency from historical data -->
    <section id="ev-efficiency" class="panel card" aria-labelledby="ev-efficiency-title" data-v2-evidence="efficiency">
      <div class="panel-head"><h2 id="ev-efficiency-title">{{ t('evidence.cards.efficiency.title') }}</h2></div>
      <div class="panel-body body">
        <blockquote>{{ t('evidence.cards.efficiency.quote') }}</blockquote>
        <p class="answer">{{ t('evidence.cards.efficiency.answer') }}</p>
        <dl class="facts">
          <div><dt>{{ t('evidence.cards.efficiency.f127') }}</dt><dd><b class="num">82.5%</b> {{ t('evidence.cards.efficiency.f127v') }}</dd></div>
          <div><dt>{{ t('evidence.cards.efficiency.f128') }}</dt><dd><b class="num">82% → 95%+</b> {{ t('evidence.cards.efficiency.f128v') }}</dd></div>
        </dl>
        <FormulaBlock v-for="(f, i) in F.efficiency" :key="i" :formula="f" />
        <p class="links"><a class="btn" :href="href('assets')">{{ t('evidence.cards.efficiency.go1') }}</a><a class="btn ghost" :href="href('control', { view: 'methods' })">{{ t('evidence.cards.efficiency.go2') }}</a></p>
        <Explain><p>{{ t('evidence.cards.efficiency.source') }}</p></Explain>
      </div>
    </section>

    <!-- 2 Forecast horizon and accuracy -->
    <section id="ev-forecast" class="panel card" aria-labelledby="ev-forecast-title" data-v2-evidence="forecast">
      <div class="panel-head"><h2 id="ev-forecast-title">{{ t('evidence.cards.forecast.title') }}</h2></div>
      <div class="panel-body body">
        <blockquote>{{ t('evidence.cards.forecast.quote') }}</blockquote>
        <p class="answer">{{ t('evidence.cards.forecast.answer') }}</p>
        <div v-if="demand" class="table-wrap">
          <table>
            <caption class="meta cap">{{ t('evidence.cards.forecast.caption', { n: demand.model.blocks.test.origins, unit: demand.series.unit }) }}</caption>
            <thead><tr><th scope="col">{{ t('evidence.cards.forecast.ahead') }}</th><th v-for="h in HORIZONS" :key="h" scope="col">{{ t('evidence.cards.forecast.hours', { h }) }}</th></tr></thead>
            <tbody>
              <tr class="ours"><th scope="row">{{ t('evidence.cards.forecast.model') }}</th><td v-for="h in HORIZONS" :key="h" class="num">{{ fmt(demand.model.test_mae_h[h], locale, 1) }}</td></tr>
              <tr><th scope="row">{{ t('evidence.cards.forecast.persistence') }}</th><td v-for="h in HORIZONS" :key="h" class="num">{{ fmt(demand.model.candidates.persistence?.test_mae_h[h], locale, 1) }}</td></tr>
            </tbody>
          </table>
        </div>
        <p v-if="demand" class="meta">{{ t('evidence.cards.forecast.coverage', { c: fmt(demand.model.coverage.all * 100, locale, 0) }) }}</p>
        <p v-else-if="failed.demand" class="meta warn">{{ t('evidence.unavailable') }}</p>
        <p v-else class="meta" role="status">{{ t('common.loading') }}</p>
        <p class="meta">{{ t('evidence.cards.forecast.lines') }}</p>
        <FormulaBlock v-for="(f, i) in F.forecast" :key="i" :formula="f" />
        <p class="links"><a class="btn" :href="href('trends', { view: 'demand' })">{{ t('evidence.cards.forecast.go1') }}</a><a class="btn ghost" :href="href('trends')">{{ t('evidence.cards.forecast.go2') }}</a></p>
        <Explain><p>{{ t('evidence.cards.forecast.source') }}</p></Explain>
      </div>
    </section>

    <!-- 3 Three objectives, Pareto front in 3D -->
    <section id="ev-pareto" class="panel card" aria-labelledby="ev-pareto-title" data-v2-evidence="pareto">
      <div class="panel-head"><h2 id="ev-pareto-title">{{ t('evidence.cards.pareto.title') }}</h2></div>
      <div class="panel-body body">
        <blockquote>{{ t('evidence.cards.pareto.quote') }}</blockquote>
        <p class="answer">{{ t('evidence.cards.pareto.answer') }}</p>
        <dl v-if="triNumbers" class="facts">
          <div><dt>{{ t('evidence.cards.pareto.points') }}</dt><dd><b class="num">{{ triNumbers.n }}</b></dd></div>
          <div><dt>{{ t('evidence.cards.pareto.knee') }}</dt><dd>{{ t('evidence.cards.pareto.kneeV', { f: fmt(triNumbers.fuel, locale, 2), r: fmt(triNumbers.reserve, locale, 1) }) }}</dd></div>
        </dl>
        <p v-else-if="failed.tri" class="meta warn">{{ t('evidence.unavailable') }}</p>
        <p v-else-if="!tri" class="meta" role="status">{{ t('common.loading') }}</p>
        <FormulaBlock v-for="(f, i) in F.pareto" :key="i" :formula="f" />
        <p class="links"><a class="btn" :href="href('control', { view: 'methods' })">{{ t('evidence.cards.pareto.go1') }}</a></p>
        <Explain><p>{{ t('evidence.cards.pareto.source') }}</p></Explain>
      </div>
    </section>

    <!-- 4 Mathematics for specialists -->
    <section id="ev-formulas" class="panel card" aria-labelledby="ev-formulas-title" data-v2-evidence="formulas">
      <div class="panel-head"><h2 id="ev-formulas-title">{{ t('evidence.cards.formulas.title') }}</h2></div>
      <div class="panel-body body">
        <blockquote>{{ t('evidence.cards.formulas.quote') }}</blockquote>
        <p class="answer">{{ t('evidence.cards.formulas.answer') }}</p>
        <h3>{{ t('evidence.cards.formulas.uc') }}</h3>
        <FormulaBlock :formula="F.formulas[0]" /><FormulaBlock :formula="F.formulas[1]" />
        <h3>{{ t('evidence.cards.formulas.mpc') }}</h3>
        <FormulaBlock :formula="F.formulas[2]" />
        <p class="meta">{{ t('evidence.cards.formulas.others') }}</p>
        <p class="links"><a class="btn" :href="href('control')">{{ t('evidence.cards.formulas.go1') }}</a><a class="btn ghost" :href="href('control', { view: 'methods' })">{{ t('evidence.cards.formulas.go2') }}</a></p>
        <Explain><p>{{ t('evidence.cards.formulas.source') }}</p></Explain>
      </div>
    </section>

    <!-- 5 Compared with commercial products -->
    <section id="ev-compare" class="panel card" aria-labelledby="ev-compare-title" data-v2-evidence="compare">
      <div class="panel-head"><h2 id="ev-compare-title">{{ t('evidence.cards.compare.title') }}</h2></div>
      <div class="panel-body body">
        <blockquote>{{ t('evidence.cards.compare.quote') }}</blockquote>
        <div class="table-wrap">
          <table>
            <thead><tr><th scope="col"></th><th scope="col">{{ t('evidence.cards.compare.them') }}</th><th scope="col">{{ t('evidence.cards.compare.us') }}</th></tr></thead>
            <tbody>
              <tr v-for="row in COMPARE" :key="row"><th scope="row">{{ t('evidence.cards.compare.rows.' + row + '.name') }}</th>
                <td>{{ t('evidence.cards.compare.rows.' + row + '.them') }}</td><td class="ours">{{ t('evidence.cards.compare.rows.' + row + '.us') }}</td></tr>
            </tbody>
          </table>
        </div>
        <div class="pros">
          <div><h3>{{ t('evidence.cards.compare.stronger') }}</h3><p>{{ t('evidence.cards.compare.strongerText') }}</p></div>
          <div><h3>{{ t('evidence.cards.compare.weaker') }}</h3><p>{{ t('evidence.cards.compare.weakerText') }}</p></div>
        </div>
        <Explain><p>{{ t('evidence.cards.compare.source') }}</p></Explain>
      </div>
    </section>

    <!-- 6 What the software saves (for a customer) -->
    <section id="ev-effect" class="panel card" aria-labelledby="ev-effect-title" data-v2-evidence="effect">
      <div class="panel-head"><h2 id="ev-effect-title">{{ t('evidence.cards.effect.title') }}</h2></div>
      <div class="panel-body body">
        <blockquote>{{ t('evidence.cards.effect.quote') }}</blockquote>
        <p class="answer">{{ t('evidence.cards.effect.answer') }}</p>
        <dl v-if="saving" class="facts">
          <div v-if="saving.allOn !== null"><dt>{{ t('evidence.cards.effect.vsAllOn') }}</dt><dd><b class="num">{{ fmt(saving.allOn, locale, 1) }}%</b> {{ t('evidence.cards.effect.teaching') }}</dd></div>
          <div v-if="saving.priority !== null"><dt>{{ t('evidence.cards.effect.vsPriority') }}</dt><dd><b class="num">{{ fmt(saving.priority, locale, 1) }}%</b> {{ t('evidence.cards.effect.teaching') }}</dd></div>
          <div><dt>{{ t('evidence.cards.effect.alarms') }}</dt><dd><b class="num">0.0117</b> {{ t('evidence.cards.effect.alarmsV') }}</dd></div>
        </dl>
        <p v-else-if="failed.example" class="meta warn">{{ t('evidence.unavailable') }}</p>
        <p v-else class="meta" role="status">{{ t('common.loading') }}</p>
        <p class="meta">{{ t('evidence.cards.effect.how') }}</p>
        <p class="links"><a class="btn" :href="href('control')">{{ t('evidence.cards.effect.go1') }}</a><a class="btn ghost" :href="href('control', { view: 'methods' })">{{ t('evidence.cards.effect.go2') }}</a></p>
        <Explain><p>{{ t('evidence.cards.effect.source') }}</p></Explain>
      </div>
    </section>
  </div>
</template>

<style scoped>
.evidence { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; max-width: 1100px; }
.page-head { display: grid; gap: 4px; }
.toc { display: flex; flex-wrap: wrap; gap: 6px 8px; padding: 8px 12px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); position: sticky; top: 0; z-index: 2; }
.toc .btn { min-height: 36px; }
.card { scroll-margin-top: 64px; }
.body { display: grid; gap: 12px; min-width: 0; }
blockquote { margin: 0; padding: 6px 12px; border-left: 3px solid var(--accent); background: var(--surface-2); border-radius: var(--radius); font-style: italic; color: var(--text-2); }
.answer { margin: 0; line-height: 1.7; }
.facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); gap: 8px; margin: 0; }
.facts div { background: var(--surface-2); border-radius: var(--radius); padding: 8px 12px; }
dt { font-size: var(--fs-caption); color: var(--muted); }
dd { margin: 2px 0 0; }
dd b { font-size: var(--fs-lead); margin-right: 6px; }
.links { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; }
.links .btn { min-height: 40px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: var(--fs-meta); }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); vertical-align: top; }
thead th { color: var(--muted); font-weight: 500; }
tbody th { font-weight: 500; }
.ours { background: var(--accent-soft); }
.cap { caption-side: top; text-align: left; padding-bottom: 6px; }
.pros { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr)); gap: 12px; }
.pros div { background: var(--surface-2); border-radius: var(--radius); padding: 10px 12px; }
.pros h3 { margin: 0 0 4px; font-size: var(--fs-h3); }
.pros p { margin: 0; color: var(--text-2); line-height: 1.6; }
h3 { margin: 4px 0 0; font-size: var(--fs-h3); }
.warn { color: var(--alarm-medium); }
</style>
