<script setup lang="ts">
// L4 support view: service health, backup, site information, assistant status and the signed-in account.
// Administrators manage accounts here (moved 2026-11-08); editing site settings stays in the previous interface for now.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '../../components/AppIcon.vue'
import { request } from '../../workbench'
import { state, openAuth } from '../state'
import { legacyLink } from '../router'
import { siteDateTime, value as fmt } from '../format'
import { reminder, setSound, setDesktop, unlockAudio, playTone } from '../alarm-notify'
import RulesPanel from '../components/RulesPanel.vue'
import AccountsPanel from '../components/AccountsPanel.vue'
import PasswordForm from '../components/PasswordForm.vue'
import Explain from '../components/Explain.vue'

type Service = { status: string; heartbeat_at?: string | null; engine?: string; queue?: { queued: number; running: number; failed: number } }
type Health = { status: string; web: Service; database: Service; worker: Service; alerts: Service; trainer: Service; assistant: Service
  queue: { queued: number; running: number; failed: number }; last_backup: { status: string; created_at: string | null; checked_at: string | null } }
type Settings = { site_name: string; site_description: string; refresh_interval_seconds: number }
type Assistant = { enabled: boolean; configured: boolean; today_calls: number; estimated_cost_usd: string }
type SiteMode = { factory_mode: boolean; https: boolean; lan_access: boolean; public_link_allowed: boolean }

const { t, locale } = useI18n()
const health = ref<Health | null>(null), settings = ref<Settings | null>(null), assistant = ref<Assistant | null>(null), failed = ref(false)
const siteMode = ref<SiteMode | null>(null)
const changingPassword = ref(false), passwordChanged = ref(false)
const services = ['web', 'database', 'worker', 'alerts', 'trainer', 'assistant'] as const
const known = ['ready', 'degraded', 'unavailable', 'disabled', 'stopped']
const key = (status?: string) => known.includes(status ?? '') ? status! : 'unknown'
let timer: ReturnType<typeof setInterval> | undefined

async function load() {
  const [h, s, a, m] = await Promise.allSettled([request<Health>('ops/health/'), request<Settings>('ops/settings/'), request<Assistant>('assistant/status/'), request<SiteMode>('ops/site-mode/')])
  if (m.status === 'fulfilled') siteMode.value = m.value
  if (h.status === 'fulfilled') health.value = h.value
  if (s.status === 'fulfilled') settings.value = s.value
  if (a.status === 'fulfilled') assistant.value = a.value
  failed.value = h.status === 'rejected'
}
const backupKnown = computed(() => health.value?.last_backup && health.value.last_backup.status !== 'none')
const toneBlocked = ref(false)
function testTone() { unlockAudio(); setTimeout(() => { toneBlocked.value = !playTone(true) }, 60) }
onMounted(() => { void load(); timer = setInterval(() => { if (!document.hidden) void load() }, 15000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="system">
    <header class="page-head"><h1>{{ t('system.title') }}</h1></header>
    <p v-if="failed" class="meta warn" role="status">{{ t('overview.loadFailed') }}</p>

    <div class="grid">
      <section v-if="health" class="panel">
        <div class="panel-head"><h2>{{ t('system.services') }}</h2><span :class="['svc', key(health.status)]">{{ t('system.overall') }}{{ locale === 'zh' ? '：' : ': ' }}{{ t('system.state.' + key(health.status)) }}</span></div>
        <ul class="list">
          <li v-for="name in services" :key="name">
            <span>{{ t('system.service.' + name) }}</span>
            <span :class="['svc', key(health[name]?.status)]"><span class="dot" aria-hidden="true"></span>{{ t('system.state.' + key(health[name]?.status)) }}</span>
          </li>
        </ul>
        <!-- The temporary read-only link reports service states only: no queue or database engine. -->
        <p v-if="health.queue" class="panel-body meta">{{ t('system.queue', { q: health.queue.queued, r: health.queue.running, f: health.queue.failed }) }} · {{ t('system.engine') }} {{ health.database?.engine ?? '—' }}</p>
      </section>

      <section v-if="health" class="panel">
        <div class="panel-head"><h2>{{ t('system.backup') }}</h2></div>
        <dl v-if="backupKnown" class="panel-body facts">
          <div><dt>{{ t('system.backupCreated') }}</dt><dd class="num">{{ siteDateTime(health.last_backup.created_at, locale) }}</dd></div>
          <div><dt>{{ t('system.backupChecked') }}</dt><dd class="num">{{ siteDateTime(health.last_backup.checked_at, locale) }}</dd></div>
        </dl>
        <p v-else class="panel-body meta">{{ t('system.backupNone') }}</p>
      </section>

      <section v-if="assistant" class="panel">
        <div class="panel-head"><h2>{{ t('system.assistant') }}</h2></div>
        <dl class="panel-body facts">
          <div><dt>{{ t('system.liveCalls') }}</dt><dd>{{ assistant.enabled ? t('system.on') : t('system.off') }}</dd></div>
          <div><dt>&nbsp;</dt><dd>{{ assistant.configured ? t('system.configured') : t('system.notConfigured') }}</dd></div>
          <div class="wide"><dt>&nbsp;</dt><dd class="meta">{{ t('system.today', { n: assistant.today_calls, c: fmt(Number(assistant.estimated_cost_usd), locale, 4) }) }}</dd></div>
        </dl>
      </section>

      <section v-if="settings" class="panel">
        <div class="panel-head"><h2>{{ t('system.site') }}</h2><a class="btn ghost" :href="legacyLink.system"><Icon name="external" :size="16" />{{ t('system.editOld') }}</a></div>
        <dl class="panel-body facts">
          <div><dt>{{ t('system.siteName') }}</dt><dd>{{ settings.site_name || t('system.notSet') }}</dd></div>
          <div><dt>{{ t('system.refresh') }}</dt><dd>{{ t('system.seconds', { n: settings.refresh_interval_seconds }) }}</dd></div>
          <div class="wide"><dt>{{ t('system.siteDesc') }}</dt><dd>{{ settings.site_description || t('system.notSet') }}</dd></div>
          <div v-if="siteMode" class="wide" data-v2-site-mode><dt>{{ t('system.mode') }}</dt><dd>{{ siteMode.factory_mode ? t('system.factoryOn') : t('system.factoryOff') }} · {{ siteMode.public_link_allowed ? t('system.linkAllowed') : t('system.linkDisabled') }}<template v-if="siteMode.https"> · HTTPS</template></dd></div>
        </dl>
      </section>

      <section class="panel" data-v2-reminders>
        <div class="panel-head"><h2>{{ t('reminder.title') }}</h2></div>
        <div class="panel-body toggles">
          <label><input type="checkbox" :checked="reminder.sound" @change="setSound(($event.target as HTMLInputElement).checked)" /> {{ t('reminder.sound') }}</label>
          <label v-if="reminder.permission !== 'unsupported'"><input type="checkbox" :checked="reminder.desktop" :disabled="reminder.permission === 'denied'"
                 @change="setDesktop(($event.target as HTMLInputElement).checked)" /> {{ t('reminder.desktop') }}</label>
          <p v-if="reminder.permission === 'denied'" class="meta warn">{{ t('reminder.denied') }}</p>
          <p v-if="reminder.permission === 'unsupported'" class="meta">{{ t('reminder.unsupported') }}</p>
          <div><button type="button" class="btn" @click="testTone">{{ t('reminder.test') }}</button></div>
          <p v-if="toneBlocked" class="meta warn" role="status">{{ t('reminder.blocked') }}</p>
          <Explain><p>{{ t('reminder.note') }}</p></Explain>
          <p v-if="reminder.lastAt" class="meta num">{{ t('reminder.last', { n: reminder.lastCount, t: siteDateTime(reminder.lastAt.toISOString(), locale) }) }}</p>
        </div>
      </section>

      <section class="panel">
        <div class="panel-head"><h2>{{ t('system.account') }}</h2></div>
        <dl class="panel-body facts">
          <div><dt>{{ t('login.username') }}</dt><dd>{{ state.user?.username ?? t('header.guest') }}</dd></div>
          <div><dt>{{ t('system.role') }}</dt><dd>{{ state.user ? t('header.roles.' + state.user.role) : '—' }}</dd></div>
        </dl>
        <div v-if="!state.user" class="panel-body buttons" data-v2-account-guest>
          <button type="button" class="btn primary" @click="openAuth(state.setupRequired ? 'setup' : 'login')">{{ state.setupRequired ? t('setup.open') : t('header.signIn') }}</button>
          <button v-if="!state.setupRequired" type="button" class="btn" @click="openAuth('register')">{{ t('login.toRegister') }}</button>
        </div>
        <template v-else>
          <div v-if="!changingPassword" class="panel-body buttons">
            <button type="button" class="btn" data-v2-password-open @click="changingPassword = true; passwordChanged = false">{{ t('password.open') }}</button>
          </div>
          <div v-else class="panel-body"><PasswordForm mode="own" @done="changingPassword = false; passwordChanged = true" @cancel="changingPassword = false" /></div>
          <p v-if="passwordChanged" class="panel-body ok" role="status" data-v2-password-done>{{ t('password.done') }}</p>
          <p v-if="state.user.role !== 'admin'" class="panel-body meta">{{ t('system.manageUsers') }}</p>
        </template>
      </section>

      <AccountsPanel v-if="state.user?.role === 'admin'" :key="state.user.username" />
      <RulesPanel v-if="state.user?.role === 'admin'" />
    </div>
  </div>
</template>

<style scoped>
.system { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; max-width: 1300px; }
.warn { color: var(--alarm-medium); }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: 16px; align-items: start; }
.list { list-style: none; margin: 0; padding: 0; }
.list li { display: flex; justify-content: space-between; gap: 12px; padding: 10px 16px; border-bottom: 1px solid var(--line); }
.svc { display: inline-flex; align-items: center; gap: 6px; font-size: var(--fs-meta); }
.dot { width: 8px; height: 8px; border-radius: 50%; background: var(--text-2); }
.svc.unavailable, .svc.stopped, .svc.unknown, .svc.disabled { color: var(--stale); }
.svc.unavailable .dot, .svc.stopped .dot, .svc.unknown .dot, .svc.disabled .dot { background: transparent; border: 1.5px dashed var(--stale); }
.svc.degraded { color: var(--alarm-medium); }
.svc.degraded .dot { background: var(--alarm-medium); }
.facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 0; }
.facts div { background: var(--surface-2); border-radius: var(--radius); padding: 6px 10px; min-width: 0; }
.facts .wide { grid-column: 1 / -1; }
.toggles { display: grid; gap: 8px; }
.toggles p { margin: 0; }
.buttons { display: flex; flex-wrap: wrap; gap: 8px; }
.ok { background: var(--accent-soft); }
.toggles label { display: flex; align-items: center; gap: 8px; min-height: 32px; }
dt { font-size: var(--fs-caption); color: var(--muted); }
dd { margin: 0; overflow-wrap: anywhere; }
</style>
