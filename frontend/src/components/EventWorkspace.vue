<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import Icon from './AppIcon.vue'
import ReviewPanel from './ReviewPanel.vue'
import EquipmentWarnings from './EquipmentWarnings.vue'
import AiForecastEvents from './AiForecastEvents.vue'
import { buildOperations, type OperationEventSpan } from '../operations'
import { operatorCopy, type OperatorLocale } from './operator-copy'
import { phrase } from '../workbench'

const props = defineProps<{
  simulation: any
  frame: number
  locale: OperatorLocale
  actor?: { username: string, role: string } | null
  initialEvent?: string
  initialSource?: string
  busy?: boolean
}>()
const emit = defineEmits<{
  frame: [number]
  navigate: [page: 'overview' | 'control' | 'data' | 'optimize']
  run: []
  method: [string]
  pause: []
}>()

type ReplayState = 'active' | 'upcoming' | 'past' | 'unknown'
const p = (zh: string, en: string, ru: string) => phrase(props.locale, zh, en, ru)
const copy = computed(() => operatorCopy[props.locale] ?? operatorCopy.en)
const uid = `events-${useId().replace(/[^\w-]/g, '')}`
const rows = computed<any[]>(() => Array.isArray(props.simulation?.timesteps) ? props.simulation.timesteps : [])
const op = computed(() => buildOperations(props.simulation, props.frame))
const typeFilter = ref('all')
const stateFilter = ref<'all' | ReplayState>('all')
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const validEvents = (value: unknown): value is string[] => Array.isArray(value)
  && value.every(item => typeof item === 'string' && item.trim().length > 0)
const hasEventEvidence = computed(() => rows.value.some(row => validEvents(row?.events)) || op.value.eventSpans.length > 0)
const completeEventEvidence = computed(() => rows.value.length > 0 && rows.value.every(row => validEvents(row?.events)))
const currentEventsKnown = computed(() => op.value.currentFrame >= 0 && validEvents(rows.value[op.value.currentFrame]?.events))
const activeCount = computed(() => currentEventsKnown.value ? op.value.eventSpans.filter(span => span.active).length : null)
const eventTypes = computed(() => [...new Set(op.value.eventSpans.map(span => span.key))])
const format = (value: unknown, digits = 0) => finite(value)
  ? new Intl.NumberFormat({ zh: 'zh-CN', en: 'en-GB', ru: 'ru-RU' }[props.locale], { maximumFractionDigits: digits }).format(value)
  : '—'
const eventLabel = (key: string) => copy.value.eventLabels[key as keyof typeof copy.value.eventLabels]
  ?? `${copy.value.otherEvent} (${key})`
const timesComplete = computed(() => rows.value.length > 0 && rows.value.every((row, index) => finite(row?.minute)
  && (index === 0 || row.minute > rows.value[index - 1]?.minute)))
const recordRange = computed(() => timesComplete.value
  ? `${format(rows.value[0]?.minute, 2)}–${format(rows.value.at(-1)?.minute, 2)} ${copy.value.minute}`
  : rows.value.length ? `${format(rows.value.length)} ${p('帧', 'frames', 'кадров')}` : '—')
const savedRecord = computed(() => props.simulation?.experiment_id !== null && props.simulation?.experiment_id !== undefined)
const recordLabel = computed(() => savedRecord.value
  ? `${p('实验', 'Experiment', 'Опыт')} #${String(props.simulation.experiment_id)}`
  : p('未保存预览', 'Unsaved preview', 'Несохранённый предпросмотр'))

function replayState(span: OperationEventSpan): ReplayState {
  if (op.value.currentFrame < 0) return 'unknown'
  if (span.active) return 'active'
  return op.value.currentFrame < span.start ? 'upcoming' : 'past'
}
function stateLabel(state: ReplayState) {
  return {
    active: p('当前发生', 'At replay cursor', 'В текущем кадре'),
    upcoming: p('尚未到达', 'Ahead of cursor', 'После текущего кадра'),
    past: p('已经经过', 'Before cursor', 'До текущего кадра'),
    unknown: p('无法判断', 'Unknown', 'Неизвестно'),
  }[state]
}
function recordState(span: OperationEventSpan) {
  if (span.end === rows.value.length - 1) return copy.value.persists
  const next = rows.value[span.end + 1]?.events
  return validEvents(next) && !next.some(key => key.trim() === span.key)
    ? p('下一帧未记录', 'Absent in next frame', 'Нет в следующем кадре')
    : p('后续记录未知', 'Next record unknown', 'Следующая запись неизвестна')
}
function interval(span: OperationEventSpan) {
  return finite(span.startMinute) && finite(span.endMinute) && span.endMinute >= span.startMinute
    ? `${format(span.startMinute, 2)}–${format(span.endMinute, 2)} ${copy.value.minute}`
    : `${p('帧', 'Frames', 'Кадры')} ${span.start + 1}–${span.end + 1}`
}
const visibleEvents = computed(() => op.value.eventSpans.filter(span =>
  (typeFilter.value === 'all' || span.key === typeFilter.value)
  && (stateFilter.value === 'all' || replayState(span) === stateFilter.value)))
const emptyMessage = computed(() => !rows.value.length ? copy.value.noFrames
  : !hasEventEvidence.value ? p('事件字段缺失或无效，无法确认是否发生事件。', 'Event fields are missing or invalid; event status is unknown.', 'Поля событий отсутствуют или некорректны; наличие событий неизвестно.')
  : op.value.eventSpans.length ? p('当前筛选下没有事件片段。', 'No event segments match these filters.', 'Нет событий по выбранным фильтрам.')
  : completeEventEvidence.value ? copy.value.noReplayEvents
  : p('可用字段中未发现事件；部分帧缺少事件记录。', 'No events in the available fields; some frames have no valid event record.', 'В доступных полях событий нет; часть кадров не содержит корректных записей.'))
function resetFilters() { typeFilter.value = 'all'; stateFilter.value = 'all' }
function seek(index: number, openOverview = false) {
  emit('pause')
  emit('frame', index)
  if (openOverview) emit('navigate', 'overview')
}
watch(() => props.simulation, resetFilters)
</script>

<template>
  <div class="event-workspace" data-workspace="events">
    <section class="event-forecast-link event-entry" data-event-entry>
      <div><h2>{{p('异常与证据','Events & evidence','События и данные')}}</h2></div>
      <a class="primary-button" href="#/workspace/assistant" data-agent-open>{{p('运维助手','Operations assistant','Помощник оператора')}}</a>
    </section>
    <EquipmentWarnings :locale="locale" :actor="actor" :initial-event="initialEvent" :initial-source="initialSource" />
    <AiForecastEvents :locale="locale" :actor="actor" :initial-event="initialEvent" />
    <details class="simulation-event-history">
      <summary><Icon name="experiments" :size="17" />{{ p('仿真实验事件与复核', 'Simulation events & review', 'События моделирования и проверка') }}<span>{{ p('独立回放记录', 'Separate replay record', 'Отдельная запись расчёта') }}</span></summary>
      <div class="simulation-event-content">
    <div class="event-context">
      <span><Icon name="clock" :size="16" />{{ p('历史回放事件', 'Replay event history', 'События записи') }}</span>
      <span class="event-record">{{ recordLabel }}</span>
      <span class="event-origin">{{ copy.simulation }} · {{ copy.disconnected }}</span>
    </div>

    <section class="event-summary" :aria-label="p('当前记录概况', 'Current record summary', 'Сводка текущей записи')">
      <article><span>{{ p('已记录事件片段', 'Recorded event segments', 'Записанные события') }}</span><strong data-event-count>{{ hasEventEvidence ? format(op.eventSpans.length) : '—' }}</strong><small>{{ completeEventEvidence ? p('当前实验完整回放', 'Full replay of this experiment', 'Полная запись текущего опыта') : p('仅统计可用事件字段', 'Available event fields only', 'Только доступные поля событий') }}</small></article>
      <article :class="{ 'event-summary-active': activeCount !== null && activeCount > 0 }"><span>{{ p('当前发生', 'At replay cursor', 'В текущем кадре') }}</span><strong data-event-active>{{ format(activeCount) }}</strong><small>{{ copy.currentTime }} · {{ format(op.current.minute, 2) }} {{ copy.minute }}</small></article>
      <article class="event-summary-range"><span>{{ p('记录范围', 'Recorded range', 'Диапазон записи') }}</span><strong>{{ recordRange }}</strong><small>{{ timesComplete ? `${format(rows.length)} ${p('帧', 'frames', 'кадров')}` : p('时间字段不完整或顺序未知', 'Time fields incomplete or order unknown', 'Время неполно или порядок неизвестен') }}</small></article>
    </section>

    <section class="event-panel" :aria-labelledby="`${uid}-heading`">
      <header class="event-panel-header"><div><h2 :id="`${uid}-heading`">{{ p('事件记录', 'Recorded events', 'Журнал событий') }}</h2><p>{{ p('按类型和回放位置筛选，定位到原始片段。', 'Filter by type and replay position, then open the recorded segment.', 'Выберите тип и положение относительно курсора, затем откройте фрагмент.') }}</p></div><span class="event-result-count" aria-live="polite">{{ format(visibleEvents.length) }} / {{ hasEventEvidence ? format(op.eventSpans.length) : '—' }}</span></header>
      <form class="event-filters" @submit.prevent>
        <label :for="`${uid}-type`">{{ p('事件类型', 'Event type', 'Тип события') }}<select :id="`${uid}-type`" v-model="typeFilter" data-event-type><option value="all">{{ p('全部类型', 'All types', 'Все типы') }}</option><option v-for="key in eventTypes" :key="key" :value="key">{{ eventLabel(key) }}</option></select></label>
        <label :for="`${uid}-state`">{{ p('回放状态', 'Replay position', 'Положение курсора') }}<select :id="`${uid}-state`" v-model="stateFilter" data-event-state><option value="all">{{ p('全部状态', 'All positions', 'Все положения') }}</option><option v-for="state in (['active', 'upcoming', 'past', 'unknown'] as const)" :key="state" :value="state">{{ stateLabel(state) }}</option></select></label>
        <button class="quiet-button" type="button" :disabled="typeFilter === 'all' && stateFilter === 'all'" @click="resetFilters"><Icon name="refresh" :size="15" />{{ p('重置筛选', 'Reset filters', 'Сбросить') }}</button>
      </form>
      <p v-if="rows.length && !completeEventEvidence" class="event-data-note" role="status"><Icon name="info" :size="16" />{{ p('部分事件字段缺失或无效。空白不代表没有事件。', 'Some event fields are missing or invalid. Missing data does not establish the absence of events.', 'Часть полей событий отсутствует или некорректна. Пропуски не означают отсутствие событий.') }}</p>
      <p v-if="visibleEvents.length" class="event-mobile-hint">{{ p('横向滑动查看完整记录与定位按钮。', 'Scroll sideways for the full record and replay action.', 'Прокрутите по горизонтали для полной записи и перехода.') }}</p>
      <div v-if="visibleEvents.length" class="event-table-scroll" tabindex="0" role="region" :aria-label="p('事件记录表，可横向滚动', 'Recorded events table, scrollable horizontally', 'Таблица событий с горизонтальной прокруткой')">
        <table class="event-table">
          <caption>{{ p('当前实验的历史回放事件', 'Replay events from the current experiment', 'События записи текущего опыта') }}</caption>
          <thead><tr><th scope="col">{{ copy.event }}</th><th scope="col">{{ copy.interval }}</th><th scope="col">{{ p('回放状态', 'Replay position', 'Положение курсора') }}</th><th scope="col">{{ p('后续记录', 'Following record', 'Следующая запись') }}</th><th scope="col">{{ p('回放', 'Replay', 'Просмотр') }}</th></tr></thead>
          <tbody>
            <tr v-for="span in visibleEvents" :key="`${span.key}:${span.start}`" :class="{ 'event-at-cursor': span.active }" :data-event-code="span.key">
              <th scope="row"><span class="event-name"><Icon name="activity" :size="16" />{{ eventLabel(span.key) }}</span><code>{{ span.key }}</code></th>
              <td class="event-interval">{{ interval(span) }}<small>{{ p('帧', 'Frames', 'Кадры') }} {{ span.start + 1 }}–{{ span.end + 1 }}</small></td>
              <td><span class="event-state-badge" :class="`state-${replayState(span)}`"><Icon v-if="span.active" name="activity" :size="13" />{{ stateLabel(replayState(span)) }}</span></td>
              <td class="event-following">{{ recordState(span) }}</td>
              <td><button class="event-locate" type="button" :aria-label="`${copy.seekEvent}: ${eventLabel(span.key)} · ${interval(span)}`" :data-event-seek="span.start" @click="seek(span.start, true)"><Icon name="play" :size="14" />{{ p('定位回放', 'Locate in replay', 'Перейти') }}</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="event-empty" role="status"><Icon name="info" :size="24" /><p>{{ emptyMessage }}</p><button v-if="op.eventSpans.length && (typeFilter !== 'all' || stateFilter !== 'all')" class="quiet-button" type="button" @click="resetFilters">{{ p('清除筛选', 'Clear filters', 'Сбросить фильтры') }}</button></div>
      <footer class="event-table-footer"><Icon name="info" :size="15" /><p>{{ p('回放状态只表示事件与当前时刻的位置关系；下一帧未记录不等于现场恢复。', 'Replay position describes the event relative to the cursor. Absence in the next frame does not establish plant recovery.', 'Положение показывает связь события с курсором. Отсутствие в следующем кадре не подтверждает восстановление объекта.') }}</p></footer>
    </section>

    <ReviewPanel :simulation="simulation" :operations="op" :locale="locale" :actor="actor" :busy="busy" @seek="seek($event)" @pause="emit('pause')" @run="emit('run')" @method="emit('method', $event)" @navigate="emit('navigate', $event)" />
      </div>
    </details>
  </div>
</template>

<style scoped>
.event-entry{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}.event-entry h2{margin:0;font-size:18px}.event-entry p{margin:4px 0 0}.event-entry a.primary-button{color:var(--text);text-decoration:none;min-height:44px;display:inline-flex;align-items:center}

.event-workspace { display: flex; flex-direction: column; gap: 18px; min-width: 0; color: #e4e6e9; font-size: 14px; }
.event-forecast-link { margin: 0; padding: 12px 16px; border: 1px solid #364966; border-radius: 8px; background: #222427; line-height: 1.8; color: #c8cace; }
.event-forecast-link a { color: #7aa4e2; text-underline-offset: 3px; }
.event-forecast-link a:focus-visible { outline: 2px solid #82a5d9; outline-offset: 3px; }
.simulation-event-history { border: 1px solid var(--border, #3f4145); border-radius: 8px; min-width: 0; }
.simulation-event-history > summary { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; padding: 16px; cursor: pointer; min-height: 44px; box-sizing: border-box; line-height: 1.6; }
.simulation-event-history > summary::before { content: '+'; font-size: 18px; width: 16px; }
.simulation-event-history[open] > summary::before { content: '−'; }
.simulation-event-history > summary > span { margin-left: auto; color: #b0b2b6; font-size: var(--fs-meta); }
.simulation-event-history > summary:focus-visible { outline: 2px solid #82a5d9; outline-offset: 3px; }
.simulation-event-content { display: flex; flex-direction: column; gap: 18px; padding: 0 16px 16px; min-width: 0; }
.event-workspace button, .event-workspace select { font: inherit; }
.event-workspace button { cursor: pointer; }
.event-workspace button:disabled { cursor: default; opacity: .5; }
.event-workspace :is(button, select):focus-visible, .event-table-scroll:focus-visible { outline: 2px solid #82a5d9; outline-offset: 3px; }
.event-context { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 16px; color: #afb1b5; font-size: var(--fs-meta); line-height: 1.6; }
.event-context > span:first-child { display: inline-flex; align-items: center; gap: 8px; color: #dfe1e5; }
.event-record { padding: 3px 9px; border: 1px solid #46484c; border-radius: 4px; color: #c3c5c9; overflow-wrap: anywhere; }
.event-origin { margin-left: auto; }
.event-summary { display: grid; grid-template-columns: 1fr 1fr 1.25fr; gap: 14px; }
.event-summary article { display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 17px 20px; background: var(--panel, #212326); border: 1px solid var(--border, #3f4145); border-radius: 8px; }
.event-summary article > span { font-size: var(--fs-meta); line-height: 1.5; color: #bfc1c4; }
.event-summary strong { font-size: 32px; line-height: 1.2; font-weight:600; color: #f1f2f5; font-variant-numeric: tabular-nums; }
.event-summary small { color: #a9abaf; font-size: var(--fs-meta); line-height: 1.6; }
.event-summary .event-summary-range strong { font-size: 26px; overflow-wrap: anywhere; }
.event-summary .event-summary-active { border-color: #917341; }
.event-summary-active strong { color: #edc782; }
.event-panel { min-width: 0; overflow: hidden; border: 1px solid var(--border, #3f4145); border-radius: 8px; background: var(--panel, #212326); }
.event-panel-header { display: flex; align-items: center; justify-content: space-between; gap: 18px; padding: 19px 20px 16px; }
.event-panel-header h2 { margin: 0; font-size: 16px; line-height: 1.5; font-weight:600; }
.event-panel-header p { margin: 5px 0 0; color: #adafb3; font-size: var(--fs-meta); line-height: 1.7; }
.event-result-count { flex: 0 0 auto; padding: 5px 9px; border: 1px solid #4c4e52; border-radius: 5px; font-size: var(--fs-meta); color: #d1d3d6; font-variant-numeric: tabular-nums; }
.event-filters { display: grid; grid-template-columns: minmax(180px, 300px) minmax(170px, 260px) auto; align-items: end; justify-content: start; gap: 12px; margin: 0 20px 18px; }
.event-filters label { display: grid; gap: 7px; min-width: 0; font-size: var(--fs-meta); color: #c5c7ca; }
.event-filters select { min-width: 0; width: 100%; min-height: 44px; padding: 8px 32px 8px 12px; border: 1px solid #505255; border-radius: 5px; background: #1a1c1f; color: #e5e6e9; }
.event-filters > button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 44px; padding: 8px 13px; font-size: var(--fs-meta); }
.event-data-note { display: flex; align-items: flex-start; gap: 8px; margin: 0 20px 16px; padding: 11px 13px; border: 1px solid #7c6845; border-radius: 5px; color: #e3c695; background: #292a25; font-size: var(--fs-meta); line-height: 1.7; }
.event-data-note svg { flex: 0 0 auto; margin-top: 2px; }
.event-mobile-hint { display: none; }
.event-table-scroll { overflow: auto; min-width: 0; scrollbar-width: thin; scrollbar-color: #495c78 #1c1e22; }
.event-table { width: 100%; min-width: 820px; border-collapse: collapse; text-align: left; font-size: 13px; line-height: 1.5; }
.event-table caption { position: absolute; width: 1px; height: 1px; padding: 0; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.event-table thead th { padding: 12px 18px; background: #1c1e22; border-top: 1px solid #3c3e42; border-bottom: 1px solid #484a4d; color: #b8babd; font-size: var(--fs-meta); font-weight:500; white-space: nowrap; }
.event-table tbody :is(th, td) { padding: 15px 18px; border-bottom: 1px solid #3b3d41; vertical-align: middle; }
.event-table tbody tr:last-child :is(th, td) { border-bottom: 0; }
.event-table tbody th { max-width: 290px; min-width: 185px; font-weight:500; }
.event-name { display: flex; align-items: center; gap: 8px; }
.event-name svg { flex: 0 0 auto; color: #bcbec1; }
.event-table code { display: block; margin: 5px 0 0 24px; color: #9a9c9f; font: 12px/1.5 Consolas, monospace; overflow-wrap: anywhere; }
.event-at-cursor { background: #27292d; }
.event-at-cursor > th { box-shadow: inset 3px 0 #dfb470; }
.event-interval { color: #d3d5d9; white-space: nowrap; font-variant-numeric: tabular-nums; }
.event-interval small { display: block; margin-top: 4px; color: #8c9eba; font-size:var(--fs-meta); }
.event-state-badge { display: inline-flex; align-items: center; gap: 5px; padding: 4px 7px; border: 1px solid #4a4c50; border-radius: 4px; background: #25272a; color: #c1c3c7; font-size: var(--fs-meta); }
.event-state-badge.state-active { border-color: #897044; background: #382f25; color: #ebc47f; }
.event-state-badge.state-upcoming { border-color: #495f81; color: #b1c9ed; background: #2d2f33; }
.event-state-badge.state-unknown { border-style: dashed; }
.event-following { color: #b0b2b6; max-width: 190px; font-size: var(--fs-meta); }
.event-locate { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 44px; padding: 9px 12px; border: 1px solid #425572; border-radius: 5px; background: #1d2737; color: #a8bfe2; white-space: nowrap; font-size: var(--fs-meta) !important; }
.event-locate:hover { background: #29374c; border-color: #7389aa; }
.event-empty { padding: 42px 24px; text-align: center; color: #b8babd; border-top: 1px solid #3c3e42; }
.event-empty > svg { margin-bottom: 8px; color: #7e95b7; }
.event-empty p { margin: 0; line-height: 1.8; }
.event-empty button { margin-top: 16px; min-height: 44px; }
.event-table-footer { display: flex; align-items: flex-start; gap: 8px; border-top: 1px solid #3e4043; padding: 13px 20px; color: #91a3bf; font-size: var(--fs-meta); line-height: 1.7; }
.event-table-footer p { margin: 0; }
.event-table-footer svg { flex: 0 0 auto; margin-top: 2px; }
.event-workspace :deep(.review-compact-actions button) { min-height: 44px; }
@media (max-width: 900px) {
  .event-summary { gap: 10px; }
  .event-summary article { padding: 15px; }
  .event-summary .event-summary-range strong { font-size: 22px; }
  .event-filters { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
  .event-filters > button { justify-self: start; }
  .event-origin { flex-basis: 100%; margin-left: 0; }
}
@media (max-width: 600px) {
  .event-workspace { gap: 14px; }
  .event-context { gap: 7px 12px; }
  .event-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .event-summary article { padding: 13px; gap: 6px; }
  .event-summary strong { font-size: 29px; }
  .event-summary .event-summary-range { grid-column: 1 / -1; display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; }
  .event-summary-range strong { grid-column: 2; grid-row: 1 / 3; text-align: right; }
  .event-panel-header { padding: 15px 14px; gap: 12px; align-items: flex-start; }
  .event-filters { margin: 0 14px 14px; gap: 11px; }
  .event-filters select { padding-left: 9px; padding-right: 23px; font-size: var(--fs-meta); }
  .event-mobile-hint { display: block; margin: 0 14px 11px; font-size: var(--fs-meta); line-height: 1.6; color: #91a3bf; }
  .event-data-note { margin-inline: 14px; }
  .event-table { min-width: 790px; }
  .event-table thead th, .event-table tbody :is(th, td) { padding-inline: 14px; }
  .event-table-footer { padding: 12px 14px; }
}
</style>
