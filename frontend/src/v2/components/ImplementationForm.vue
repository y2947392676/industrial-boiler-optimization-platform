<script setup lang="ts">
// Implementation record, withdrawal and measured-savings assessment for one accepted recommendation (stage 3.3,
// 2026-11-20). The metering protocol is fixed when the implementation is recorded and cannot be edited later; meter
// rows for an assessment are the site's own and are described by whoever pastes them.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { request } from '../../workbench'
import { value as fmt } from '../format'
import { errorText } from '../errors'

export type Assessment = { id: number; verdict: string; saving_pct: number | null; uncertainty_pct: number | null; interim: boolean
  reporting_end_used: string; data_source: string; data_rows: number; data_sha256: string; computed_at: string; computed_by: string | null; method_version: string }
export type ImplementationRecord = { status: 'implemented' | 'withdrawn'; implemented_at: string; implemented_by: string | null; followed: string
  actual_state: string; change_note: string; method_version: string; withdrawn_at: string | null; withdraw_reason: string
  protocol: { baseline_start: string; baseline_end: string; reporting_start: string; reporting_end: string; model: string; metering_boundary: string }
  assessments: number; latest_assessment: Assessment | null }

const props = defineProps<{ recId: number; mode: 'implement' | 'withdraw' | 'assess' }>()
const emit = defineEmits<{ done: []; cancel: [] }>()
const { t, locale } = useI18n()

const day = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
const shift = (d: Date, days: number) => new Date(d.getTime() + days * 86400000)
const now = new Date()
const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
const form = ref({
  at: local, followed: 'as_recommended', actual_state: '', change_note: '', reason: '',
  baseline_start: day(shift(now, -365)), baseline_end: day(shift(now, -1)), reporting_start: day(now), reporting_end: day(shift(now, 364)),
  model: 'service_outdoor', min_valid_hours: 22, metering_boundary: '', service_conditions: '', data_plan: '',
  data_source: '', csv: '',
})
const KNOWN = ['invalid_request', 'invalid_protocol', 'not_accepted', 'already_recorded', 'already_withdrawn', 'no_reporting_data', 'note_required', 'not_found']
const busy = ref(false), failure = ref(''), detail = ref<string[]>([]), assessed = ref<Assessment | null>(null)

/** Daily rows from pasted text: date, fuel, service, outdoor temperature, valid hours (header line optional). */
const parsed = computed(() => {
  const rows: Record<string, unknown>[] = [], bad: number[] = []
  form.value.csv.split(/\r?\n/).forEach((line, i) => {
    const cells = line.trim().split(/[,;\t]/).map(c => c.trim())
    if (!cells[0] || /^date$/i.test(cells[0])) return
    const num = (v: string | undefined) => v === undefined || v === '' ? null : Number(v)
    const row = { date: cells[0], fuel: num(cells[1]), service: num(cells[2]), t_out: num(cells[3]), valid_hours: cells[4] ? Number(cells[4]) : 24 }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(row.date) || [row.fuel, row.service, row.t_out].some(v => v !== null && !Number.isFinite(v))
        || !Number.isInteger(row.valid_hours)) bad.push(i + 1)
    else rows.push(row)
  })
  return { rows, bad }
})

async function submit() {
  busy.value = true; failure.value = ''; detail.value = []
  const f = form.value
  // Keep the site's own UTC offset: protocol dates are site-local calendar days, like the meter rows.
  const offset = -new Date(f.at).getTimezoneOffset()
  const at = `${f.at}:00${offset >= 0 ? '+' : '-'}${String(Math.floor(Math.abs(offset) / 60)).padStart(2, '0')}:${String(Math.abs(offset) % 60).padStart(2, '0')}`
  let body: Record<string, unknown>
  if (props.mode === 'implement') {
    body = { implemented_at: at, followed: f.followed, actual_state: f.actual_state, change_note: f.change_note,
      protocol: { baseline_start: f.baseline_start, baseline_end: f.baseline_end, reporting_start: f.reporting_start, reporting_end: f.reporting_end,
        model: f.model, min_valid_hours: f.min_valid_hours, metering_boundary: f.metering_boundary, service_conditions: f.service_conditions, data_plan: f.data_plan } }
  } else if (props.mode === 'withdraw') {
    body = { withdrawn_at: at, reason: f.reason }
  } else {
    if (parsed.value.bad.length || !parsed.value.rows.length) { busy.value = false; failure.value = 'rows'; return }
    body = { data_source: f.data_source, rows: parsed.value.rows }
  }
  try {
    const out = await request<{ assessment?: Assessment }>(`optimization/recommendations/${props.recId}/${props.mode}/`, body, { timeoutMs: 60000 })
    if (props.mode === 'assess' && out.assessment) assessed.value = out.assessment
    emit('done')
  } catch (error) {
    const e = error as { code?: string; fieldErrors?: Record<string, string[]> }
    failure.value = e.code ?? 'unspecified_error'; detail.value = Object.values(e.fieldErrors ?? {}).flat()
  } finally { busy.value = false }
}
</script>

<template>
  <form class="impl" :data-v2-impl-form="mode" @submit.prevent="submit">
    <h3>{{ t('optim.impl.' + mode + 'Title', { id: recId }) }}</h3>
    <p class="meta note">{{ t('optim.impl.' + mode + 'Note') }}</p>

    <template v-if="mode === 'implement'">
      <div class="grid">
        <label>{{ t('optim.impl.at') }}<input v-model="form.at" class="field" type="datetime-local" required /></label>
        <label>{{ t('optim.impl.followed') }}
          <select v-model="form.followed" class="field"><option v-for="x in ['as_recommended', 'partial', 'different']" :key="x" :value="x">{{ t('optim.impl.follow.' + x) }}</option></select></label>
        <label class="wide">{{ t('optim.impl.actualState') }}<textarea v-model="form.actual_state" class="field" rows="2" maxlength="1000" required /></label>
        <label class="wide">{{ t('optim.impl.changeNote') }}<textarea v-model="form.change_note" class="field" rows="2" maxlength="1000" /></label>
      </div>
      <fieldset>
        <legend>{{ t('optim.impl.protocol') }}</legend>
        <div class="grid">
          <label>{{ t('optim.impl.baselineStart') }}<input v-model="form.baseline_start" class="field" type="date" required /></label>
          <label>{{ t('optim.impl.baselineEnd') }}<input v-model="form.baseline_end" class="field" type="date" required /></label>
          <label>{{ t('optim.impl.reportingStart') }}<input v-model="form.reporting_start" class="field" type="date" required /></label>
          <label>{{ t('optim.impl.reportingEnd') }}<input v-model="form.reporting_end" class="field" type="date" required /></label>
          <label>{{ t('savings.model') }}
            <select v-model="form.model" class="field"><option value="service_outdoor">{{ t('savings.models.service_outdoor') }}</option><option value="service">{{ t('savings.models.service') }}</option></select></label>
          <label>{{ t('optim.impl.minHours') }}<input v-model.number="form.min_valid_hours" class="field num" type="number" min="12" max="24" step="1" /></label>
          <label class="wide">{{ t('optim.impl.boundary') }}<input v-model="form.metering_boundary" class="field" maxlength="300" required /></label>
          <label class="wide">{{ t('optim.impl.conditions') }}<input v-model="form.service_conditions" class="field" maxlength="500" /></label>
          <label class="wide">{{ t('optim.impl.dataPlan') }}<input v-model="form.data_plan" class="field" maxlength="300" /></label>
        </div>
        <p class="meta">{{ t('optim.impl.protocolFixed') }}</p>
      </fieldset>
    </template>

    <div v-else-if="mode === 'withdraw'" class="grid">
      <label>{{ t('optim.impl.withdrawAt') }}<input v-model="form.at" class="field" type="datetime-local" required /></label>
      <label class="wide">{{ t('optim.impl.reason') }}<input v-model="form.reason" class="field" maxlength="500" required /></label>
    </div>

    <template v-else>
      <label class="block">{{ t('optim.impl.dataSource') }}<input v-model="form.data_source" class="field" maxlength="200" required /></label>
      <label class="block">{{ t('optim.impl.rows') }}<textarea v-model="form.csv" class="field mono" rows="6" spellcheck="false" placeholder="date,fuel,service,t_out,valid_hours" /></label>
      <p class="meta">{{ t('optim.impl.rowsNote', { n: parsed.rows.length }) }}<template v-if="parsed.bad.length"> {{ t('optim.impl.badLines', { lines: parsed.bad.slice(0, 5).join(', ') }) }}</template></p>
    </template>

    <p v-if="failure" class="meta warn" role="alert">{{ failure === 'rows' ? t('optim.impl.rowsInvalid') : KNOWN.includes(failure) ? t('optim.impl.errors.' + failure) : errorText(failure, locale) }}<template v-if="detail.length"> — {{ detail.join('; ') }}</template></p>
    <p v-if="assessed" class="meta" role="status">{{ t('savings.verdict.' + assessed.verdict) }}
      <template v-if="assessed.saving_pct !== null"> {{ fmt(assessed.saving_pct, locale, 2) }}% ± {{ fmt(assessed.uncertainty_pct ?? 0, locale, 2) }}%</template></p>
    <div class="actions">
      <button type="submit" class="btn primary" :disabled="busy">{{ t('optim.impl.' + mode + 'Submit') }}</button>
      <button type="button" class="btn ghost" :disabled="busy" @click="emit('cancel')">{{ t('optim.log.cancel') }}</button>
    </div>
  </form>
</template>

<style scoped>
.impl { display: grid; gap: 12px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface-2); }
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
.warn { color: var(--alarm-medium); }
h3 { font-size: var(--fs-body); margin: 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }
.grid .wide, .block { grid-column: 1 / -1; }
label { display: grid; gap: 4px; font-size: var(--fs-meta); color: var(--text-2); }
textarea.field { width: 100%; resize: vertical; font: inherit; }
.mono { font-family: var(--font-mono, monospace); }
input.num { width: 100px; }
fieldset { border: 1px solid var(--line); border-radius: var(--radius); padding: 8px 12px 12px; margin: 0; display: grid; gap: 8px; }
legend { font-size: var(--fs-meta); color: var(--text-2); padding: 0 4px; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; }
</style>
