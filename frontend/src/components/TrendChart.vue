<script lang="ts">
const groupMembers = new Map<string, number>()
</script>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { init, connect, disconnect, use, type ECharts } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, MarkLineComponent, MarkAreaComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

use([LineChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, MarkLineComponent, MarkAreaComponent, CanvasRenderer])
type Series = { name: string; values: (number | null)[]; color: string; dashed?: boolean; step?: boolean | 'start' | 'middle' | 'end' }
const props = withDefaults(defineProps<{
  series: Series[]; labels?: string[]; xValues?: number[]; breaks?: number[]; bounds?: number[];
  unit?: string; height?: number; locale?: string; cursor?: number; area?: boolean;
  xLabel?: string; xFormatter?: (value: number) => string; group?: string; zoom?: boolean; showLegend?: boolean; showStartLabel?: boolean; range?: [number, number];
  events?: { start: number; end: number; label: string; color?: string }[]
}>(), { height: 260, locale: 'en', area: false, zoom: true, showLegend: true })
const emit = defineEmits<{ select: [index: number]; range: [range: [number, number]] }>()
const canvas = ref<HTMLElement>(), selected = ref(0), reading = ref(false)
const hidden = ref<Record<string, boolean>>({}), activeRange = ref<[number, number]>([0, 100])
const cursorPosition = ref<{ left: number; top: number; height: number } | null>(null)
let chart: ECharts | undefined, observer: ResizeObserver | undefined, joinedGroup = '', cursorFrame = 0, xAxisSplits = 5
const copy = computed(() => ({
  zh: { reset: '全区间', image: '导出图', values: '读数', close: '收起读数', hint: '方向键选点 · Enter 定位', empty: '暂无可绘制数据', chart: '交互趋势图', hide: '隐藏', show: '显示', previous: '前一点', next: '后一点' },
  en: { reset: 'Full range', image: 'Export plot', values: 'Read values', close: 'Hide values', hint: 'Arrow keys: point · Enter: select', empty: 'No plottable data', chart: 'Interactive trend', hide: 'Hide', show: 'Show', previous: 'Previous point', next: 'Next point' },
  ru: { reset: 'Весь диапазон', image: 'Скачать график', values: 'Значения', close: 'Скрыть значения', hint: 'Стрелки: точка · Enter: выбор', empty: 'Нет данных для графика', chart: 'Интерактивный график', hide: 'Скрыть', show: 'Показать', previous: 'Предыдущая точка', next: 'Следующая точка' },
}[props.locale as 'zh' | 'en' | 'ru'] || { reset: 'Full range', image: 'Export plot', values: 'Read values', close: 'Hide values', hint: 'Arrow keys: point · Enter: select', empty: 'No plottable data', chart: 'Interactive trend', hide: 'Hide', show: 'Show', previous: 'Previous point', next: 'Next point' }))
const navigationCopy = computed(() => ({
  zh: { zoomIn: '放大视窗', zoomOut: '缩小视窗', range: '显示区间', controls: '图表操作', series: '曲线' },
  en: { zoomIn: 'Zoom in', zoomOut: 'Zoom out', range: 'Visible range', controls: 'Chart controls', series: 'Series' },
  ru: { zoomIn: 'Приблизить', zoomOut: 'Отдалить', range: 'Видимый диапазон', controls: 'Управление графиком', series: 'Ряды данных' },
}[props.locale as 'zh' | 'en' | 'ru'] || { zoomIn: 'Zoom in', zoomOut: 'Zoom out', range: 'Visible range', controls: 'Chart controls', series: 'Series' }))
const length = computed(() => props.series.reduce((max, s) => Math.max(max, s.values.length), 0))
// Parents may recreate these small arrays during playback. Equal content must not rebuild every curve.
const axisAndAnnotations = computed(() => JSON.stringify([props.labels, props.xValues, props.breaks, props.bounds, props.events]))
const coordinates = computed(() => {
  const values = props.xValues
  return values?.length === length.value && values.every((v, i) => Number.isFinite(v) && (!i || v > values[i - 1]!))
    ? values : Array.from({ length: length.value }, (_, i) => i)
})
const invalidCoordinates = computed(() => props.xValues !== undefined && props.xValues !== coordinates.value)
const axisWarning = computed(() => props.locale === 'zh' ? '时间轴不可用，改按样本序号显示。' : props.locale === 'ru' ? 'Временная ось недоступна: показаны номера примеров.' : 'Time coordinates unavailable; showing sample indices.')
const hasData = computed(() => props.series.some(s => s.values.some(v => typeof v === 'number' && Number.isFinite(v))))
const pointLabel = (index: number) => props.labels?.[index] ?? String(coordinates.value[index] ?? index)
const numberFormatter = computed(() => new Intl.NumberFormat(props.locale === 'zh' ? 'zh-CN' : props.locale, { maximumFractionDigits: 3 }))
const num = (v: unknown) => typeof v === 'number' && Number.isFinite(v) ? numberFormatter.value.format(v) : '—'
const rangeSpan = computed(() => activeRange.value[1] - activeRange.value[0])
const visibleRangeLabel = computed(() => {
  const xs = coordinates.value, first = xs[0], last = xs.at(-1)
  if (first === undefined || last === undefined) return '—'
  const format = (percent: number) => {
    const value = first + (last - first) * percent / 100
    // The viewport endpoints are physical coordinates, not nearby sample labels.
    return !invalidCoordinates.value && props.xFormatter ? props.xFormatter(value) : num(value)
  }
  const unit = !invalidCoordinates.value && !props.xFormatter && props.xLabel ? ` · ${props.xLabel}` : ''
  return `${format(activeRange.value[0])} — ${format(activeRange.value[1])}${unit}`
})
const escape = (v: unknown) => String(v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]!))
function nearest(value: number) {
  const xs = coordinates.value
  if (!xs.length) return 0
  let low = 0, high = xs.length - 1
  while (low < high) { const mid = (low + high) >>> 1; if (xs[mid]! < value) low = mid + 1; else high = mid }
  return low && Math.abs(xs[low - 1]! - value) < Math.abs(xs[low]! - value) ? low - 1 : low
}
function normalizeRange(range: [number, number]): [number, number] {
  const a = Number.isFinite(range[0]) ? Math.max(0, Math.min(100, range[0])) : 0
  const b = Number.isFinite(range[1]) ? Math.max(0, Math.min(100, range[1])) : 100
  return a <= b ? [a, b] : [b, a]
}
function lineData(s: Series): (number | null)[][] {
  const cuts = new Set(props.breaks || []), data: (number | null)[][] = []
  s.values.forEach((v, i) => {
    // Preserve both observations but never interpolate across a known segment boundary.
    if (i > 0 && cuts.has(i)) data.push([(coordinates.value[i - 1]! + coordinates.value[i]!) / 2, null])
    data.push([coordinates.value[i] ?? i, typeof v === 'number' && Number.isFinite(v) ? v : null])
  })
  return data
}
function updateChart() {
  if (!chart) return
  xAxisSplits = (canvas.value?.clientWidth || 700) < 430 ? 3 : 5
  selected.value = Math.max(0, Math.min(selected.value, length.value - 1))
  const legend = Object.fromEntries(props.series.map(s => [s.name, !hidden.value[s.name]]))
  const bounds = (props.bounds || []).filter(Number.isFinite)
  let min = Infinity, max = -Infinity
  // Avoid a flattened copy and argument-stack overflow on long historical series.
  for (const s of props.series) for (const value of s.values) if (typeof value === 'number' && Number.isFinite(value)) { min = Math.min(min, value); max = Math.max(max, value) }
  for (const value of bounds) { min = Math.min(min, value); max = Math.max(max, value) }
  const pad = Number.isFinite(min) ? (max - min) * .12 || Math.max(1, Math.abs(max) * .04) : 1
  const xs = coordinates.value
  chart.setOption({
    animation: false, backgroundColor: 'transparent', textStyle: { fontFamily: 'Segoe UI, Microsoft YaHei UI, Microsoft YaHei, sans-serif', fontSize: 13 },
    grid: { left: 58, right: 22, top: props.unit ? 28 : 15, bottom: props.zoom ? 64 : 32, containLabel: false },
    legend: { show: false, selected: legend },
    tooltip: {
      trigger: 'axis', confine: true, backgroundColor: '#1d1f22', borderColor: '#3b3e43', padding: [10, 12],
      textStyle: { color: '#eceef0', fontSize: 13 }, axisPointer: { type: 'line', lineStyle: { color: '#8a919a', type: 'dashed' } },
      formatter: (params: any) => {
        const first = Array.isArray(params) ? params[0] : params
        const i = nearest(Number(first?.axisValue ?? xs[0] ?? 0))
        return `<div style="font-weight:600;margin-bottom:6px">${escape(pointLabel(i))}</div>` + props.series.filter(s => !hidden.value[s.name]).map(s => `<div style="display:flex;gap:18px;justify-content:space-between"><span>${escape(s.name)}</span><b>${escape(num(s.values[i]))}${props.unit ? ` ${escape(props.unit)}` : ''}</b></div>`).join('')
      },
    },
    xAxis: {
      type: 'value', min: xs[0] ?? 0, max: xs.length > 1 ? xs.at(-1) : (xs[0] ?? 0) + 1,
      splitNumber: xAxisSplits,
      name: invalidCoordinates.value ? props.locale === 'zh' ? '样本序号' : props.locale === 'ru' ? 'Номер примера' : 'Sample index' : props.xLabel || '', nameLocation: 'middle', nameGap: 28, nameTextStyle: { color: '#aeb4bc', fontSize: 13 },
      axisLine: { lineStyle: { color: '#3b3e43' } }, axisTick: { show: false }, splitLine: { show: false },
      // A value-axis tick belongs to its own coordinate, never the nearest observation.
      axisLabel: { color: '#aeb4bc', fontSize: 13, hideOverlap: true, showMinLabel: props.showStartLabel ? true : undefined, formatter: (value: number) => !invalidCoordinates.value && props.xFormatter ? props.xFormatter(value) : num(value) },
    },
    yAxis: {
      type: 'value', name: props.unit || '', nameGap: 12, nameTextStyle: { color: '#aeb4bc', align: 'left', fontSize: 13 },
      min: Number.isFinite(min) ? min - pad : 0, max: Number.isFinite(max) ? max + pad : 1, splitNumber: 4,
      axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: '#aeb4bc', fontSize: 13, formatter: (value: number) => new Intl.NumberFormat(props.locale === 'zh' ? 'zh-CN' : props.locale, { maximumFractionDigits: Math.abs(value) < 10 ? 2 : 1, notation: Math.abs(value) >= 100000 ? 'compact' : 'standard' }).format(value) },
      splitLine: { lineStyle: { color: '#2b2e33', type: 'dashed', opacity: .65 } },
    },
    dataZoom: props.zoom ? [
      { id: 'inside', type: 'inside', xAxisIndex: 0, filterMode: 'none', zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false, preventDefaultMouseMove: false, start: activeRange.value[0], end: activeRange.value[1] },
      { id: 'slider', type: 'slider', xAxisIndex: 0, filterMode: 'none', bottom: 4, height: 18, start: activeRange.value[0], end: activeRange.value[1], showDetail: false, borderColor: '#3b3e43', backgroundColor: '#1a1c1f', fillerColor: 'rgba(111,168,255,.12)', dataBackground: { lineStyle: { color: '#5f646b' }, areaStyle: { color: '#2b2e33' } }, selectedDataBackground: { lineStyle: { color: '#6fa8ff' }, areaStyle: { color: '#24344d' } }, handleStyle: { color: '#6fa8ff', borderColor: '#cfe0ff' }, moveHandleSize: 0 },
    ] : [],
    series: [...props.series.map((s, i) => ({
      id: `trend-${i}`, name: s.name, type: 'line', data: lineData(s), step: s.step === true ? 'end' : s.step || false,
      connectNulls: false, smooth: false, showSymbol: length.value < 3, symbol: 'circle', symbolSize: 6, clip: true,
      lineStyle: { color: s.color, width: i === 0 ? 2.4 : 1.8, type: s.dashed ? 'dashed' : 'solid' }, itemStyle: { color: s.color },
      areaStyle: props.area && i === 0 ? { color: s.color, opacity: .07 } : undefined,
      emphasis: { focus: 'series', lineStyle: { width: 3 } },
    })), {
      id: 'trend-annotations', type: 'line', data: [], silent: true,
      // Limits and event regions remain visible when any observed curve is hidden.
      markLine: { silent: true, symbol: ['none', 'none'], animation: false, lineStyle: { color: '#d3a46b', type: 'dashed', width: 1 }, label: { position: 'insideEndTop', color: '#dfb883', fontSize: 12, formatter: (p: any) => num(p.value) }, data: bounds.map(yAxis => ({ yAxis })) },
      markArea: { silent: true, label: { show: false }, data: (props.events || []).filter(e => xs[e.start] !== undefined && xs[e.end] !== undefined).map(e => [{ name: e.label, xAxis: xs[e.start], itemStyle: { color: e.color || '#e9ae65', opacity: .08 } }, { xAxis: xs[e.end] }]) },
    }],
  }, { replaceMerge: ['series', 'dataZoom'], lazyUpdate: false })
  scheduleCursor()
}
function updateCursor() {
  if (!chart) return
  const index = props.cursor
  const pixel = index !== undefined && coordinates.value[index] !== undefined ? chart.convertToPixel({ xAxisIndex: 0 }, coordinates.value[index]!) as number : NaN
  const top = props.unit ? 28 : 15, bottom = chart.getHeight() - (props.zoom ? 64 : 32)
  // Graphic setOption still runs ECharts' full update pipeline; move only this overlay during playback.
  cursorPosition.value = Number.isFinite(pixel) && pixel >= 58 && pixel <= chart.getWidth() - 22 ? { left: pixel, top, height: Math.max(0, bottom - top) } : null
}
function scheduleCursor() { cancelAnimationFrame(cursorFrame); cursorFrame = requestAnimationFrame(updateCursor) }
function toggleSeries(s: Series) { hidden.value = { ...hidden.value, [s.name]: !hidden.value[s.name] }; chart?.dispatchAction({ type: hidden.value[s.name] ? 'legendUnSelect' : 'legendSelect', name: s.name, escapeConnect: true }) }
function resetRange() { activeRange.value = [0, 100]; chart?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 }); emit('range', [0, 100]) }
function zoomRange(factor: number) {
  if (!props.zoom || !hasData.value || length.value < 2 || !chart) return
  const span = Math.max(1, Math.min(100, rangeSpan.value * factor))
  const center = (activeRange.value[0] + activeRange.value[1]) / 2
  const start = Math.max(0, Math.min(100 - span, center - span / 2))
  // Use the same ECharts action as the slider to preserve linked charts and range events.
  chart.dispatchAction({ type: 'dataZoom', start, end: start + span })
}
function choose(index: number, publish = true) {
  selected.value = Math.max(0, Math.min(index, length.value - 1)); reading.value = true
  const xs = coordinates.value, x = xs[selected.value]
  if (x !== undefined && xs.length > 1) {
    const percent = (x - xs[0]!) / (xs.at(-1)! - xs[0]!) * 100, [a, b] = activeRange.value
    if (percent < a || percent > b) { const span = Math.max(1, b - a), start = Math.min(100 - span, Math.max(0, percent - span / 2)); chart?.dispatchAction({ type: 'dataZoom', start, end: start + span }) }
  }
  if (publish) emit('select', selected.value)
}
function keydown(event: KeyboardEvent) {
  if (!length.value || !['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Enter', ' '].includes(event.key)) return
  event.preventDefault()
  if (event.key === 'ArrowLeft') choose(selected.value - 1)
  else if (event.key === 'ArrowRight') choose(selected.value + 1)
  else if (event.key === 'Home') choose(0)
  else if (event.key === 'End') choose(length.value - 1)
  else choose(selected.value)
}
function exportImage() {
  if (!chart) return
  const plot = new Image(), output = document.createElement('canvas'), context = output.getContext('2d')
  if (!context) return
  const width = chart.getWidth(), height = chart.getHeight(), visible = props.series.filter(s => !hidden.value[s.name]), cursor = cursorPosition.value
  context.font = '12px Segoe UI, Microsoft YaHei, sans-serif'
  let x = 18, y = 20
  const legend = visible.map(s => {
    let label = s.name
    while (label.length > 2 && context.measureText(label).width > width - 80) label = label.slice(0, -2) + '…'
    const size = context.measureText(label).width + 48
    if (x > 18 && x + size > width - 12) { x = 18; y += 23 }
    const entry = { ...s, label, x, y }; x += size; return entry
  })
  const header = visible.length ? y + 15 : 10
  output.width = width * 2; output.height = (height + header) * 2
  plot.onload = () => {
    context.scale(2, 2); context.fillStyle = '#1a1c1f'; context.fillRect(0, 0, width, height + header)
    context.font = '12px Segoe UI, Microsoft YaHei, sans-serif'; context.textBaseline = 'middle'
    for (const item of legend) {
      context.strokeStyle = item.color; context.lineWidth = 2; context.setLineDash(item.dashed ? [5, 4] : [])
      context.beginPath(); context.moveTo(item.x, item.y); context.lineTo(item.x + 19, item.y); context.stroke()
      context.fillStyle = '#eceef0'; context.fillText(item.label, item.x + 26, item.y)
    }
    context.setLineDash([]); context.drawImage(plot, 0, header, width, height)
    if (cursor) {
      context.strokeStyle = '#eceef0'; context.lineWidth = 1; context.globalAlpha = .8; context.setLineDash([4, 4])
      context.beginPath(); context.moveTo(cursor.left, header + cursor.top); context.lineTo(cursor.left, header + cursor.top + cursor.height); context.stroke(); context.globalAlpha = 1
    }
    const link = document.createElement('a'); link.href = output.toDataURL('image/png'); link.download = 'STEAMLAB-trend.png'; link.click()
  }
  plot.src = chart.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#1a1c1f' })
}
function changeGroup(group?: string) {
  if (joinedGroup) { const count = (groupMembers.get(joinedGroup) || 1) - 1; if (count <= 0) { groupMembers.delete(joinedGroup); disconnect(joinedGroup) } else groupMembers.set(joinedGroup, count) }
  joinedGroup = group || ''; if (chart) chart.group = joinedGroup
  if (joinedGroup) { groupMembers.set(joinedGroup, (groupMembers.get(joinedGroup) || 0) + 1); connect(joinedGroup) }
}
onMounted(() => {
  if (!canvas.value) return
  if (props.range) activeRange.value = normalizeRange(props.range)
  selected.value = props.cursor ?? 0; chart = init(canvas.value, undefined, { renderer: 'canvas' })
  updateChart(); changeGroup(props.group)
  chart.on('datazoom', (event: any) => {
    const payload = event.batch?.[0] || event
    if (Number.isFinite(payload.start) && Number.isFinite(payload.end)) { activeRange.value = normalizeRange([payload.start, payload.end]); emit('range', [...activeRange.value]) }
    scheduleCursor()
  })
  chart.getZr().on('click', (event: any) => {
    if (!chart?.containPixel({ gridIndex: 0 }, [event.offsetX, event.offsetY])) return
    const point = chart.convertFromPixel({ gridIndex: 0 }, [event.offsetX, event.offsetY]) as number[]; choose(nearest(point[0]!))
  })
  observer = new ResizeObserver(() => {
    chart?.resize()
    // Update tick density when crossing the mobile width, rather than retaining
    // desktop ticks after a resize. Avoid rebuilding series on every pixel change.
    const nextSplits = (canvas.value?.clientWidth || 700) < 430 ? 3 : 5
    if (nextSplits !== xAxisSplits) updateChart()
    else scheduleCursor()
  }); observer.observe(canvas.value)
})
watch(() => [props.series, axisAndAnnotations.value, props.unit, props.locale, props.area, props.xLabel, props.xFormatter, props.zoom, props.showStartLabel], updateChart, { deep: true })
watch(() => props.cursor, index => { if (index !== undefined && Number.isInteger(index) && index >= 0 && index < length.value) selected.value = index; scheduleCursor() })
watch(() => props.group, changeGroup)
watch(() => props.range, range => { if (!range || !chart) return; const normalized = normalizeRange(range); if (normalized.some((v, i) => Math.abs(v - activeRange.value[i]!) > .001)) { activeRange.value = normalized; chart.dispatchAction({ type: 'dataZoom', start: normalized[0], end: normalized[1] }) } }, { deep: true })
onUnmounted(() => { observer?.disconnect(); cancelAnimationFrame(cursorFrame); changeGroup(); chart?.dispose(); chart = undefined })
defineExpose({ resetRange, exportImage })
</script>

<template>
  <div class="trend-chart" data-trend-chart>
    <div v-if="showLegend" class="trend-legend" :aria-label="navigationCopy.series">
      <button v-for="s in series" :key="s.name" type="button" :aria-pressed="!hidden[s.name]" :class="{ 'is-hidden': hidden[s.name] }" :title="`${hidden[s.name] ? copy.show : copy.hide} ${s.name}`" @click="toggleSeries(s)"><i :style="{ borderColor: s.color, borderStyle: s.dashed ? 'dashed' : 'solid' }"/>{{s.name}}</button>
    </div>
    <div class="trend-plot-area" :style="{ height: Math.max(160,height) + 'px' }">
      <div ref="canvas" class="trend-canvas" tabindex="0" role="application" :aria-label="`${copy.chart}: ${series.map(s=>s.name).join(', ')}. ${copy.hint}`" @keydown="keydown"/>
      <div v-if="cursorPosition" class="trend-playback-cursor" aria-hidden="true" :style="{left:cursorPosition.left+'px',top:cursorPosition.top+'px',height:cursorPosition.height+'px'}"/>
      <div v-if="!hasData" class="trend-empty">{{copy.empty}}</div>
    </div>
    <div v-if="invalidCoordinates" class="trend-axis-warning" role="status">{{axisWarning}}</div>
    <div class="trend-toolbar">
      <div class="trend-toolbar-description">
        <span v-if="zoom&&hasData" class="trend-range-label" data-trend-range><span>{{navigationCopy.range}}</span> {{visibleRangeLabel}}</span>
        <span class="trend-keyboard-hint">{{copy.hint}}</span>
      </div>
      <div class="trend-actions" role="group" :aria-label="navigationCopy.controls">
        <template v-if="zoom">
          <button type="button" class="trend-zoom-button" data-trend-zoom="in" :title="navigationCopy.zoomIn" :disabled="!hasData||length<2||rangeSpan<=1" @click="zoomRange(.5)"><span aria-hidden="true">+</span><span class="trend-sr-only">{{navigationCopy.zoomIn}}</span></button>
          <button type="button" class="trend-zoom-button" data-trend-zoom="out" :title="navigationCopy.zoomOut" :disabled="!hasData||length<2||rangeSpan>=100" @click="zoomRange(2)"><span aria-hidden="true">−</span><span class="trend-sr-only">{{navigationCopy.zoomOut}}</span></button>
          <button type="button" @click="resetRange">{{copy.reset}}</button>
        </template>
        <button type="button" :aria-expanded="reading" @click="reading=!reading">{{reading?copy.close:copy.values}}</button>
        <button type="button" :disabled="!hasData" :aria-label="copy.image" @click="exportImage">PNG ↗</button>
      </div>
    </div>
    <div v-if="reading&&length" class="trend-reading" aria-live="polite">
      <div class="trend-point-select"><button type="button" :disabled="selected===0" :aria-label="copy.previous" @click="choose(selected-1)">←</button><b>{{pointLabel(selected)}}</b><button type="button" :disabled="selected>=length-1" :aria-label="copy.next" @click="choose(selected+1)">→</button><span>{{selected+1}} / {{length}}</span></div>
      <dl><div v-for="s in series" :key="s.name"><dt><i :style="{background:s.color}"/>{{s.name}}</dt><dd>{{num(s.values[selected])}} <small>{{unit}}</small></dd></div></dl>
    </div>
  </div>
</template>

<style scoped>
.trend-playback-cursor{position:absolute;border-left:1px dashed #dfe1e5;opacity:.8;pointer-events:none;z-index:2}
.trend-axis-warning{margin:4px 12px 8px;color:#d8b77b;font-size:var(--fs-meta);line-height:1.5}
.trend-chart{min-width:0;width:100%;font-size:var(--fs-meta);color:var(--muted,#afb1b4)}.trend-legend{display:flex;flex-wrap:wrap;gap:8px 18px;padding:2px 14px 8px}.trend-legend button{display:inline-flex;align-items:center;gap:7px;padding:4px 0;border:0;background:none;color:#d4d6d9;font:inherit;cursor:pointer}.trend-legend button.is-hidden{opacity:.45}.trend-legend i{display:block;width:18px;border-top:2px solid}.trend-plot-area{position:relative;width:100%;min-width:0}.trend-canvas{width:100%;height:100%;outline-offset:-2px;border-radius:4px;touch-action:pan-y}.trend-canvas:focus-visible{outline:2px solid var(--cyan,#5b8dd9)}.trend-empty{position:absolute;inset:0;display:grid;place-items:center;pointer-events:none;color:#b5b7bb}.trend-toolbar{display:flex;justify-content:space-between;gap:8px;align-items:center;min-height:31px;padding:0 10px 5px}.trend-toolbar>div{display:flex;gap:6px;flex-wrap:wrap}.trend-toolbar button,.trend-point-select button{border:1px solid #44464a;border-radius:5px;background:#222428;color:#d3d5d9;font:inherit;padding:4px 8px;cursor:pointer}.trend-toolbar button:hover,.trend-point-select button:hover{border-color:var(--cyan,#5b8dd9);color:#f3f4f7}.trend-toolbar button:disabled,.trend-point-select button:disabled{opacity:.4;cursor:default}.trend-keyboard-hint{font-size:var(--fs-meta);color:#a0a2a5}.trend-reading{margin:4px 12px 12px;border:1px solid var(--border,#3e4043);border-radius:7px;padding:10px 12px;background:#181a1e}.trend-point-select{display:flex;align-items:center;gap:12px;color:#e0e2e6}.trend-point-select span{margin-left:auto;color:#a4a6aa}.trend-reading dl{display:flex;flex-wrap:wrap;gap:12px 28px;margin:12px 0 0}.trend-reading dl>div{min-width:100px}.trend-reading dt{display:flex;align-items:center;gap:7px;font-size:var(--fs-meta)}.trend-reading dt i{width:6px;height:6px;border-radius:50%}.trend-reading dd{font-size:16px;color:#ebecee;margin:6px 0 0;font-variant-numeric:tabular-nums}.trend-reading dd small{font-size:var(--fs-meta);color:#afb1b4}@media(max-width:700px){.trend-keyboard-hint{display:none}.trend-toolbar{justify-content:flex-end}.trend-legend{gap:4px 13px;padding-left:8px}.trend-reading dl{gap:12px}.trend-legend button{font-size:var(--fs-meta)}}
.trend-legend button{min-height:40px;max-width:100%;padding:6px 4px;color:#ebecee;text-align:left;overflow-wrap:anywhere}
.trend-legend i{flex-shrink:0}
.trend-toolbar{flex-wrap:wrap;gap:12px;padding:8px 12px 12px;align-items:flex-start}
.trend-toolbar .trend-toolbar-description{display:grid;gap:5px;min-width:0;flex:1 1 200px}
.trend-range-label{color:#ebecee;font-variant-numeric:tabular-nums;overflow-wrap:anywhere;line-height:1.55}
.trend-range-label>span{color:#b5b7bb;margin-right:7px}
.trend-keyboard-hint{color:#b5b7bb;line-height:1.5}
.trend-toolbar .trend-actions{gap:6px;align-items:center}
.trend-toolbar button,.trend-point-select button{min-height:40px;min-width:40px;padding:8px 10px;border-radius:7px;color:#ebecee;line-height:1.4}
.trend-toolbar button:hover:not(:disabled),.trend-point-select button:hover:not(:disabled){border-color:#6495df;background:#2b2d30}
.trend-toolbar button:focus-visible,.trend-legend button:focus-visible,.trend-point-select button:focus-visible{outline:2px solid #6495df;outline-offset:3px}
.trend-toolbar .trend-zoom-button{font-size:20px;padding:4px}
.trend-point-select{flex-wrap:wrap;gap:10px}
.trend-point-select b{min-width:0;overflow-wrap:anywhere}
.trend-sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
@media(max-width:700px){.trend-toolbar{justify-content:flex-start}.trend-toolbar-description{flex-basis:100%}.trend-legend button,.trend-toolbar button,.trend-point-select button{min-height:44px}.trend-toolbar .trend-zoom-button,.trend-point-select button{min-width:44px}.trend-legend button{font-size:var(--fs-meta)}.trend-actions{width:100%}}
</style>
