<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '../components/AppIcon.vue'
import { request } from '../workbench'
import { route, href, pages, legacyLink, type Page } from './router'
import { state, loadSession, setSources, chooseSource, openAssistant, openAuth, signOut, selectedSource, dataName, type SourceInfo } from './state'
import AssistantDrawer from './components/AssistantDrawer.vue'
import LoginDialog from './components/LoginDialog.vue'
import { noteAlarms, resetAlarmBaseline, setBaseTitle, type ReminderAlarm } from './alarm-notify'

const OverviewPage = defineAsyncComponent(() => import('./pages/OverviewPage.vue'))
const AlarmsPage = defineAsyncComponent(() => import('./pages/AlarmsPage.vue'))
const AssetsPage = defineAsyncComponent(() => import('./pages/AssetsPage.vue'))
const TrendsPage = defineAsyncComponent(() => import('./pages/TrendsPage.vue'))
const ControlPage = defineAsyncComponent(() => import('./pages/ControlPage.vue'))
const RecordsPage = defineAsyncComponent(() => import('./pages/RecordsPage.vue'))
const EvidencePage = defineAsyncComponent(() => import('./pages/EvidencePage.vue'))
const KnowledgePage = defineAsyncComponent(() => import('./pages/KnowledgePage.vue'))
const SystemPage = defineAsyncComponent(() => import('./pages/SystemPage.vue'))

const { t, locale } = useI18n()
const navOpen = ref(false)
const icons: Record<Page, string> = { overview: 'overview', alarms: 'events', assets: 'plant', trends: 'forecast', control: 'control', records: 'experiments', evidence: 'help', knowledge: 'graph', system: 'settings' }
const pageComponents: Record<Page, unknown> = { overview: OverviewPage, alarms: AlarmsPage, assets: AssetsPage, trends: TrendsPage, control: ControlPage, records: RecordsPage, evidence: EvidencePage, knowledge: KnowledgePage, system: SystemPage }
const main = computed(() => pageComponents[route.value.page])
let timer: ReturnType<typeof setInterval> | undefined
const MONITOR_MISSES = 3
const monitorDown = ref(false)
let monitorMisses = 0

async function refreshShell() {
  try {
    const data = await request<{ sources: SourceInfo[] }>('industrial/sources/')
    setSources(data.sources.filter(source => source.enabled !== false))
  } catch { /* the source list keeps its last value */ }
  state.sourcesLoaded = true
  try {
    // The newest active unacknowledged alarms also feed the reminders (tone, title flash, desktop notice).
    const alarms = await request<{ alarms: ReminderAlarm[]; counts: { active_unacknowledged: number } }>('alerts/unified/?state=active_unacknowledged&limit=50')
    state.unacknowledged = alarms.counts.active_unacknowledged
    noteAlarms(alarms.alarms, {
      title: count => t('reminder.flash', { n: count }),
      body: alarm => [dataName(alarm.asset?.name, locale.value), dataName(alarm.point?.name, locale.value), alarm.kind ? t('kind.' + alarm.kind) : alarm.name].filter(Boolean).join(' · '),
    })
  } catch { /* keep last count */ }
  try {
    // Rule alarms are raised by a separate monitor process. If it stops, the alarm list silently stops growing, so say so.
    // Several misses in a row are required: a restart leaves the heartbeat stale for a few seconds.
    const health = await request<{ alerts?: { status?: string } }>('ops/health/')
    monitorMisses = health.alerts?.status === 'ready' ? 0 : monitorMisses + 1
    monitorDown.value = monitorMisses >= MONITOR_MISSES
  } catch { /* an unreachable server is reported by the pages themselves; keep the last state */ }
}

function setLanguage(value: string) {
  locale.value = value
  document.documentElement.lang = value
  try { localStorage.setItem('steamlab-language', value) } catch { /* convenience only */ }
}

watch(() => route.value.page, () => { navOpen.value = false })
// The browser tab title follows the interface language.
watch(locale, () => setBaseTitle(t('app.name')), { immediate: true })
// Signing in or out changes which alarms are visible; that is not a new alarm.
watch(() => state.user?.username, () => { resetAlarmBaseline(); void refreshShell() })
onMounted(async () => {
  await loadSession()
  await refreshShell()
  timer = setInterval(() => { if (!document.hidden) void refreshShell() }, 15000)
})
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <a class="skip" href="#main">{{ t('app.skip') }}</a>
  <div class="shell" :class="{ 'with-drawer': state.assistantOpen, 'monitor-warn': monitorDown }">
    <header class="topbar">
      <button type="button" class="btn ghost menu" :aria-label="t('nav.menu')" :aria-expanded="navOpen" aria-controls="v2-nav" @click="navOpen = !navOpen"><Icon name="menu" /></button>
      <a class="brand" :href="href('overview')"><Icon name="flame" :size="20" /><span>{{ t('app.name') }}</span></a>

      <label class="source">
        <span class="sr-only">{{ t('header.source') }}</span>
        <Icon name="data" :size="16" />
        <select class="field" :value="state.source" @change="chooseSource(($event.target as HTMLSelectElement).value)">
          <option v-for="source in state.sources" :key="source.key" :value="source.key">{{ dataName(source.name, locale) }}</option>
        </select>
      </label>
      <!-- Data nature lives in its own label so it is never cut off by the selector width. -->
      <span v-if="selectedSource" class="plant-off" data-v2-nature>{{ t('header.nature.' + selectedSource.nature) }}<template v-if="selectedSource.nature !== 'live'"> · {{ t('header.plantNotConnected') }}</template></span>

      <a v-if="monitorDown" class="monitor-down" :href="href('system')" :title="t('header.monitorDownHint')" role="alert" data-v2-monitor-down>
        <Icon name="events" :size="16" /><span>{{ t('header.monitorDown') }}</span>
      </a>

      <div class="actions">
        <a class="btn alarm-count" :class="{ hot: state.unacknowledged > 0 }" :href="href('alarms', { state: 'active_unacknowledged' })">
          <Icon name="events" :size="18" /><span>{{ t('header.alarms') }}</span><b class="num">{{ state.unacknowledged }}</b>
        </a>
        <button type="button" class="btn assistant" :aria-label="t('header.assistant')" :aria-pressed="state.assistantOpen" @click="state.assistantOpen ? (state.assistantOpen = false) : openAssistant('')">
          <Icon name="robot" :size="18" /><span>{{ t('header.assistant') }}</span>
        </button>
        <label class="lang">
          <span class="sr-only">{{ t('header.language') }}</span>
          <select class="field" :value="locale" @change="setLanguage(($event.target as HTMLSelectElement).value)">
            <option value="zh">中文</option><option value="en">EN</option><option value="ru">RU</option>
          </select>
        </label>
        <template v-if="state.sessionLoaded">
          <button v-if="!state.user" type="button" class="btn" @click="openAuth('login')">{{ t('header.signIn') }}</button>
          <span v-else class="account">
            <span class="who">{{ state.user.username }}<small>{{ t('header.roles.' + state.user.role) }}</small></span>
            <button type="button" class="btn ghost" @click="signOut">{{ t('header.signOut') }}</button>
          </span>
        </template>
      </div>
    </header>

    <nav id="v2-nav" class="nav" :class="{ open: navOpen }" :aria-label="t('app.name')">
      <a v-for="page in pages" :key="page" :href="href(page)" :aria-current="route.page === page ? 'page' : undefined" :class="{ current: route.page === page, system: page === 'system' }">
        <Icon :name="icons[page]" :size="18" /><span>{{ t('nav.' + page) }}</span>
      </a>
      <a class="legacy" :href="legacyLink[route.page]"><Icon name="external" :size="16" />{{ t('nav.legacy') }}</a>
    </nav>
    <div v-if="navOpen" class="scrim" aria-hidden="true" @click="navOpen = false"></div>

    <main id="main" class="main" tabindex="-1">
      <!-- First run: no account exists yet. The server accepts the first administrator only from the computer running the platform. -->
      <p v-if="state.setupRequired && !state.user" class="setup-needed" :class="{ 'before-bleed': route.page === 'overview' }" role="status" data-v2-setup>
        <Icon name="settings" :size="18" /><span>{{ t('setup.required') }}</span>
        <button type="button" class="btn primary" @click="openAuth('setup')">{{ t('setup.open') }}</button>
      </p>
      <component :is="main" :key="route.page + ':' + state.source" />
    </main>

    <AssistantDrawer v-if="state.assistantOpen" />
  </div>
  <LoginDialog v-if="state.loginOpen" />
</template>

<style scoped>
.skip { position: absolute; left: -9999px; }
.skip:focus { left: 12px; top: 8px; z-index: 50; background: var(--surface); padding: 8px 12px; border-radius: var(--radius); }
.shell { display: grid; grid-template-columns: var(--nav-w) minmax(0, 1fr); grid-template-rows: var(--header-h) minmax(0, 1fr); min-height: 100vh; }
.shell.with-drawer { grid-template-columns: var(--nav-w) minmax(0, 1fr) var(--drawer-w); }
.topbar { grid-column: 1 / -1; display: flex; align-items: center; gap: 12px; padding: 0 16px; background: var(--surface); border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 20; }
.menu { display: none; }
.brand { display: flex; align-items: center; gap: 8px; color: var(--text); text-decoration: none; font-weight: 600; white-space: nowrap; }
.source { display: flex; align-items: center; gap: 6px; color: var(--text-2); min-width: 0; margin-left: 12px; }
.source select { max-width: 320px; min-width: 0; }
.plant-off { font-size: var(--fs-meta); color: var(--muted); border: 1px dashed var(--line-strong); border-radius: var(--radius-sm); padding: 2px 8px; white-space: nowrap; }
.monitor-down { display: flex; align-items: center; gap: 6px; min-width: 0; padding: 4px 10px; border-radius: var(--radius-sm); background: var(--alarm-high); color: var(--text-strong); font-size: var(--fs-meta); font-weight: 600; text-decoration: none; white-space: nowrap; }
.monitor-down span { overflow: hidden; text-overflow: ellipsis; }
.monitor-down svg { flex: none; }
.actions { margin-left: auto; display: flex; align-items: center; gap: 8px; }
.alarm-count { text-decoration: none; color: var(--text); }
.alarm-count b { min-width: 20px; text-align: center; }
.alarm-count.hot { border-color: var(--alarm-high); color: var(--text); }
.alarm-count.hot b { color: var(--alarm-high); }
.assistant[aria-pressed="true"] { background: var(--accent-soft); border-color: var(--accent); }
.account { display: flex; align-items: center; gap: 4px; }
.who { display: grid; line-height: 1.2; font-size: var(--fs-meta); max-width: 140px; white-space: nowrap; }
.who, .who small { overflow: hidden; text-overflow: ellipsis; }
.account .btn { white-space: nowrap; }
.who small { color: var(--muted); font-size: var(--fs-caption); }
.nav { background: var(--surface); border-right: 1px solid var(--line); padding: 12px 8px; display: flex; flex-direction: column; gap: 2px; position: sticky; top: var(--header-h); height: calc(100vh - var(--header-h)); }
.nav a { display: flex; align-items: center; gap: 10px; padding: 9px 12px; border-radius: var(--radius); color: var(--text-2); text-decoration: none; min-height: 40px; }
.nav a:hover { background: var(--surface-2); color: var(--text); }
.nav a.current { background: var(--accent-soft); color: var(--text); box-shadow: inset 3px 0 0 var(--accent); }
.nav a.system { margin-top: auto; }
.nav a.legacy { font-size: var(--fs-meta); color: var(--muted); }
.main { padding: 20px 24px 40px; min-width: 0; outline: none; }
.scrim { display: none; }
.setup-needed { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin: 0 0 16px; padding: 12px 14px; border: 1px solid var(--accent); border-radius: var(--radius); background: var(--accent-soft); }
.setup-needed span { flex: 1 1 260px; }
/* The overview pulls itself up by the main padding to fill the screen; keep the notice clear of it. */
.setup-needed.before-bleed { margin-bottom: 36px; }

@media (max-width: 1279px) {
  .shell.with-drawer { grid-template-columns: var(--nav-w) minmax(0, 1fr); }
}
@media (max-width: 1100px) {
  /* Labels stay in the accessibility tree; only their visible text is removed. */
  .actions .btn span { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  .source svg { display: none; }
}
@media (max-width: 900px) {
  .shell { --header-h: 104px; }
  .shell.monitor-warn { --header-h: 140px; }
  .shell, .shell.with-drawer { grid-template-columns: minmax(0, 1fr); }
  .shell { grid-template-rows: auto minmax(0, 1fr); }
  .topbar { flex-wrap: wrap; height: auto; min-height: var(--header-h); padding-block: 6px; row-gap: 6px; }
  .menu { display: inline-flex; }
  .brand span { display: none; }
  /* Second row: source selector plus the "plant not connected" label, which wraps instead of overflowing. */
  .source { order: 10; margin-left: 0; flex: 1 1 180px; min-width: 0; max-width: 100%; }
  /* Long source names must not widen the row: the select keeps the row's width and clips its text. */
  .source select { max-width: 100%; width: 100%; min-width: 0; text-overflow: ellipsis; }
  .plant-off { order: 11; flex: 0 1 auto; max-width: 42%; white-space: normal; line-height: 1.25; font-size: var(--fs-caption); }
  /* Third row on narrow screens: the warning takes the full width so it is never clipped. */
  .monitor-down { order: 12; flex: 1 1 100%; justify-content: center; }
  .account .who { display: none; }
  .nav { position: fixed; left: 0; top: var(--header-h); bottom: 0; width: 260px; height: auto; z-index: 30; transform: translateX(-100%); transition: transform .16s; }
  .nav.open { transform: none; }
  .scrim { display: block; position: fixed; inset: var(--header-h) 0 0 0; background: var(--scrim); z-index: 25; }
  .main { padding: 16px; }
}
@media (max-width: 520px) {
  .topbar { gap: 6px; padding: 0 8px; }
  /* The native arrow sits inside the content box: leave room for "中文" plus the arrow (64 px cut it off). */
  .lang select { width: 84px; padding-left: 8px; padding-right: 4px; }
  .actions { gap: 4px; }
}
</style>
