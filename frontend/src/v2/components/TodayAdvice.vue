<script setup lang="ts">
// "Today's advice" at a glance (stage 3.4, 2026-11-23): for each piece of advice that still needs someone, where it
// came from, until when it is valid, what it leaves uncovered and what has been done with it. Read-only; every
// action happens in the advice log below, which this card links to.
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Explain from './Explain.vue'
import { request } from '../../workbench'
import { state } from '../state'
import { value as fmt } from '../format'
import { adviceBus } from '../advice-bus'

type Gaps = { solver_status: string | null; shortfall_t: number | null; reserve_short_th: number | null; violations: number }
type Rec = { id: number; status: string; config_key: string; config_version: number; periods: number; period_h: number | null; created_at: string
  valid_until: string; created_by: string | null; saving_vs_reference: number; gaps?: Gaps; demand_basis?: string | null
  implementation: { status: string; implemented_at: string; latest_assessment: { verdict: string; interim: boolean; saving_pct: number | null; uncertainty_pct: number | null } | null } | null }

const { t, locale } = useI18n()
const rows = ref<Rec[]>([]), loaded = ref(false), failed = ref(false), checkedAt = ref<Date | null>(null)
// Expired-without-decision is counted over all records by the server; the other groups come from the latest 100.
const expiredTotal = ref<number | null>(null)

async function load() {
  if (!state.user) { rows.value = []; loaded.value = true; return }
  try {
    const data = await request<{ recommendations: Rec[]; adoption?: { expired_without_decision: number } }>('optimization/recommendations/?limit=100')
    rows.value = data.recommendations
    expiredTotal.value = data.adoption?.expired_without_decision ?? null
    failed.value = false
  } catch { failed.value = true }
  loaded.value = true; checkedAt.value = new Date()
}

// Which records still need someone, in the order an operator should look at them.
const groups = computed(() => {
  const pending = rows.value.filter(r => r.status === 'pending').sort((a, b) => a.valid_until.localeCompare(b.valid_until))
  const toRecord = rows.value.filter(r => r.status === 'accepted' && !r.implementation)
  const running = rows.value.filter(r => r.implementation?.status === 'implemented')
  const expired = rows.value.filter(r => r.status === 'expired')
  return { pending, toRecord, running, expired }
})
const focus = computed(() => [...groups.value.pending, ...groups.value.toRecord, ...groups.value.running].slice(0, 6))
const nextExpiry = computed(() => groups.value.pending[0]?.valid_until ?? null)

function hoursLeft(iso: string) {
  return Math.max(0, (new Date(iso).getTime() - Date.now()) / 3600000)
}
function hasGap(g?: Gaps) {
  return !!g && ((g.shortfall_t ?? 0) > 1e-6 || (g.reserve_short_th ?? 0) > 1e-6 || g.violations > 0)
}
function disposition(r: Rec) {
  if (r.status === 'pending') return t('today.state.pending')
  if (!r.implementation) return t('today.state.toRecord')
  const a = r.implementation.latest_assessment
  if (!a) return t('today.state.notAssessed')
  return t('savings.verdictShort.' + a.verdict) + (a.saving_pct !== null ? ` ${fmt(a.saving_pct, locale.value, 2)}% ± ${fmt(a.uncertainty_pct ?? 0, locale.value, 2)}%` : '')
    + (a.interim ? ` (${t('optim.impl.interim')})` : '')
}
function openLog() {
  document.getElementById('advice-log-title')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

watch(() => adviceBus.version, load)
watch(() => state.user, load)
onMounted(load)
</script>

<template>
  <section class="panel" aria-labelledby="today-title" data-v2-today>
    <div class="panel-head"><h2 id="today-title">{{ t('today.title') }}</h2>
      <span v-if="checkedAt" class="meta">{{ t('today.checked', { time: checkedAt.toLocaleTimeString(locale) }) }}</span></div>
    <div class="panel-body grid-body">
      <p v-if="!state.user" class="meta">{{ t('today.signIn') }}</p>
      <p v-else-if="failed" class="meta warn" role="alert">{{ t('today.failed') }}</p>
      <template v-else-if="loaded">
        <ul class="tiles" role="list">
          <li class="tile" :class="{ attention: groups.pending.length }" data-v2-today-pending>
            <span class="value">{{ groups.pending.length }}</span><span class="label">{{ t('today.tiles.pending') }}</span>
            <span v-if="nextExpiry" class="meta">{{ t('today.nextExpiry', { h: fmt(hoursLeft(nextExpiry), locale, 1) }) }}</span></li>
          <li class="tile" :class="{ attention: groups.toRecord.length }"><span class="value">{{ groups.toRecord.length }}</span><span class="label">{{ t('today.tiles.toRecord') }}</span></li>
          <li class="tile"><span class="value">{{ groups.running.length }}</span><span class="label">{{ t('today.tiles.running') }}</span></li>
          <li class="tile"><span class="value">{{ expiredTotal ?? groups.expired.length }}</span><span class="label">{{ t('today.tiles.expired') }}</span></li>
        </ul>
        <p v-if="!focus.length" class="meta" data-v2-today-empty>{{ t('today.empty') }}</p>
        <div v-else class="table-wrap">
          <table>
            <caption class="sr">{{ t('today.title') }}</caption>
            <thead><tr><th scope="col">{{ t('today.cols.advice') }}</th><th scope="col">{{ t('today.cols.source') }}</th><th scope="col">{{ t('today.cols.valid') }}</th>
              <th scope="col">{{ t('today.cols.gaps') }}</th><th scope="col">{{ t('today.cols.disposition') }}</th></tr></thead>
            <tbody>
              <tr v-for="r in focus" :key="r.id" data-v2-today-row>
                <th scope="row">#{{ r.id }}<span class="meta"> · {{ new Date(r.created_at).toLocaleString(locale) }}</span></th>
                <td>{{ r.config_key }}{{ r.config_version ? ' v' + r.config_version : '' }} · {{ t('today.periods', { n: r.periods, h: r.period_h ?? 1 }) }}
                  <div class="meta" :title="r.demand_basis || ''">{{ r.demand_basis ? t('today.fromForecast') : t('today.manual') }}</div></td>
                <td>
                  <template v-if="r.status === 'pending'"><span :class="{ warn: hoursLeft(r.valid_until) < 2 }">{{ t('today.validFor', { h: fmt(hoursLeft(r.valid_until), locale, 1) }) }}</span></template>
                  <template v-else-if="r.implementation">{{ t('today.implementedAt', { time: new Date(r.implementation.implemented_at).toLocaleString(locale) }) }}</template>
                  <template v-else>—</template>
                </td>
                <td :class="{ warn: hasGap(r.gaps) }">
                  <template v-if="!r.gaps || r.gaps.solver_status === null">—</template>
                  <template v-else-if="!hasGap(r.gaps)">{{ t('today.noGap') }}</template>
                  <template v-else>{{ t('today.gap', { s: fmt(r.gaps.shortfall_t ?? 0, locale, 1), r: fmt(r.gaps.reserve_short_th ?? 0, locale, 1), v: r.gaps.violations }) }}</template>
                </td>
                <td>{{ disposition(r) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div><button type="button" class="btn" @click="openLog">{{ t('today.openLog') }}</button></div>
      </template>
      <Explain><p>{{ t('today.note') }}</p></Explain>
    </div>
  </section>
</template>

<style scoped>
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.warn { color: var(--alarm-medium); }
.grid-body { display: grid; gap: 12px; }
.tiles { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(150px, 100%), 1fr)); gap: 12px; }
.tile { display: grid; gap: 2px; padding: 10px 12px; border: 1px solid var(--line); border-left: 4px solid var(--line-strong); border-radius: var(--radius); background: var(--surface-2); }
.tile.attention { border-left-color: var(--alarm-medium); }
.tile .value { font-size: var(--fs-value); font-weight: 600; font-variant-numeric: tabular-nums; }
.tile .label { font-size: var(--fs-meta); color: var(--text-2); }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; min-width: 640px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); vertical-align: top; }
thead th { font-size: var(--fs-meta); font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
