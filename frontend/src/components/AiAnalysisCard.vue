<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import TrendChart from './TrendChart.vue'
import { phrase, request } from '../workbench'

const props = defineProps<{ locale: string; eventType: 'rule' | 'forecast'; episodeId: number; actor?: { username: string; role: string } | null }>()
const p = (zh: string, en: string, ru: string) => phrase(props.locale, zh, en, ru)
const rows = ref<any[]>([]), loading = ref(true), failed = ref(false), busy = ref(false), enabled = ref(false), configured = ref(false)
const message = ref(''), focused = ref<number | null>(null)
const current = computed(() => rows.value[0] ?? null)
const result = computed(() => current.value?.status === 'succeeded' ? current.value.response : null)
const canRequest = computed(() => !!props.actor && ['operator', 'admin'].includes(props.actor.role))
const language = computed(() => ['zh', 'en', 'ru'].includes(props.locale) ? props.locale : 'en')
const eventKey = computed(() => `${props.eventType}-${props.episodeId}`)
const statusText = computed(() => {
  if (failed.value) return p('AI解读读取失败，可重试；事件证据仍可查看。', 'AI results could not be read. Retry; event evidence remains available.', 'Не удалось прочитать AI-разбор. Повторите; данные события доступны.')
  if (!configured.value) return p('尚未配置DeepSeek，请联系管理员。', 'DeepSeek is not configured. Contact an administrator.', 'DeepSeek не настроен. Обратитесь к администратору.')
  if (!enabled.value) return p('AI解读已关闭。', 'AI explanations are disabled.', 'AI-разбор отключён.')
  if (current.value?.status === 'queued') return p('等待AI分析。', 'Waiting for AI analysis.', 'Ожидание AI-анализа.')
  if (current.value?.status === 'running') return p('正在分析事件证据。', 'Analysing event evidence.', 'Анализ данных события.')
  if (current.value && current.value.status !== 'succeeded') return p('AI解读暂不可用。', 'AI explanation is unavailable.', 'AI-разбор временно недоступен.')
  return p('尚无当前语言的AI解读。', 'No AI explanation in this language yet.', 'AI-разбора на этом языке пока нет.')
})
const errorText = computed(() => {
  const code = current.value?.error_code
  if (code === 'http_401') return p('密钥无效，请管理员检查配置。', 'Invalid API key. Ask an administrator to check it.', 'Неверный ключ API. Проверьте настройки.')
  if (code === 'http_402') return p('API余额不足。', 'API balance is insufficient.', 'Недостаточный баланс API.')
  if (code === 'daily_cap') return p('已达每日调用上限。', 'The daily call limit was reached.', 'Достигнут суточный лимит запросов.')
  if (code === 'invalid_output') return p('输出未通过证据校验，内容未显示。', 'The output failed evidence checks and is not displayed.', 'Ответ не прошёл проверку данных и не показан.')
  return code ? p('请稍后重试或请管理员查看服务状态。', 'Retry later or ask an administrator to check the service.', 'Повторите позже или проверьте состояние службы.') : ''
})
const snapshot = computed<any[]>(() => current.value?.evidence_window?.values ?? [])
const cursor = computed(() => focused.value == null ? undefined : Math.max(0, snapshot.value.findIndex(row => row[0] === focused.value)))
const series = computed(() => [{ name: p('事件证据快照', 'Event evidence snapshot', 'Снимок данных события'), values: snapshot.value.map(row => row[2] === 'good' ? row[1] : null), color: '#8db7ef' }])
const category = (value: string) => ({ measurement: p('测量与采集', 'Measurement', 'Измерение'), process: p('工艺过程', 'Process', 'Процесс'), model: p('模型', 'Model', 'Модель'), data_source: p('数据源', 'Data source', 'Источник данных') }[value] ?? value)
let generation = 0, controller: AbortController | undefined, timer: ReturnType<typeof setInterval> | undefined
async function load(background = false) {
  if (!props.episodeId) return
  const token = ++generation
  controller?.abort(); controller = new AbortController()
  if (!background) loading.value = true
  try {
    const data = await request<any>(`assistant/analyses/?event=${eventKey.value}&language=${language.value}`, undefined, { signal: controller.signal })
    if (token !== generation) return
    rows.value = data.analyses ?? []; enabled.value = data.enabled; configured.value = data.configured; failed.value = false
  } catch { if (token === generation) failed.value = true }
  finally { if (token === generation) loading.value = false }
}
async function analyse() {
  const token = generation, key = eventKey.value, lang = language.value
  busy.value = true; message.value = ''
  try {
    await request('assistant/analyses/', { event: key, language: lang })
    if (token === generation && key === eventKey.value && lang === language.value) await load()
  } catch { message.value = p('未能提交分析，请检查权限或稍后重试。', 'Could not queue analysis. Check access or retry later.', 'Не удалось поставить анализ в очередь. Проверьте доступ.') }
  finally { busy.value = false }
}
async function feedback(rating: string) {
  if (!current.value) return
  busy.value = true
  try {
    await request(`assistant/analyses/${current.value.id}/feedback/`, { rating, comment: '' })
    message.value = p('反馈已记录。', 'Feedback recorded.', 'Отзыв сохранён.')
  } catch { message.value = p('反馈未能保存，请重试。', 'Feedback could not be saved. Retry.', 'Не удалось сохранить отзыв. Повторите.') }
  finally { busy.value = false }
}
function locate(path: string) {
  const position = current.value?.evidence_positions?.[path]
  focused.value = typeof position === 'number' ? position : null
}
watch(() => [eventKey.value, language.value, props.actor?.username, props.actor?.role], () => { rows.value = []; focused.value = null; message.value = ''; void load() })
onMounted(() => { void load(); timer = setInterval(() => { if (!document.hidden && !busy.value) void load(true) }, 4000) })
onUnmounted(() => { generation++; controller?.abort(); clearInterval(timer) })
</script>

<template>
  <section class="ai-analysis-card" data-ai-analysis :aria-busy="loading">
    <a v-if="canRequest" class="primary-button" data-agent-open :href="`#/workspace/assistant?event=${eventType}:${episodeId}`">{{p('询问运维助手','Ask operations assistant','Спросить помощника')}}</a>
    <header><h4>{{ p('AI解读', 'AI explanation', 'AI-разбор') }} · DeepSeek</h4><span>{{ p('待人工复核', 'Human review required', 'Нужна проверка человеком') }}</span></header>
    <p class="ai-disclaimer">{{ p('由DeepSeek生成，可能有误，需人工复核；不参与报警判定。', 'Generated by DeepSeek; it may be wrong and needs human review. It does not decide alarms.', 'Создано DeepSeek; возможны ошибки, нужна проверка человеком. Не определяет тревоги.') }}</p>
    <p v-if="loading && !current" role="status">{{ p('正在读取AI解读…', 'Loading AI explanation…', 'Загрузка AI-разбора…') }}</p>
    <template v-if="result">
      <p class="ai-summary">{{ result.summary }}</p>
      <h5>{{ p('观察与证据', 'Observations and evidence', 'Наблюдения и данные') }}</h5>
      <ul><li v-for="(observation, i) in result.observations" :key="i">{{ observation.text }}<div class="ai-references"><button v-for="path in observation.evidence" :key="path" type="button" @click="locate(path)">{{ path }} = {{ JSON.stringify(current.evidence_values?.[path]) }} · {{ p('定位触发点', 'Locate trigger', 'Найти начало') }}</button></div></li></ul>
      <div v-if="focused !== null && snapshot.length" class="ai-evidence-chart"><p>{{ p('分析时保存的证据快照', 'Evidence snapshot saved at analysis time', 'Снимок данных на момент анализа') }} · #{{ focused }}</p><TrendChart :series="series" :labels="snapshot.map(row => String(row[0]))" :x-values="snapshot.map((row,i) => typeof row[0] === 'number' ? row[0] : i)" :cursor="cursor" :height="190" :locale="locale" :unit="current.evidence_window?.unit === 'unknown' ? p('原始单位未注明', 'Original unit unspecified', 'Исходная единица не указана') : current.evidence_window?.unit" :x-label="p('证据位置', 'Evidence position', 'Позиция данных')" /></div>
      <h5>{{ p('可能原因', 'Possible causes', 'Возможные причины') }}</h5>
      <ul><li v-for="(cause,i) in result.possible_causes" :key="i"><span class="ai-unverified">{{ category(cause.category) }} · {{ p('待核实', 'Unverified', 'Не проверено') }}</span> {{ cause.text }}</li></ul>
      <h5>{{ p('建议人工核查', 'Suggested human checks', 'Рекомендуемые проверки') }}</h5><ul><li v-for="(check,i) in result.recommended_checks" :key="i">{{ check }}</li></ul>
      <h5>{{ p('局限', 'Limitations', 'Ограничения') }}</h5><ul><li v-for="(limit,i) in result.limitations" :key="i">{{ limit }}</li></ul>
      <p class="ai-meta">{{ current.model_name }} · {{ current.finished_at }} · {{ current.language.toUpperCase() }} · {{ p('模型自评置信程度，未经校准', 'Model confidence, not calibrated', 'Самооценка уверенности без калибровки') }}: {{ ({ low:p('低','Low','Низкая'), medium:p('中','Medium','Средняя'), high:p('高','High','Высокая') } as Record<string,string>)[result.confidence] }}</p>
      <div v-if="actor" class="ai-actions"><button :disabled="busy" @click="feedback('useful')">{{ p('有用', 'Useful', 'Полезно') }}</button><button :disabled="busy" @click="feedback('not_useful')">{{ p('无用', 'Not useful', 'Не полезно') }}</button></div>
    </template>
    <template v-else-if="!loading"><p role="status">{{ statusText }}</p><p v-if="errorText">{{ errorText }}</p></template>
    <details v-if="actor?.role === 'admin' && current?.status === 'failed_validation'" data-ai-diagnostics><summary>{{ p('校验诊断','Validation diagnostics','Диагностика проверки') }}</summary><ul><li v-for="(attempt,i) in current.validation?.attempts ?? []" :key="i">{{ p('校验项','Checks','Проверки') }}: {{ attempt.errors?.join(', ') }}</li></ul></details>
    <div class="ai-actions"><button v-if="canRequest" :disabled="busy || !enabled || !configured || ['queued','running'].includes(current?.status)" @click="analyse">{{ result ? p('重新分析','Analyse again','Повторить анализ') : p('生成当前语言解读','Generate in this language','Создать разбор на этом языке') }}</button><button type="button" :disabled="loading" @click="load()">{{ p('刷新', 'Refresh', 'Обновить') }}</button></div>
    <p v-if="message" role="status">{{ message }}</p>
  </section>
</template>

<style scoped>
.ai-analysis-card{margin-top:20px;padding:18px;border:1px solid var(--border,#484c52);border-radius:8px;background:var(--panel,#202328);color:var(--text,#e5e8ec);font-size:14px;line-height:1.7;overflow-wrap:anywhere}.ai-analysis-card header{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap}.ai-analysis-card h4{margin:0;font-size:16px}.ai-analysis-card h5{margin:16px 0 6px;font-size:14px}.ai-analysis-card header>span,.ai-disclaimer,.ai-meta{color:var(--muted,#b5bdc7);font-size:13px}.ai-analysis-card p{margin:9px 0}.ai-analysis-card ul{padding-left:22px;margin:6px 0}.ai-analysis-card li{margin:8px 0}.ai-summary{font-weight:600}.ai-actions,.ai-references{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}.ai-analysis-card button{min-height:44px;padding:8px 12px;max-width:100%;white-space:normal;overflow-wrap:anywhere;text-align:left;background:var(--bg,#171b20);color:inherit;border:1px solid var(--border,#58616e);border-radius:5px;cursor:pointer}.ai-analysis-card button:disabled{opacity:.55;cursor:default}.ai-analysis-card button:focus-visible{outline:2px solid var(--cyan,#9ecaff);outline-offset:3px}.ai-unverified{font-size:var(--fs-meta);color:var(--muted,#b5bdc7)}.ai-evidence-chart{margin-top:12px;min-width:0}@media(max-width:480px){.ai-analysis-card{padding:12px}.ai-meta{font-size:var(--fs-meta)}}
</style>
