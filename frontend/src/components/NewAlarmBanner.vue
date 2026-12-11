<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { phrase, request } from '../workbench'
import { industrialPointLabel } from '../industrial-point-labels'
const props = defineProps<{ locale: string; actor?: { username: string; role: string } | null }>()
const emit = defineEmits<{ evidence: [event: any] }>()
const p = (zh: string, en: string, ru: string) => phrase(props.locale, zh, en, ru)
const fresh = ref<any[]>([]), collapsed = ref(false), failed = ref(false), sound = ref(false)
const aiReady = ref(false)
const current = computed(() => fresh.value[0])
const title = computed(() => current.value ? industrialPointLabel(current.value, props.locale) : '')
const kind = computed(() => current.value?.event_type === 'forecast' ? p('预测偏差超限', 'Forecast residual exceeded', 'Превышение ошибки прогноза') : ({
  missing: p('测量缺失', 'Missing measurement', 'Пропуск измерения'),
  above: p('超过上限', 'Above upper limit', 'Выше верхнего предела'),
  below: p('低于下限', 'Below lower limit', 'Ниже нижнего предела'),
  stale: p('采集超时', 'Collection overdue', 'Данные просрочены'),
}[current.value?.kind as string] ?? p('规则预警', 'Rule warning', 'Предупреждение правила')))
const sourceTime = computed(() => current.value?.trigger_position?.raw_time ?? current.value?.trigger_position?.observed_at ?? `#${current.value?.trigger_position?.sample_index ?? '—'}`)
let interval: ReturnType<typeof setInterval> | undefined, hide: ReturnType<typeof setTimeout> | undefined
let initialized = false, running = false, generation = 0, controller: AbortController | undefined
const seen = new Set<string>()
async function pollAi(item: any, token: number) {
  const language = props.locale
  try {
    const data = await request<any>(`assistant/analyses/?event=${item.event_type}-${item.id}&language=${language}`)
    if (token === generation && props.locale === language && current.value?.id === item.id && current.value?.event_type === item.event_type)
      aiReady.value = (data.analyses ?? []).some((row: any) => row.status === 'succeeded')
  } catch { if (token === generation && props.locale === language && current.value?.id === item.id) aiReady.value = false } // AI availability never changes alarm delivery.
}
let audio: AudioContext | undefined
async function toggleSound() {
  sound.value = !sound.value
  try { localStorage.setItem('boiler-alarm-sound', String(sound.value)) } catch { /* browser preference is optional */ }
  if (sound.value) { try { audio ??= new AudioContext(); await audio.resume() } catch { sound.value = false } }
}
async function beep() {
  if (!sound.value) return
  try {
    audio ??= new AudioContext(); await audio.resume()
    const oscillator = audio.createOscillator(), gain = audio.createGain()
    oscillator.frequency.value = 660; gain.gain.value = .06
    oscillator.connect(gain); gain.connect(audio.destination); oscillator.start(); oscillator.stop(audio.currentTime + .15)
  } catch { /* notification text remains available if audio is blocked */ }
}
async function poll() {
  if (running) return
  running = true; const token = generation
  controller = new AbortController()
  try {
    const [summary, rules, forecasts] = await Promise.all([
      request<any>('forecasting/summary/', undefined, { signal: controller.signal }),
      request<any>('alerts/episodes/?scope=all&limit=50', undefined, { signal: controller.signal }),
      request<any>('forecasting/episodes/?limit=50', undefined, { signal: controller.signal }),
    ])
    if (token !== generation) return
    const allowed = new Set((summary.sources ?? []).filter((source: any) => source.enabled && (source.nature === 'live' || source.nature === 'replay' && source.metadata?.notify === true)).map((source: any) => source.key))
    const origins = new Map((summary.sources ?? []).map((source: any) => [source.key, source.metadata?.replay_of]))
    const events = [...(rules.episodes ?? []).map((item: any) => ({ ...item, event_type: 'rule' })), ...(forecasts.episodes ?? []).map((item: any) => ({ ...item, event_type: 'forecast' }))]
      .map(item => ({ ...item, replay_of: origins.get(item.source_key) }))
    const added = events.filter(item => !seen.has(`${item.event_type}:${item.id}`) && allowed.has(item.source_key))
    events.forEach(item => seen.add(`${item.event_type}:${item.id}`))
    if (initialized && added.length) {
      aiReady.value = false
      fresh.value = [...added, ...fresh.value].slice(0, 100); collapsed.value = false
      clearTimeout(hide); hide = setTimeout(() => collapsed.value = true, 30000); void beep()
    }
    initialized = true; failed.value = false
    if (current.value) void pollAi(current.value, token)
  } catch { if (token === generation) failed.value = true }
  finally { running = false }
}
function close() { fresh.value = []; aiReady.value = false; clearTimeout(hide) }
watch(() => props.locale, () => { aiReady.value = false; if (current.value) void pollAi(current.value, generation) })
watch(() => [props.actor?.username, props.actor?.role], () => { generation++; controller?.abort(); initialized = false; seen.clear(); close(); void poll() })
onMounted(() => {
  try { sound.value = localStorage.getItem('boiler-alarm-sound') === 'true' } catch { /* default remains silent */ }
  void poll(); interval = setInterval(() => { if (!document.hidden) void poll() }, 3000)
})
onUnmounted(() => { generation++; controller?.abort(); clearInterval(interval); clearTimeout(hide); void audio?.close() })
</script>
<template>
  <section v-if="current" class="new-alarm" :class="{ collapsed }" data-new-alarm :data-event-id="current.id" :data-event-type="current.event_type">
    <div role="alert" aria-atomic="true"><strong>{{ collapsed ? p('最近新报警', 'Recent new alarm', 'Новое предупреждение') : p('新报警', 'NEW ALARM', 'НОВОЕ ПРЕДУПРЕЖДЕНИЕ') }} · {{ title }}</strong><span>{{ kind }} · {{ p('原始时间', 'Source time', 'Исходное время') }}: {{ sourceTime }}</span><small v-if="aiReady" data-ai-ready>{{ p('AI解读已就绪', 'AI explanation ready', 'AI-разбор готов') }}</small><small v-if="fresh.length > 1">{{ p('另有', 'Also', 'Ещё') }} {{ fresh.length - 1 }} {{ p('条', 'events', 'событий') }}</small></div>
    <div class="new-alarm-actions"><button v-if="aiReady" data-open-ai @click="emit('evidence', { ...current, open_ai: true })">{{ p('打开AI解读', 'Open AI explanation', 'Открыть AI-разбор') }}</button><button @click="emit('evidence', current)">{{ p('查看证据', 'View evidence', 'Проверить данные') }}</button><button :aria-pressed="sound" @click="toggleSound">{{ sound ? p('提示音：开', 'Sound: on', 'Звук: вкл.') : p('提示音：关', 'Sound: off', 'Звук: выкл.') }}</button><button @click="close">{{ p('关闭', 'Dismiss', 'Закрыть') }}</button></div>
  </section>
  <p v-else-if="failed" class="alarm-read-error" role="status">{{ p('新报警读取暂不可用', 'New alarm checks unavailable', 'Проверка новых предупреждений недоступна') }}</p>
</template>
<style scoped>
.new-alarm{display:flex;justify-content:space-between;gap:14px;align-items:center;padding:14px 18px;margin:0 0 14px;border:2px solid var(--warning,#edc782);border-radius:8px;background:var(--panel,#28241e);color:var(--text,#f2eee5)}.new-alarm>div:first-child{display:grid;gap:6px;min-width:0;overflow-wrap:anywhere}.new-alarm strong{font-size:15px}.new-alarm span,.new-alarm small{font-size:13px}.new-alarm-actions{display:flex;flex-wrap:wrap;gap:8px}.new-alarm button{cursor:pointer;min-height:36px;padding:6px 12px;border:1px solid currentColor;border-radius:5px;background:transparent;color:inherit;white-space:nowrap}.new-alarm button:focus-visible{outline:2px solid var(--cyan,#96bfff);outline-offset:3px}.new-alarm.collapsed{padding:8px 14px;border-width:1px}.new-alarm.collapsed span{display:none}.alarm-read-error{font-size:var(--fs-meta);color:var(--muted,#bbb);margin:8px 0}@media(max-width:800px){.new-alarm{align-items:stretch;flex-direction:column}}
</style>
