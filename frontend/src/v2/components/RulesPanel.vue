<script setup lang="ts">
// Admin view of the warning rules for the selected data source: enable, disable or change severity.
// Every change needs a short reason, which the server keeps in the audit record. Thresholds and other
// definition fields lock once a rule has been evaluated (the server refuses changes); a new rule is needed then.
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Explain from './Explain.vue'
import { request } from '../../workbench'
import { state } from '../state'
import { siteDateTime } from '../format'

type Rule = { id: number; revision: number; name: string; asset_name: string; point_name: string; point_key: string; partner_key: string | null
  kind: string; severity: 'warning' | 'critical'; enabled: boolean; definition_locked: boolean; last_evaluated_at: string | null }
type Pending = { rule: Rule; change: { enabled?: boolean; severity?: 'warning' | 'critical' } }

const { t, locale } = useI18n()
const rules = ref<Rule[]>([]), total = ref(0), loading = ref(false), failed = ref(false), message = ref('')
const filter = ref<'all' | 'enabled' | 'disabled'>('all')
const pending = ref<Pending | null>(null), reason = ref(''), saving = ref(false)
const shown = computed(() => rules.value.filter(rule => filter.value === 'all' || (filter.value === 'enabled') === rule.enabled))
const enabledCount = computed(() => rules.value.filter(rule => rule.enabled).length)
const reasonOk = computed(() => reason.value.trim().length >= 2 && reason.value.trim().length <= 200)

async function load() {
  if (!state.source) { rules.value = []; total.value = 0; return }
  loading.value = true
  try {
    const data = await request<{ rules: Rule[]; total: number }>(`alerts/rules/?source=${encodeURIComponent(state.source)}&limit=200`)
    rules.value = data.rules
    total.value = data.total
    failed.value = false
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

function ask(rule: Rule, change: Pending['change']) {
  pending.value = { rule, change }
  reason.value = ''
  message.value = ''
}

async function confirm() {
  if (!pending.value || !reasonOk.value) return
  const { rule, change } = pending.value
  saving.value = true
  try {
    const updated = await request<Rule>(`alerts/rules/${rule.id}/`, { ...change, expected_revision: rule.revision, reason: reason.value.trim() })
    rules.value = rules.value.map(item => item.id === updated.id ? { ...item, ...updated } : item)
    message.value = t('rules.saved')
    pending.value = null
  } catch (error) {
    const status = (error as { status?: number }).status
    message.value = status === 409 ? t('rules.conflict') : t('rules.failed')
    if (status === 409) { pending.value = null; await load() }
  } finally {
    saving.value = false
  }
}

watch(() => state.source, () => { pending.value = null; void load() })
onMounted(load)
</script>

<template>
  <section class="panel rules" data-v2-rules>
    <div class="panel-head">
      <h2>{{ t('rules.title') }}</h2>
      <span class="meta num">{{ t('rules.count', { e: enabledCount, n: total }) }}</span>
      <label class="meta"><span class="sr-only">{{ t('rules.filter') }}</span>
        <select v-model="filter" class="field">
          <option value="all">{{ t('rules.all') }}</option><option value="enabled">{{ t('rules.enabled') }}</option><option value="disabled">{{ t('rules.disabled') }}</option>
        </select>
      </label>
    </div>
    <div class="panel-body"><Explain><p>{{ t('rules.note') }}</p></Explain></div>
    <p v-if="failed" class="panel-body meta warn" role="status">{{ t('overview.loadFailed') }}</p>
    <p v-else-if="!loading && !rules.length" class="panel-body meta">{{ t('rules.none') }}</p>
    <p v-if="total > rules.length" class="panel-body meta">{{ t('rules.truncated', { n: rules.length }) }}</p>

    <div v-if="pending" class="panel-body confirm" role="group" :aria-label="t('rules.confirmTitle')">
      <p>{{ t(pending.change.enabled === undefined ? 'rules.confirmSeverity' : pending.change.enabled ? 'rules.confirmEnable' : 'rules.confirmDisable', { name: pending.rule.name, s: t('rules.severity.' + (pending.change.severity ?? pending.rule.severity)) }) }}</p>
      <label class="reason"><span>{{ t('rules.reason') }}</span>
        <input v-model="reason" class="field" maxlength="200" :placeholder="t('rules.reasonHint')" @keydown.enter="confirm" />
      </label>
      <div class="buttons">
        <button type="button" class="btn primary" :disabled="!reasonOk || saving" @click="confirm">{{ t('rules.apply') }}</button>
        <button type="button" class="btn ghost" :disabled="saving" @click="pending = null">{{ t('login.cancel') }}</button>
      </div>
    </div>
    <p v-if="message" class="panel-body meta" role="status">{{ message }}</p>

    <div v-if="shown.length" class="scroll">
      <table>
        <thead><tr>
          <th>{{ t('rules.name') }}</th><th>{{ t('rules.point') }}</th><th>{{ t('rules.kind') }}</th>
          <th>{{ t('rules.level') }}</th><th>{{ t('rules.state') }}</th><th>{{ t('rules.evaluated') }}</th><th><span class="sr-only">{{ t('rules.actions') }}</span></th>
        </tr></thead>
        <tbody>
          <tr v-for="rule in shown" :key="rule.id" :class="{ off: !rule.enabled }">
            <td>{{ rule.name }}<small v-if="rule.definition_locked" class="lock">{{ t('rules.locked') }}</small></td>
            <td>{{ rule.asset_name }} · {{ rule.point_name }}<small v-if="rule.partner_key" class="meta"> ↔ {{ rule.partner_key }}</small></td>
            <td>{{ t('kind.' + rule.kind) }}</td>
            <td>
              <select class="field" :value="rule.severity" :aria-label="t('rules.level') + ' ' + rule.name" :disabled="saving"
                      @change="ask(rule, { severity: ($event.target as HTMLSelectElement).value as 'warning' | 'critical' }); ($event.target as HTMLSelectElement).value = rule.severity">
                <option value="warning">{{ t('rules.severity.warning') }}</option><option value="critical">{{ t('rules.severity.critical') }}</option>
              </select>
            </td>
            <td>{{ rule.enabled ? t('rules.on') : t('rules.off') }}</td>
            <td class="num">{{ rule.last_evaluated_at ? siteDateTime(rule.last_evaluated_at, locale) : '—' }}</td>
            <td><button type="button" class="btn" :disabled="saving" @click="ask(rule, { enabled: !rule.enabled })">{{ rule.enabled ? t('rules.disable') : t('rules.enable') }}</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.rules { grid-column: 1 / -1; }
.warn { color: var(--alarm-medium); }
/* relative: the visually hidden header label is absolutely positioned and must stay inside the scroll box. */
.scroll { overflow-x: auto; position: relative; }
table { width: 100%; border-collapse: collapse; min-width: 760px; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid var(--line); vertical-align: middle; }
th { font-size: var(--fs-caption); color: var(--muted); font-weight: 500; }
tr.off td { color: var(--muted); }
.lock { display: block; font-size: var(--fs-caption); color: var(--muted); }
.confirm { display: grid; gap: 8px; background: var(--surface-2); border-bottom: 1px solid var(--line); }
.confirm p { margin: 0; }
.reason { display: grid; gap: 4px; max-width: 520px; }
.reason span { font-size: var(--fs-caption); color: var(--muted); }
.buttons { display: flex; gap: 8px; flex-wrap: wrap; }
</style>
