<script setup lang="ts">
// 演示模式: one page that shows cause and effect for the classroom demo.
// It drives the same replay launcher as the three .cmd files (local computer,
// operator/admin only) and reads the stored monitoring evidence API.
// Historical replay of 2022 public data; injected faults are synthetic.
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart, ScatterChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, MarkLineComponent, MarkAreaComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { ApiError, number, phrase, request } from '../workbench'
import { industrialPointLabel, replayNatureLabel } from '../industrial-point-labels'
import NewAlarmBanner from './NewAlarmBanner.vue'
import { demoChartData } from '../demo-chart'

use([LineChart, ScatterChart, GridComponent, TooltipComponent, MarkLineComponent, MarkAreaComponent, CanvasRenderer])

const props = defineProps<{ locale: string; actor?: { username: string; role: string } | null; initialSource?: string }>()
const emit = defineEmits<{ exit: []; locale: [value: string]; login: [] }>()
const p = (zh: string, en: string, ru: string) => phrase(props.locale, zh, en, ru)
const n = (value: unknown, digits = 0) => number(value, props.locale, digits)

const POINTS = ['steam_flow', 'steam_pressure', 'steam_temperature_c'] as const
const SAMPLE_SECONDS = 5
const state = ref<any>(null), screen = ref<any>(null), point = ref<string>('steam_flow')
const stateFailed = ref(false), screenFailed = ref(false), notice = ref(''), acting = ref(''), clock = ref(Date.now())
const plot = ref<HTMLDivElement | null>(null), root = ref<HTMLElement | null>(null)
let chart: ECharts | undefined, observer: ResizeObserver | undefined
let stateTimer: ReturnType<typeof setInterval> | undefined, screenTimer: ReturnType<typeof setInterval> | undefined, tick: ReturnType<typeof setInterval> | undefined
let stateBusy = false, screenBusy = false, generation = 0

const session = computed(() => state.value?.session ?? null)
const phase = computed<string>(() => state.value?.phase ?? 'loading')
const control = computed(() => state.value?.control ?? { allowed: false, reason: 'loading' })
const player = computed(() => session.value?.player ?? {})
const range = computed(() => session.value?.range ?? {})
// Started windows newest first; planned faults not yet reached go to the bottom in time order.
const timeline = computed<any[]>(() => {
  const rows: any[] = session.value?.timeline ?? []
  const started = rows.filter(row => row.stage !== 'scheduled' || row.origin === 'interactive').reverse()
  const later = rows.filter(row => row.stage === 'scheduled' && row.origin === 'plan')
  return [...started, ...later]
})
const upcoming = computed<any[]>(() => (session.value?.timeline ?? []).filter((row: any) => row.origin === 'source_missing' && row.stage === 'scheduled'))
const score = computed(() => session.value?.score ?? null)
const cursor = computed<number | null>(() => typeof player.value.last_sample_index === 'number' ? player.value.last_sample_index : null)
const played = computed(() => cursor.value !== null && typeof range.value.play_start === 'number' ? Math.max(0, cursor.value - range.value.play_start + 1) : 0)
const progress = computed(() => typeof range.value.play_end === 'number' && typeof range.value.play_start === 'number' && range.value.play_end > range.value.play_start ? Math.min(100, 100 * played.value / (range.value.play_end - range.value.play_start)) : 0)
const speed = computed(() => typeof player.value.speed === 'number' ? player.value.speed : 10)
const canInject = computed(() => control.value.allowed && session.value?.running && ['playing', 'warming'].includes(phase.value) && !acting.value)
const canStart = computed(() => control.value.allowed && ['idle', 'ended', 'stopped', 'failed', 'interrupted'].includes(phase.value) && !acting.value && session.value?.liveness?.state !== 'unknown')
const canStop = computed(() => control.value.allowed && session.value?.enabled && ['playing', 'warming', 'finishing', 'ended', 'stalled', 'interrupted', 'failed'].includes(phase.value) && !acting.value)
const chartView = computed(() => demoChartData(screen.value, point.value, session.value?.timeline ?? []))
const chartStatus = computed(() => {
  const view = chartView.value
  if (view.received === undefined) return p('等待测量数据。', 'Waiting for measurements.', 'Ожидание измерений.')
  const received = p(`曲线数据截至 #${n(view.received)}`, `Chart data through #${n(view.received)}`, `Данные до #${n(view.received)}`)
  if (view.origin === undefined) return received + p('；等待有效预测。', '; waiting for a valid forecast.', '; ожидание прогноза.')
  const calculation = p(`；预测起点 #${n(view.origin)}，落后 ${n(view.lag)} 个样本（数据时间 ${n((view.lag ?? 0) * SAMPLE_SECONDS)} 秒）`, `; forecast origin #${n(view.origin)}, ${n(view.lag)} samples behind (${n((view.lag ?? 0) * SAMPLE_SECONDS)} s of data)`, `; прогноз от #${n(view.origin)}, задержка ${n(view.lag)} отсчётов`)
  return received + calculation + (view.future.length ? p('；接收位置右侧为尚未收到数据的预测。', '; predictions beyond the received position concern data not yet received.', '; справа — прогноз ещё не полученных данных.') : p('；该预测已全部成为历史，等待新预测。', '; this forecast is entirely historical; waiting for an update.', '; прогноз уже в прошлом; ожидание обновления.'))
})
const playerError = computed(() => {
  if (phase.value !== 'failed') return ''
  return player.value.error_code === 'http_ingestion_retries_exhausted'
    ? p('数据接入连续重试失败，请检查本机网页服务与数据库连接。', 'Data ingestion failed after retries. Check the local web service and database connection.', 'Приём данных не удался после повторов. Проверьте сервер и базу.')
    : player.value.error_code === 'detector_drain_timeout'
      ? p('等待检测处理完成超时，当前结果尚不完整，请检查监测服务。', 'Timed out waiting for detection; results are incomplete. Check the monitoring service.', 'Истекло время обработки; результаты неполные. Проверьте мониторинг.')
      : p('播放器执行失败，请查看该会话运行记录；已接收的数据保留。', 'The player failed. Check this session’s runtime records; received data is retained.', 'Ошибка воспроизведения. Проверьте журнал; данные сохранены.')
})
const elapsed = computed(() => {
  const at = Date.parse(state.value?.action?.requested_at ?? '')
  return Number.isFinite(at) ? Math.max(0, Math.round((clock.value - at) / 1000)) : null
})

const pointName = (key: string) => industrialPointLabel({ key, name: ({ steam_flow: '补偿后的主蒸汽流量', steam_pressure: '出口蒸汽压力', steam_temperature_c: '出口蒸汽温度' } as Record<string, string>)[key] ?? key, replay_of: 'zhejiang_boiler_2025' }, props.locale)
const typeName = (kind: string) => ({
  noise: p('传感器噪声', 'Sensor noise', 'Шум датчика'), oscillation: p('读数振荡', 'Oscillation', 'Колебания'),
  dropout: p('信号中断', 'Signal dropout', 'Пропадание сигнала'), step: p('阶跃偏移', 'Step offset', 'Скачок'),
  freeze: p('读数卡死', 'Frozen reading', 'Залипание'), drift: p('缓慢漂移', 'Slow drift', 'Дрейф'),
  spike_train: p('尖峰脉冲', 'Spike train', 'Импульсы'), source_missing: p('原始数据缺失', 'Missing in source data', 'Пропуск в исходных данных'),
} as Record<string, string>)[kind] ?? kind
// Offline evaluation (2026-10-19, 21 synthetic faults, 3 per type). Reported, not tuned for the demo.
const OFFLINE: Record<string, [number, number]> = { noise: [3, 3], oscillation: [3, 3], spike_train: [3, 3], dropout: [3, 3], step: [1, 3], drift: [1, 3], freeze: [0, 3] }
const buttons = computed(() => Object.entries(state.value?.menu ?? {}).map(([choice, item]: [string, any]) => ({
  choice, type: item.type, point: item.point_key,
  detail: ({
    noise: p('读数抖动变大（4σ，36 个样本）', 'Extra jitter (4σ, 36 samples)', 'Сильный шум (4σ, 36 отсчётов)'),
    oscillation: p('周期性波动（5σ，周期 6 个样本）', 'Periodic swing (5σ, period 6)', 'Периодические колебания (5σ)'),
    dropout: p('连续 12 个样本没有数据', 'No data for 12 samples', 'Нет данных 12 отсчётов'),
    step: p('突然抬高 8σ 并保持 120 个样本', 'Jumps 8σ and stays for 120 samples', 'Скачок 8σ на 120 отсчётов'),
    freeze: p('读数停在一个值不动（60 个样本）', 'Reading stuck at one value (60 samples)', 'Показание застыло (60 отсчётов)'),
  } as Record<string, string>)[item.type] ?? '',
  offline: OFFLINE[item.type],
})))

function errorText(code: string) {
  return ({
    demo_control_login_required: p('请先登录操作员或管理员账号，再操作演示。', 'Sign in as an operator or administrator to control the demo.', 'Войдите как оператор или администратор.'),
    demo_control_operator_required: p('当前账号只能查看；操作演示需要操作员或管理员。', 'This account can only view; operator or administrator required.', 'Нужна роль оператора или администратора.'),
    demo_control_not_local: p('只能在运行平台的这台电脑上操作（共享链接只读）。', 'Controls work only on the computer running the platform (shared links are read-only).', 'Управление только на компьютере с платформой.'),
    demo_launcher_busy: p('上一步操作还在进行，请稍候。', 'The previous action is still running.', 'Предыдущее действие ещё выполняется.'),
    other_replay_running: p('另一个回放（可能是评估会话）正在运行，请先停止它。', 'Another replay (maybe an evaluation run) is running; stop it first.', 'Работает другое воспроизведение.'),
    demo_not_running: p('演示没有在运行，请先点“开始运行”。', 'The demo is not running. Press Start first.', 'Демонстрация не запущена.'),
    injection_overlaps_existing_fault_on_point: p('这个测点上一个故障还没结束，请换一种或稍后再点。', 'A fault on this point is still active; pick another or wait.', 'На этой точке ещё идёт неисправность.'),
    fault_outside_play_range: p('剩余数据不够放下这个故障。', 'Not enough data left for this fault.', 'Недостаточно оставшихся данных.'),
    replay_feed_busy: p('正在写入一帧数据，请再点一次。', 'A frame is being written; click again.', 'Идёт запись кадра; повторите.'),
    authentication_required: p('请先登录操作员或管理员账号，再操作演示。', 'Sign in as an operator or administrator to control the demo.', 'Войдите как оператор или администратор.'),
    permission_denied: p('当前账号只能查看；操作演示需要操作员或管理员。', 'This account can only view; operator or administrator required.', 'Нужна роль оператора или администратора.'),
    request_timeout: p('请求超时，请查看状态后再试。', 'Request timed out; check the status and retry.', 'Время ожидания истекло.'),
    demo_state_unverified: p('无法核实旧播放器身份，已保留会话，请检查运行记录。', 'The old player identity cannot be verified; the session is retained.', 'Не удалось проверить процесс; сеанс сохранён.'),
    launcher_spawn_failed: p('演示启动器未能启动，请检查本机运行环境后重试。', 'The demo launcher could not start; check the local runtime and retry.', 'Не удалось запустить демонстрацию.'),
  } as Record<string, string>)[code] ?? p('操作未完成：', 'Not completed: ', 'Не выполнено: ') + code
}

async function loadState() {
  if (stateBusy) return
  stateBusy = true; const token = generation
  try {
    const value = await request<any>('replay/demo/', undefined, { timeoutMs: 8000 })
    if (token !== generation) return
    const before = state.value?.session?.key
    state.value = value; stateFailed.value = false
    if (value.session?.key !== before) { screen.value = null; updateChart(); if (value.session?.key) void loadScreen() }
  } catch { if (token === generation) stateFailed.value = true }
  finally { stateBusy = false }
}
async function loadScreen() {
  const key = session.value?.key
  const selectedPoint = point.value
  if (!key || screenBusy) return
  screenBusy = true; const token = generation
  try {
    const value = await request<any>(`forecasting/screen/?source=${encodeURIComponent(key)}&point=${encodeURIComponent(selectedPoint)}`, undefined, { timeoutMs: 8000 })
    if (token !== generation || value?.source?.key !== key || session.value?.key !== key || point.value !== selectedPoint) return
    screen.value = value; screenFailed.value = false
    await nextTick(); updateChart()
  } catch { if (token === generation) screenFailed.value = true }
  finally { screenBusy = false; if (token === generation && session.value?.key && (session.value.key !== key || point.value !== selectedPoint)) void loadScreen() }
}
async function act(kind: 'start' | 'stop' | 'inject', choice?: string) {
  if (acting.value) return
  acting.value = kind + (choice ?? ''); notice.value = ''
  try {
    const result = await request<any>(`replay/demo/${kind}/`, choice ? { choice } : {}, { timeoutMs: 15000 })
    if (kind === 'inject' && result?.fault) {
      point.value = result.fault.point_key
      notice.value = p(`已排入：${typeName(result.fault.type)} · ${pointName(result.fault.point_key)}，从样本 #${result.fault.start_index} 开始。下面看系统怎么回应。`,
        `Queued: ${typeName(result.fault.type)} on ${pointName(result.fault.point_key)} from sample #${result.fault.start_index}. Watch the response below.`,
        `В очереди: ${typeName(result.fault.type)}, ${pointName(result.fault.point_key)}, с отсчёта #${result.fault.start_index}.`)
    } else if (kind === 'start' && result?.detached === false) {
      notice.value = p('已开始。注意：平台需重启一次后，回放才能在“重启平台”时不中断。', 'Started. Note: restart the platform once so later restarts do not stop the replay.', 'Запущено. Перезапустите платформу один раз.')
    }
  } catch (error) {
    notice.value = errorText(error instanceof ApiError ? (error.code ?? error.message) : String(error))
  } finally {
    acting.value = ''
    await loadState(); void loadScreen()
  }
}

function openEvidence(row: any) {
  const detection = row.detection
  if (!detection || !session.value?.key) return
  const query = new URLSearchParams({ source: session.value.key, event: `${detection.event_type}:${detection.event_id}` })
  window.location.hash = `#/workspace/events?${query}`
}
function openAlarm(item: any) {
  const query = new URLSearchParams({ source: item.source_key, event: `${item.event_type}:${item.id}` })
  window.location.hash = `#/workspace/events?${query}`
}

async function toggleFullscreen() {
  try { if (document.fullscreenElement) await document.exitFullscreen(); else await root.value?.requestFullscreen() } catch { /* the page works without fullscreen */ }
}

const phaseText = computed(() => {
  const last = session.value?.prepare_seconds_last
  switch (phase.value) {
    case 'idle': return p('未运行。点击“开始运行”后：系统新建一个演示会话，复制训练段，准备三个冻结模型，然后开始回放。', 'Not running. Start creates a new demo session, copies the training window, prepares three frozen models, then replays.', 'Не запущено. «Старт» создаёт сеанс, готовит три замороженные модели и начинает воспроизведение.')
    case 'preparing': return p(`准备中：复制训练段、准备冻结模型……已用 ${elapsed.value ?? '—'} 秒${last ? `（上次约 ${n(last, 0)} 秒）` : ''}`, `Preparing: copying the training window and frozen models… ${elapsed.value ?? '—'} s${last ? ` (last time ~${n(last, 0)} s)` : ''}`, `Подготовка… ${elapsed.value ?? '—'} с`)
    case 'warming': return p('正在补齐训练截止点之后、播放起点之前的数据（不计入演示），马上开始……', 'Filling data between the training cut-off and the replay start (not part of the demo)…', 'Догрузка данных до начала воспроизведения…')
    case 'playing': return p(`回放中 · ${speed.value}× · 每个样本 = 数据时间 5 秒 = 墙钟 ${n(SAMPLE_SECONDS / speed.value, 1)} 秒`, `Replaying · ${speed.value}× · one sample = 5 s of data = ${n(SAMPLE_SECONDS / speed.value, 1)} s wall clock`, `Воспроизведение · ${speed.value}×`)
    case 'finishing': return p('数据已播完，正在等检测处理最后几帧……', 'All data sent; waiting for detection to finish…', 'Данные отправлены; завершение обработки…')
    case 'stopping': return p('正在停止（会在一帧完整写入后停下）……', 'Stopping after the current frame…', 'Остановка…')
    case 'stopped': return p('已手动停止，记录保留。再次运行将新建会话。', 'Stopped by request; records kept. Start again creates a new session.', 'Остановлено; записи сохранены.')
    case 'failed': return p('演示运行失败，记录已保留。可检查错误后重新开始。', 'The demo failed; records are retained. Review the error and start again.', 'Ошибка демонстрации; записи сохранены.')
    case 'interrupted': return p('上次演示已中断。重新开始会核对旧进程、保留记录并新建会话。', 'The previous demo was interrupted. Restart verifies the old process, retains records and creates a new session.', 'Сеанс прерван. Повторный старт проверит процесс и сохранит записи.')
    case 'unverified': return p('无法核实播放器身份，已暂停控制，请检查运行记录。', 'Player identity cannot be verified; controls are paused. Check runtime records.', 'Не удалось проверить процесс; управление приостановлено.')
    case 'stalled': return p('播放器进程仍在，但心跳已超时。可尝试停止并检查连接。', 'The player process exists but its heartbeat is overdue. Stop and check the connection.', 'Процесс есть, но сигнал активности устарел.')
    case 'ended': return p('本次演示已结束，记录全部保留。可以再次“开始运行”（会新建会话）。', 'This demo has ended; all records kept. Start again to create a new session.', 'Демонстрация завершена; данные сохранены.')
    case 'busy': return p('演示脚本正在执行……', 'The demo launcher is busy…', 'Выполняется…')
    default: return p('读取状态……', 'Loading…', 'Загрузка…')
  }
})

function stepText(row: any) {
  const length = row.end_index - row.start_index + 1
  if (row.origin === 'source_missing') return p(`原始数据本身在样本 #${n(row.start_index)} 起缺失 ${length} 个（真实，不是注入的）`, `The source data itself is missing from sample #${n(row.start_index)} for ${length} samples (real, not injected)`, `В исходных данных пропуск с #${n(row.start_index)} (${length})`)
  const who = row.origin === 'interactive' ? p('你注入：', 'You injected: ', 'Вы добавили: ') : p('预设故障：', 'Planned fault: ', 'Запланировано: ')
  return who + p(`样本 #${n(row.start_index)}–#${n(row.end_index)} 的读数被人为改动（合成，共 ${length} 个样本 = 数据时间 ${n(length * SAMPLE_SECONDS)} 秒）`, `readings at samples #${n(row.start_index)}–#${n(row.end_index)} altered (synthetic, ${length} samples = ${n(length * SAMPLE_SECONDS)} s of data)`, `отсчёты #${n(row.start_index)}–#${n(row.end_index)} изменены (синтетика)`)
}
function waitText(row: any) {
  if (row.verdict === 'scheduled') {
    const gap = cursor.value === null ? null : row.start_index - cursor.value
    return gap === null ? p('等待回放开始', 'Waiting for the replay', 'Ожидание') : p(`还没进入系统：再过 ${gap} 个样本（约 ${n(gap * SAMPLE_SECONDS / speed.value)} 秒）`, `Not in the system yet: ${gap} samples to go (~${n(gap * SAMPLE_SECONDS / speed.value)} s)`, `Через ${gap} отсчётов`)
  }
  const through = typeof row.processed_through === 'number' ? `#${n(row.processed_through)}` : p('尚未就绪', 'not ready', 'не готово')
  if (['stopped', 'failed', 'interrupted', 'ended'].includes(phase.value)) return p(`判定尚未完成：本次回放已停止或中断，检测共同处理至 ${through}，不能判为未检出。`, `Undecided: replay has stopped or ended; detectors processed through ${through}. This is not a miss.`, `Результат не определён: воспроизведение остановлено; обработано до ${through}.`)
  return p(`数据已进入，等待检测处理完整个窗口。规则与预测共同处理至 ${through}；需处理至 #${n(row.end_index + (state.value?.tolerance_samples ?? 12))} 才能判未检出。`, `Data received; awaiting detection. Rules and forecasting processed through ${through}; a miss can only be decided after #${n(row.end_index + (state.value?.tolerance_samples ?? 12))}.`, `Ожидание обработки: до ${through}; для вывода о пропуске — до #${n(row.end_index + (state.value?.tolerance_samples ?? 12))}.`)
}
function detectedText(row: any) {
  const d = row.detection
  const what = d.event_type === 'rule' ? (d.kind === 'missing' ? p('测量缺失报警', 'missing-measurement alarm', 'тревога «нет данных»') : p('规则报警', 'rule alarm', 'тревога правила')) : p('预测偏差超限报警', 'forecast-residual alarm', 'тревога отклонения прогноза')
  const wall = typeof d.wall_seconds === 'number' ? p(`；你点按钮后 ${n(d.wall_seconds, 1)} 秒出现`, `; ${n(d.wall_seconds, 1)} s after your click`, `; через ${n(d.wall_seconds, 1)} с после нажатия`) : ''
  return p(`系统报警：${what}，在故障开始后第 ${d.delay_samples} 个样本（数据时间 ${n(d.delay_data_seconds)} 秒${wall}）`, `System alarm: ${what}, ${d.delay_samples} samples after the fault began (${n(d.delay_data_seconds)} s of data${wall})`, `Тревога: ${what}, через ${d.delay_samples} отсчётов${wall}`)
}
function missedText(row: any) {
  return p('未检出：检测已处理完判定窗口，窗口内没有匹配的报警。具体原因需复核残差和规则证据。', 'Not detected: detectors completed the evaluation window with no matching alarm. Review residuals and rules for the cause.', 'Не обнаружено: окно обработано, соответствующей тревоги нет. Причину нужно проверить по данным.')
}
function recoveryText(row: any) {
  const d = row.detection
  if (!d) return ''
  if (d.recovered) return typeof d.recovered_index === 'number' ? p(`已恢复：样本 #${n(d.recovered_index)} 起回到正常（残差回到阈值内 / 数据恢复）`, `Recovered at sample #${n(d.recovered_index)} (back within threshold / data restored)`, `Восстановлено с #${n(d.recovered_index)}`) : p('已恢复', 'Recovered', 'Восстановлено')
  return p('报警仍在持续（故障还在或刚结束）', 'Alarm still active', 'Тревога активна')
}
const originLabel = (row: any) => row.origin === 'interactive' ? p('你注入的', 'You injected', 'Ваша') : row.origin === 'plan' ? p('预设', 'Planned', 'План') : p('真实缺失', 'Real gap', 'Реальный пропуск')

// ---------- chart ----------
const coordinateLabel = computed(() => p('样本序号（每个样本 = 数据时间 5 秒）', 'Sample index (one sample = 5 s of data)', 'Номер отсчёта (5 с)'))
const verticalLabel = computed(() => {
  const selected = screen.value?.selected_point
  const unit = selected?.key === point.value && typeof selected.unit === 'string' ? selected.unit.trim() : ''
  const unitLabel = ['degC', '°C', '℃'].includes(unit) ? '℃' : unit && unit !== 'unknown' ? unit : point.value === 'steam_temperature_c' ? '℃' : p('原始单位未注明', 'source unit not specified', 'единица не указана')
  // Wrap the long Russian flow name so the axis title also fits the smaller chart.
  const name = pointName(point.value).replace('Компенсированный ', 'Компенсированный\n')
  return `${name}\n(${unitLabel})`
})
function updateChart() {
  if (!chart) return
  const value = screen.value
  const history: any[] = Array.isArray(value?.prediction_history) ? value.prediction_history : []
  const view = chartView.value
  const { measured, first, received: last, origin, windows } = view
  const forecastRows = view.rows
  const visible = (index: number) => typeof first === 'number' && typeof last === 'number' && index >= first && index <= last
  const lower = forecastRows.filter(row => typeof row.sample_index === 'number').map(row => [row.sample_index, row.lower])
  const width = forecastRows.filter(row => typeof row.sample_index === 'number').map(row => [row.sample_index, typeof row.upper === 'number' && typeof row.lower === 'number' ? row.upper - row.lower : null])
  const gaps = measured.filter(row => row[1] === null).map(row => row[0])
  chart.setOption({
    animation: false, backgroundColor: 'transparent', textStyle: { fontFamily: 'Segoe UI, Microsoft YaHei UI, Microsoft YaHei, sans-serif' },
    grid: { left: 104, right: 24, top: 26, bottom: 46 },
    tooltip: { trigger: 'axis', confine: true, backgroundColor: '#1d1f22', borderColor: '#3b3e43', textStyle: { color: '#eceef0' },
      formatter: (entries: any) => { const rows = (Array.isArray(entries) ? entries : [entries]).filter((item: any) => !String(item.seriesName).startsWith('_')); return `#${n(rows[0]?.axisValue)}<br/>` + rows.map((item: any) => `${item.marker ?? ''}${item.seriesName}: ${n(item.value?.[1], 3)}`).join('<br/>') } },
    xAxis: { type: 'value', scale: true, min: first, max: typeof last === 'number' ? view.last + 1 : undefined, name: coordinateLabel.value, nameLocation: 'middle', nameGap: 28, nameTextStyle: { color: '#aeb4bc' }, axisLabel: { color: '#aeb4bc', hideOverlap: true }, splitLine: { show: false } },
    yAxis: { type: 'value', scale: true, name: verticalLabel.value, nameLocation: 'middle', nameRotate: 90, nameGap: 60,
      nameTextStyle: { color: '#aeb4bc', fontSize: 13, lineHeight: 16, align: 'center' },
      axisLabel: { color: '#aeb4bc' }, splitLine: { lineStyle: { color: '#2b2e33', type: 'dashed' } } },
    series: [
      { name: '_band-base', type: 'line', data: lower, stack: 'band', stackStrategy: 'all', silent: true, showSymbol: false, lineStyle: { opacity: 0 }, tooltip: { show: false } },
      { name: '_band-width', type: 'line', data: width, stack: 'band', stackStrategy: 'all', silent: true, showSymbol: false, lineStyle: { opacity: 0 }, areaStyle: { color: '#6fa8ff', opacity: .18 }, tooltip: { show: false } },
      { name: p('实测值', 'Measured', 'Измерение'), type: 'line', data: measured, showSymbol: false, connectNulls: false, lineStyle: { color: '#e6e8eb', width: 2 }, itemStyle: { color: '#e6e8eb' },
        markArea: { silent: true, itemStyle: { color: '#ff6b6b', opacity: .14 }, label: { color: '#ffb4ae', fontSize: 12, position: 'insideTop' },
          data: windows.map((row: any) => [{ xAxis: Math.max(row.start_index, first ?? row.start_index), name: row.origin === 'source_missing' ? p('真实缺失', 'Real gap', 'Пропуск') : typeName(row.type) }, { xAxis: Math.min(row.end_index, last ?? row.end_index) + .5 }]) },
        markLine: { silent: true, symbol: 'none', data: [
          ...gaps.slice(-40).map(x => ({ xAxis: x, lineStyle: { color: '#ff8a80', type: 'dotted', width: 1 }, label: { show: false } })),
          ...(typeof last === 'number' ? [{ xAxis: last, lineStyle: { color: '#e6e8eb', type: 'solid', width: 1 }, label: { formatter: p('数据已收到这里', 'received through here', 'данные получены'), color: '#e6e8eb', position: 'insideEndTop', fontSize: 12 } }] : []),
          ...(origin !== undefined && origin !== last && typeof first === 'number' && origin >= first ? [{ xAxis: origin, lineStyle: { color: '#6fa8ff', type: 'dashed', width: 1 }, label: { formatter: p('预测计算起点', 'forecast origin', 'начало прогноза'), color: '#cfe0ff', position: 'insideStartTop', fontSize: 12 } }] : []),
        ] } },
      { name: p('一步预测（提前 5 秒）', 'One-step prediction (5 s ahead)', 'Прогноз на шаг'), type: 'line', data: history.filter(row => visible(row.sample_index)).map(row => [row.sample_index, row.predicted]), showSymbol: false, lineStyle: { color: '#81d9bd', type: 'dashed', width: 1.6 }, itemStyle: { color: '#81d9bd' } },
      { name: p('偏差超阈值', 'Residual over threshold', 'Превышение порога'), type: 'scatter', data: history.filter(row => row.anomalous && visible(row.sample_index)).map(row => [row.sample_index, row.actual]), symbolSize: 10, itemStyle: { color: '#ff8a65', borderColor: '#101216', borderWidth: 1 } },
      { name: p('历史预测', 'Historical forecast', 'Прошлый прогноз'), type: 'line', data: view.historical.map(row => [row.sample_index, row.predicted]), showSymbol: false, lineStyle: { color: '#9a9fb0', type: 'dotted', width: 1.5 }, itemStyle: { color: '#9a9fb0' } },
      { name: p('尚未收到数据的预测', 'Forecast of data not yet received', 'Прогноз будущих данных'), type: 'line', data: view.future.map(row => [row.sample_index, row.predicted]), showSymbol: view.future.length === 1, lineStyle: { color: '#6fa8ff', type: 'dashed', width: 2.5 }, itemStyle: { color: '#6fa8ff' } },
    ],
  }, { notMerge: true })
}
watch(point, () => { screen.value = null; updateChart(); void loadScreen() })
watch(() => props.locale, () => nextTick(updateChart))
watch(() => session.value?.timeline, () => updateChart())

onMounted(async () => {
  if (plot.value) { chart = init(plot.value, undefined, { renderer: 'canvas' }); observer = new ResizeObserver(() => chart?.resize()); observer.observe(plot.value) }
  await loadState(); void loadScreen()
  stateTimer = setInterval(() => { if (!document.hidden) void loadState() }, 2000)
  screenTimer = setInterval(() => { if (!document.hidden && session.value?.running) void loadScreen() }, 3000)
  tick = setInterval(() => clock.value = Date.now(), 1000)
})
onUnmounted(() => { generation++; clearInterval(stateTimer); clearInterval(screenTimer); clearInterval(tick); observer?.disconnect(); chart?.dispose() })
</script>

<template>
  <main ref="root" class="demo-mode" data-demo-mode :data-phase="phase">
    <header class="demo-header">
      <div><span class="demo-kicker">{{ p('演示模式 · 点一下，看系统怎么回应', 'DEMO · CLICK AND SEE HOW THE SYSTEM RESPONDS', 'ДЕМО · НАЖМИТЕ И СМОТРИТЕ РЕАКЦИЮ') }}</span><h1>{{ p('锅炉运行监测：故障注入与系统响应', 'Boiler monitoring: fault injection and system response', 'Мониторинг котла: ввод неисправностей и реакция') }}</h1></div>
      <div class="demo-actions">
        <select :value="locale" :aria-label="p('界面语言', 'Language', 'Язык')" @change="emit('locale', ($event.target as HTMLSelectElement).value)"><option value="zh">中文</option><option value="en">English</option><option value="ru">Русский</option></select>
        <button type="button" @click="toggleFullscreen">{{ p('全屏', 'Fullscreen', 'Во весь экран') }}</button>
        <button type="button" class="demo-return" @click="emit('exit')">{{ p('返回', 'Back', 'Назад') }}</button>
      </div>
    </header>

    <NewAlarmBanner :locale="locale" :actor="actor" @evidence="openAlarm" />
    <section class="demo-source" data-demo-source>
      <strong>{{ replayNatureLabel(locale) }}</strong>
      <span>{{ p(`数据：浙江某工业锅炉 2022 年公开运行数据。模型只用样本 #${n(range.train_end ?? 43200)} 以前的数据训练；现在从样本 #${n(range.play_start ?? 43200)} 起按时间顺序回放模型没见过的数据。不是现场实时数据；“注入的故障”是人为合成的，用来检验系统能否发现。`,
        `Data: public 2022 operating records of an industrial boiler in Zhejiang. Models were trained only on samples before #${n(range.train_end ?? 43200)}; the replay feeds unseen data from #${n(range.play_start ?? 43200)} in time order. Not live plant data; injected faults are synthetic, to test whether the system notices.`,
        `Данные: открытые записи котла (Чжэцзян, 2022). Модели обучены до отсчёта #${n(range.train_end ?? 43200)}; воспроизводятся новые данные с #${n(range.play_start ?? 43200)}. Не данные реального времени; неисправности синтетические.`) }}</span>
    </section>

    <section class="demo-run" data-demo-run>
      <div class="demo-run-buttons">
        <button type="button" class="demo-primary" data-demo-start :disabled="!canStart" @click="act('start')">▶ {{ ['ended', 'stopped', 'failed', 'interrupted'].includes(phase) ? p('重新开始（保留记录）', 'Start again (keep records)', 'Заново (сохранить записи)') : p('开始运行', 'Start', 'Старт') }}</button>
        <button type="button" data-demo-stop :disabled="!canStop" @click="act('stop')">■ {{ p('停止', 'Stop', 'Стоп') }}</button>
      </div>
      <div class="demo-run-state" role="status" aria-live="polite">
        <b>{{ phaseText }}</b>
        <span v-if="session && cursor !== null">{{ p('当前样本', 'Sample', 'Отсчёт') }} #{{ n(cursor) }}<template v-if="player.last_raw_time"> · {{ p('原始时间', 'Source time', 'Исходное время') }} {{ player.last_raw_time }}</template> · {{ p('已回放', 'Replayed', 'Воспроизведено') }} {{ n(played) }} {{ p('个样本', 'samples', 'отсч.') }}</span>
        <progress v-if="session" :value="progress" max="100" :aria-label="p('回放进度', 'Replay progress', 'Ход воспроизведения')"></progress>
      </div>
    </section>
    <p v-if="control.reason && control.reason !== 'loading'" class="demo-hint" data-demo-control-hint>{{ errorText('demo_control_' + control.reason) }} <button v-if="control.reason === 'login_required'" type="button" @click="emit('login')">{{ p('去登录', 'Sign in', 'Войти') }}</button></p>
    <p v-if="state?.action_error && !['preparing', 'stopping'].includes(phase)" class="demo-error" role="alert">{{ errorText(state.action_error) }}</p>
    <p v-if="playerError" class="demo-error" role="alert" data-demo-player-error>{{ playerError }}</p>
    <p v-if="notice" class="demo-notice" role="status">{{ notice }}</p>
    <p v-if="stateFailed" class="demo-error" role="alert">{{ p('读取演示状态失败，下面是上一次的结果。', 'Could not read the demo state; showing the last result.', 'Не удалось прочитать состояние.') }}</p>

    <div class="demo-grid">
      <section class="demo-panel demo-chart-panel">
        <div class="demo-panel-head">
          <h2>{{ p('① 系统看到的数据', '① What the system sees', '① Что видит система') }}</h2>
          <div class="demo-tabs" role="tablist"><button v-for="key in POINTS" :key="key" type="button" role="tab" :aria-selected="point === key" @click="point = key">{{ pointName(key) }}</button></div>
        </div>
        <div class="demo-legend"><span><i class="m"></i>{{ p('实测值', 'Measured', 'Измерение') }}</span><span><i class="o"></i>{{ p('一步预测', 'One-step prediction', 'Прогноз на шаг') }}</span><span><i class="f"></i>{{ p('接收位置右侧：未来预测', 'Beyond received data: future forecast', 'Справа: будущий прогноз') }}</span><span><i class="h"></i>{{ p('历史预测', 'Historical forecast', 'Прошлый прогноз') }}</span><span><i class="a"></i>{{ p('偏差超阈值', 'Over threshold', 'Выше порога') }}</span><span><i class="w"></i>{{ p('故障 / 缺失区间', 'Fault / gap window', 'Окно неисправности') }}</span></div>
        <p class="demo-chart-status" data-demo-chart-status>{{ chartStatus }}</p>
        <p v-if="screenFailed" class="demo-error" role="alert">{{ p('曲线刷新失败，当前保留上次数据，请检查连接。', 'Chart refresh failed; the previous data is retained. Check the connection.', 'Обновление графика не удалось; показаны прежние данные.') }}</p>
        <div ref="plot" class="demo-chart" :data-received="chartView.received" :data-measured-end="chartView.measured.at(-1)?.[0]" :data-forecast-origin="chartView.origin" :data-future-count="chartView.future.length" :data-window-count="chartView.windows.length" :data-y-axis-label="verticalLabel" :aria-label="`${verticalLabel.replaceAll('\n', ' ')}；${coordinateLabel}`"></div>
        <p v-if="!session" class="demo-chart-empty">{{ p('点击“开始运行”后，这里出现曲线。', 'The curve appears after Start.', 'График появится после старта.') }}</p>

        <h3>{{ p('② 你来制造一个故障（合成）', '② Create a fault yourself (synthetic)', '② Создайте неисправность (синтетика)') }}</h3>
        <div class="demo-faults">
          <button v-for="item in buttons" :key="item.choice" type="button" :data-demo-inject="item.choice" :data-demo-fault="item.type" :disabled="!canInject" @click="act('inject', item.choice)">
            <b>{{ typeName(item.type) }}</b><span>{{ pointName(item.point) }}</span><small>{{ item.detail }}</small>
            <em v-if="item.offline" :class="{ weak: item.offline[0] < item.offline[1] }">{{ p('离线评估检出', 'Offline detected', 'Офлайн обнаружено') }} {{ item.offline[0] }}/{{ item.offline[1] }}</em>
          </button>
        </div>
      </section>

      <section class="demo-panel demo-response" data-demo-response>
        <div class="demo-panel-head"><h2>{{ p('③ 系统的回应（最新在上）', '③ System response (newest first)', '③ Реакция системы (новые сверху)') }}</h2></div>
        <ol class="demo-timeline">
          <li v-for="row in timeline" :key="row.id" :data-verdict="row.verdict" :data-origin="row.origin">
            <header><span class="demo-badge">{{ originLabel(row) }}</span><b>{{ typeName(row.type) }} · {{ pointName(row.point_key) }}</b><small v-if="row.committed_at">{{ new Date(row.committed_at).toLocaleTimeString(locale) }}</small></header>
            <p class="step">{{ stepText(row) }}</p>
            <p v-if="row.verdict === 'scheduled' || row.verdict === 'watching'" class="step wait">⏳ {{ waitText(row) }}</p>
            <p v-else-if="row.verdict === 'detected'" class="step ok">✔ {{ detectedText(row) }} <button type="button" @click="openEvidence(row)">{{ p('查看证据', 'View evidence', 'Данные') }}</button></p>
            <p v-else-if="row.verdict === 'missed'" class="step miss">✘ {{ missedText(row) }}</p>
            <p v-if="row.detection" class="step rec">↺ {{ recoveryText(row) }}</p>
          </li>
          <li v-if="!timeline.length" class="demo-empty">{{ session ? p('还没有事件。第一个预设故障在回放开始后约 100 秒出现；也可以直接点上面的故障按钮。', 'No events yet. The first planned fault appears about 100 s after the replay starts; or use the fault buttons.', 'Событий пока нет. Первая запланированная неисправность — примерно через 100 с.') : p('开始运行后，这里会一步步列出：你做了什么 → 系统何时发现 → 是否恢复。', 'After Start, this lists step by step: what you did → when the system noticed → whether it recovered.', 'После старта здесь появится: действие → обнаружение → восстановление.') }}</li>
        </ol>
        <p v-if="upcoming.length && cursor !== null" class="demo-upcoming">{{ p('后续原始数据中的真实缺失：', 'Later real gaps in the source:', 'Позднее в исходных данных:') }} <template v-for="row in upcoming.slice(0, 2)" :key="row.id">{{ pointName(row.point_key) }} #{{ n(row.start_index) }}（{{ p(`约 ${n((row.start_index - cursor) * SAMPLE_SECONDS / speed)} 秒后`, `in ~${n((row.start_index - cursor) * SAMPLE_SECONDS / speed)} s`, `примерно через ${n((row.start_index - cursor) * SAMPLE_SECONDS / speed)} с`) }}）；</template></p>
        <p v-if="session?.unmatched?.length" class="demo-unmatched">{{ p(`另有 ${score?.unmatched_alarms ?? 0} 条报警不对应任何注入或缺失——可能是误报，也可能是数据本身的变化，如实计入。`, `${score?.unmatched_alarms ?? 0} other alarms match no injection or gap — possible false alarms or real changes in the data; counted as such.`, `Ещё ${score?.unmatched_alarms ?? 0} тревог без причины — возможны ложные.`) }}</p>
      </section>
    </div>

    <section class="demo-score" data-demo-score>
      <article>
        <h2>{{ p('本次演示', 'This session', 'Этот сеанс') }}</h2>
        <dl v-if="score"><div><dt>{{ p('合成故障已开始', 'Synthetic faults started', 'Начато') }}</dt><dd>{{ score.synthetic_started }}</dd></div><div><dt>{{ p('已检出', 'Detected', 'Обнаружено') }}</dt><dd class="ok">{{ score.synthetic_detected }}</dd></div><div><dt>{{ p('未检出', 'Missed', 'Пропущено') }}</dt><dd class="miss">{{ score.synthetic_missed }}</dd></div><div><dt>{{ p('真实缺失 已报警/已出现', 'Real gaps alarmed / seen', 'Пропуски') }}</dt><dd>{{ score.source_missing_detected }}/{{ score.source_missing_seen }}</dd></div><div><dt>{{ p('其他报警', 'Other alarms', 'Прочие') }}</dt><dd>{{ score.unmatched_alarms }}</dd></div></dl>
        <p v-else>{{ p('开始运行后统计。', 'Counted after Start.', 'После старта.') }}</p>
      </article>
      <article>
        <h2>{{ p('离线评估（同一方法，21 个合成故障，每类 3 个）', 'Offline evaluation (same method, 21 synthetic faults, 3 per type)', 'Офлайн-оценка (21 неисправность)') }}</h2>
        <ul class="demo-offline"><li v-for="(value, kind) in OFFLINE" :key="kind" :class="{ weak: value[0] < value[1] }"><b>{{ typeName(String(kind)) }}</b><span>{{ value[0] }}/{{ value[1] }}</span></li></ul>
        <p>{{ p('合计 14/21。无注入的对照回放中误报 0.042 次/测点·小时。检测不到的类型照实列出：卡死、阶跃、漂移是一步预测残差方法的弱项。来源：docs/research/2026-10-19/replay-demo/evaluation/评估结果.md',
          'Total 14/21. False alarms on the clean control replay: 0.042 per point-hour. Weak types are listed as they are: frozen, step and drift are weaknesses of the one-step residual method. Source: docs/research/2026-10-19/replay-demo/evaluation/',
          'Итого 14/21. Ложные тревоги: 0,042 на точку в час. Слабые типы: залипание, скачок, дрейф.') }}</p>
      </article>
    </section>
  </main>
</template>

<style scoped>
.demo-mode{--bg:#101216;--panel:#181b20;--line:#30343a;--text:#eef0f3;--muted:#aeb4bc;--blue:#6fa8ff;--ok:#81d9bd;--warn:#edc782;--bad:#ff8a80;box-sizing:border-box;min-height:100dvh;padding:14px 20px 18px;display:flex;flex-direction:column;gap:10px;background:var(--bg);color:var(--text);font:14px/1.5 var(--font-sans,'Segoe UI','Microsoft YaHei UI',sans-serif)}
.demo-mode *{box-sizing:border-box}
.demo-mode button,.demo-mode select{font:inherit;color:inherit;background:#232529;border:1px solid #3d4f6b;border-radius:6px;min-height:38px;padding:6px 12px;cursor:pointer}
.demo-mode button:hover:not(:disabled){border-color:var(--blue);background:#2b2e33}
.demo-mode button:disabled{opacity:.45;cursor:not-allowed}
.demo-mode button:focus-visible,.demo-mode select:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
.demo-header{display:flex;justify-content:space-between;align-items:center;gap:16px;border-bottom:1px solid var(--line);padding-bottom:8px}
.demo-kicker{font-size:var(--fs-meta);letter-spacing:.12em;color:var(--muted)}
.demo-header h1{margin:2px 0 0;font-size:22px;font-weight:600}
.demo-actions{display:flex;gap:8px;flex-wrap:wrap}
.demo-return{color:var(--blue)}
.demo-source{display:flex;gap:12px;align-items:baseline;padding:8px 12px;border-left:3px solid var(--blue);background:#141a24;border-radius:4px;font-size:13px;color:#d3d7dc}
.demo-source strong{white-space:nowrap;color:var(--blue)}
.demo-run{display:flex;gap:16px;align-items:center;padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--panel)}
.demo-run-buttons{display:flex;gap:8px;flex-shrink:0}
.demo-mode .demo-primary{background:#1f4f8f;border-color:#4d86d6;font-weight:600;min-width:132px;font-size:16px}
.demo-run-state{display:grid;gap:3px;min-width:0;flex:1}
.demo-run-state b{font-weight:500}
.demo-run-state span{font-size:13px;color:var(--muted);font-variant-numeric:tabular-nums}
.demo-run-state progress{width:100%;height:6px;accent-color:var(--blue)}
.demo-hint,.demo-notice,.demo-error{margin:0;padding:7px 12px;border-radius:6px;font-size:13px}
.demo-hint{background:#2a2416;border:1px solid #6d5a33;color:#f3dfb4}
.demo-hint button{min-height:28px;padding:2px 10px;margin-left:8px}
.demo-notice{background:#15261f;border:1px solid #2f6b55;color:#c8f0e0}
.demo-error{background:#2d1a1a;border:1px solid #7a3b3b;color:#ffd0cc}
.demo-grid{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(330px,1fr);gap:12px;flex:1;min-height:0}
.demo-panel{border:1px solid var(--line);border-radius:8px;background:var(--panel);padding:12px 14px;display:flex;flex-direction:column;min-width:0;min-height:0;position:relative}
.demo-panel-head{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
.demo-panel h2{margin:0;font-size:15px;font-weight:600}
.demo-panel h3{margin:12px 0 6px;font-size:14px;font-weight:600}
.demo-tabs{display:flex;gap:6px;flex-wrap:wrap}
.demo-tabs button{min-height:32px;padding:3px 10px;font-size:13px}
.demo-tabs button[aria-selected=true]{border-color:var(--blue);background:#1d2b40;color:#dce8ff}
.demo-legend{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:var(--fs-meta);color:var(--muted);margin-top:6px}
.demo-legend span{display:flex;align-items:center;gap:6px}
.demo-legend i{display:inline-block;width:16px;border-top:2px solid #e6e8eb}
.demo-legend i.o{border-top:2px dashed var(--ok)}
.demo-legend i.f{border-top:2px dashed var(--blue)}
.demo-legend i.a{width:9px;height:9px;border:0;border-radius:50%;background:#ff8a65}
.demo-legend i.w{height:9px;border:0;background:rgba(255,107,107,.35)}
.demo-chart{width:100%;height:330px;flex-shrink:0}
.demo-chart-status{margin:0 0 8px;color:var(--muted);font-size:var(--fs-meta);line-height:1.6}
.demo-legend .h{border-top:2px dotted #9a9fb0}
.demo-chart-empty{position:absolute;top:150px;left:0;right:0;text-align:center;color:var(--muted);pointer-events:none}
.demo-faults{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px}
.demo-faults button{display:flex;flex-direction:column;align-items:flex-start;text-align:left;gap:2px;padding:8px 10px;min-height:96px}
.demo-faults b{font-size:15px}
.demo-faults span,.demo-faults small{font-size:var(--fs-meta);color:#c9cdd2}
.demo-faults em{margin-top:auto;font-style:normal;font-size:var(--fs-meta);color:var(--ok)}
.demo-faults em.weak{color:var(--warn)}
.demo-response{overflow:hidden}
.demo-timeline{list-style:none;margin:8px 0 0;padding:0;overflow:auto;flex:1;display:flex;flex-direction:column;gap:8px;scrollbar-width:thin}
.demo-timeline>li{border:1px solid var(--line);border-left:4px solid #556;border-radius:6px;padding:8px 10px;background:#1c1f24}
.demo-timeline>li[data-verdict=detected]{border-left-color:var(--ok)}
.demo-timeline>li[data-verdict=missed]{border-left-color:var(--bad)}
.demo-timeline>li[data-verdict=watching]{border-left-color:var(--warn)}
.demo-timeline header{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}
.demo-timeline header small{margin-left:auto;color:var(--muted);font-size:var(--fs-meta)}
.demo-badge{font-size:var(--fs-caption);padding:1px 6px;border-radius:4px;border:1px solid #4d5a70;color:#c6d4ea}
li[data-origin=interactive] .demo-badge{border-color:var(--blue);color:var(--blue)}
li[data-origin=source_missing] .demo-badge{border-color:#7a6a45;color:var(--warn)}
.demo-timeline .step{margin:4px 0 0;font-size:13px;color:#d6d9de}
.demo-timeline .wait{color:var(--warn)}
.demo-timeline .ok{color:var(--ok)}
.demo-timeline .miss{color:var(--bad)}
.demo-timeline .rec{color:var(--muted)}
.demo-timeline .ok button{min-height:26px;padding:1px 8px;font-size:var(--fs-meta);margin-left:6px}
.demo-empty{color:var(--muted);font-size:13px;border-style:dashed!important}
.demo-upcoming,.demo-unmatched{margin:8px 0 0;font-size:var(--fs-meta);color:var(--muted)}
.demo-score{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr);gap:12px}
.demo-score article{border:1px solid var(--line);border-radius:8px;background:var(--panel);padding:10px 14px}
.demo-score h2{margin:0 0 6px;font-size:14px;font-weight:600}
.demo-score dl{display:flex;flex-wrap:wrap;gap:6px 22px;margin:0}
.demo-score dt{font-size:var(--fs-meta);color:var(--muted)}
.demo-score dd{margin:0;font-size:24px;font-weight:600;font-variant-numeric:tabular-nums}
.demo-score dd.ok{color:var(--ok)}
.demo-score dd.miss{color:var(--bad)}
.demo-score p{margin:6px 0 0;font-size:var(--fs-meta);color:var(--muted)}
.demo-offline{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}
.demo-offline li{display:flex;gap:6px;align-items:baseline;padding:3px 8px;border:1px solid #2f6b55;border-radius:5px;font-size:13px}
.demo-offline li span{font-weight:600;color:var(--ok)}
.demo-offline li.weak{border-color:#6d5a33}
.demo-offline li.weak span{color:var(--warn)}
@media(max-width:1200px){.demo-grid{grid-template-columns:1fr}.demo-faults{grid-template-columns:repeat(3,minmax(0,1fr))}.demo-response{max-height:520px}.demo-source{flex-direction:column;gap:2px}}
@media(max-width:720px){.demo-mode{padding:10px 12px}.demo-header{flex-direction:column;align-items:flex-start}.demo-run{flex-direction:column;align-items:stretch}.demo-faults{grid-template-columns:repeat(2,minmax(0,1fr))}.demo-score{grid-template-columns:1fr}.demo-chart{height:260px}}
</style>
