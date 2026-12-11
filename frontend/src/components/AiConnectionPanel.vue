<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { phrase, request } from '../workbench'
const props = defineProps<{ locale: string; actor?: { username: string; role: string } | null }>()
const p = (zh: string, en: string, ru: string) => phrase(props.locale, zh, en, ru)
const data = ref<any>(null), failed = ref(false), busy = ref(false), message = ref('')
const admin = computed(() => props.actor?.role === 'admin')
const testState = computed(() => ({ queued:p('连接测试已排队','Connection test queued','Проверка в очереди'), running:p('正在测试连接','Testing connection','Проверка соединения'), succeeded:p('连接测试成功','Connection test succeeded','Соединение проверено'), failed:p('连接测试失败','Connection test failed','Ошибка соединения'), failed_validation:p('测试响应无效','Invalid test response','Неверный ответ проверки'), skipped_cap:p('已达到每日上限','Daily limit reached','Суточный лимит достигнут') } as Record<string,string>)[data.value?.connection_test?.status] ?? '')
let timer: ReturnType<typeof setInterval> | undefined, generation = 0, controller: AbortController | undefined
async function load() {
  const token = ++generation; controller?.abort(); controller = new AbortController()
  try { const result = await request('assistant/status/', undefined, { signal: controller.signal }); if (token === generation) { data.value = result; failed.value = false } }
  catch { if (token === generation) failed.value = true }
}
async function action(kind: 'settings' | 'test-connection') {
  busy.value = true; message.value = ''
  try { await request(`assistant/${kind}/`, kind === 'settings' ? { enabled: !data.value.enabled } : {}); await load() }
  catch { message.value = p('操作未完成，请检查管理员权限、配置或每日上限。','Action failed. Check administrator access, configuration, and daily limit.','Действие не выполнено. Проверьте доступ, настройки и суточный лимит.') }
  finally { busy.value = false }
}
onMounted(() => { void load(); timer = setInterval(() => { if (!document.hidden && !busy.value) void load() }, 5000) })
onUnmounted(() => { generation++; controller?.abort(); clearInterval(timer) })
</script>
<template>
  <article class="ai-connection-panel" data-ai-connection>
    <header><h4>DeepSeek</h4><span>{{ !data ? p('读取中','Loading','Загрузка') : !data.configured ? p('未配置','Not configured','Не настроено') : data.enabled ? p('已启用','Enabled','Включено') : p('已关闭','Disabled','Отключено') }}</span></header>
    <p>{{ p('根据事件摘要生成解释，需人工复核；不参与报警判定或设备控制。','Explains event summaries for human review; it does not decide alarms or control equipment.','Объясняет данные событий для проверки человеком; не определяет тревоги и не управляет оборудованием.') }}</p>
    <p v-if="data && !data.configured">{{ p('管理员请在本机运行“配置DeepSeek密钥.cmd”，终端输入不会回显。','An administrator can run Configure DeepSeek Key on this computer. The terminal hides the key.','Администратор может запустить настройку ключа DeepSeek на этом компьютере. Ключ в терминале скрыт.') }}</p>
    <dl v-if="data"><div><dt>{{ p('模型','Model','Модель') }}</dt><dd>{{ data.model }}</dd></div><div><dt>{{ p('今日调用 / 上限','Calls today / limit','Запросы сегодня / лимит') }}</dt><dd>{{ data.today_calls }} / {{ data.daily_call_cap }}</dd></div><div><dt>{{ p('输入 / 输出token','Input / output tokens','Входные / выходные токены') }}</dt><dd>{{ data.today_usage?.prompt_tokens }} / {{ data.today_usage?.completion_tokens }}</dd></div><div><dt>{{ p('今日费用估算','Estimated cost today','Оценка стоимости сегодня') }}</dt><dd>USD {{ Number(data.estimated_cost_usd).toFixed(6) }}</dd></div><div><dt>{{ p('服务状态','Service state','Состояние службы') }}</dt><dd>{{ data.service?.status === 'disabled' ? p('已关闭','Disabled','Отключено') : data.service?.status === 'ready' ? p('正常','Ready','Готово') : p('暂不可用','Unavailable','Недоступно') }}</dd></div></dl>
    <p v-if="data" class="ai-price-note">{{ p('按高峰单价保守估算，最终以服务商账单为准。价格核对日期','Conservative estimate using peak rates; provider billing is final. Prices checked','Консервативная оценка по пиковым тарифам; окончательная сумма в счёте поставщика. Проверено') }} {{ data.price_checked_on }}</p>
    <p v-if="data?.calls_without_usage" class="ai-price-note">{{ p('部分调用未返回用量，费用估算不完整。','Some calls returned no usage; the cost estimate is incomplete.','Некоторые запросы не вернули расход токенов; оценка стоимости неполная.') }}</p>
    <p v-if="testState" role="status">{{ testState }}<template v-if="data.connection_test?.error_code"> · {{ data.connection_test.error_code }}</template></p>
    <p v-if="data?.last_error_code">{{ p('最近调用错误记录','Last recorded call error','Последняя записанная ошибка') }}: {{ data.last_error_code }}</p>
    <p v-if="failed" role="status">{{ p('状态读取失败，请刷新。','Could not read status. Refresh to retry.','Не удалось прочитать состояние. Обновите.') }}</p>
    <div class="ai-connection-actions"><template v-if="admin"><button :disabled="busy || !data?.configured" @click="action('settings')">{{ data?.enabled ? p('关闭AI解读','Disable AI explanations','Отключить AI-разбор') : p('启用AI解读','Enable AI explanations','Включить AI-разбор') }}</button><button :disabled="busy || !data?.configured || !data?.enabled || ['queued','running'].includes(data?.connection_test?.status)" @click="action('test-connection')">{{ p('测试连接','Test connection','Проверить соединение') }}</button></template><button :disabled="busy" @click="load">{{ p('刷新状态','Refresh status','Обновить состояние') }}</button></div>
    <p v-if="message" role="status">{{ message }}</p>
  </article>
</template>
<style scoped>
.ai-connection-panel{padding:18px;border:1px solid var(--border,#444b55);border-radius:8px;font-size:14px;line-height:1.7;overflow-wrap:anywhere}.ai-connection-panel header{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}.ai-connection-panel h4{font-size:16px;margin:0}.ai-connection-panel p{margin:10px 0}.ai-connection-panel dl{display:grid;gap:10px;margin:15px 0}.ai-connection-panel dl>div{display:grid;grid-template-columns:minmax(130px,1fr) 1fr;gap:15px}.ai-connection-panel dt,.ai-price-note{color:var(--muted,#b6bcc6)}.ai-connection-panel dd{margin:0}.ai-price-note{font-size:var(--fs-meta)}.ai-connection-actions{display:flex;gap:9px;flex-wrap:wrap}.ai-connection-actions button{min-height:44px;padding:8px 12px;background:var(--bg,#181b20);color:inherit;border:1px solid var(--border,#596574);border-radius:5px;cursor:pointer}.ai-connection-actions button:disabled{opacity:.55;cursor:default}.ai-connection-actions button:focus-visible{outline:2px solid var(--cyan,#9dcaff);outline-offset:3px}@media(max-width:480px){.ai-connection-panel{padding:12px}.ai-connection-panel dl>div{grid-template-columns:1fr;gap:2px}}
</style>
