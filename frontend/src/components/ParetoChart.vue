<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

type Point = { id?: string; fuel: number; unmet: number; oversupply?: number; solver_success?: boolean }

const props = defineProps<{
  points: Point[]
  selected: number
  locale: string
  fuelLabel: string
  unmetLabel: string
  selectedLabel: string
}>()
const emit = defineEmits<{ select: [index: number] }>()

const plot = ref<HTMLElement>()
const width = ref(760)
const height = ref(330)
const padding = { left: 55, right: 25, top: 35, bottom: 48 }
let observer: ResizeObserver | undefined

onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    if (!entry) return
    // Match SVG units to CSS pixels so labels do not shrink with the panel.
    width.value = Math.max(1, entry.contentRect.width)
    height.value = Math.max(1, entry.contentRect.height)
  })
  if (plot.value) observer.observe(plot.value)
})
onUnmounted(() => observer?.disconnect())

const validPoints = computed(() => props.points
  .map((point, index) => ({ ...point, index }))
  .filter(point => Number.isFinite(point.fuel) && Number.isFinite(point.unmet)))
const plotWidth = computed(() => Math.max(1, width.value - padding.left - padding.right))
const plotHeight = computed(() => Math.max(1, height.value - padding.top - padding.bottom))
const xTickCount = computed(() => plotWidth.value < 320 ? 3 : 5)
const yTickCount = computed(() => plotHeight.value < 150 ? 3 : 5)

const xExtent = computed(() => {
  if (!validPoints.value.length) return [0, 1]
  const values = validPoints.value.map(point => point.unmet)
  const minimum = Math.min(0, ...values)
  const maximum = Math.max(0, ...values)
  const margin = (maximum - minimum) * 0.06 || 0.05
  return [minimum < 0 ? minimum - margin : 0, maximum + margin]
})
const yExtent = computed(() => {
  if (!validPoints.value.length) return [0, 1]
  const values = validPoints.value.map(point => point.fuel)
  const minimum = Math.min(...values)
  const maximum = Math.max(...values)
  const margin = (maximum - minimum) * 0.12 || Math.max(1, Math.abs(maximum) * 0.05)
  return [minimum >= 0 ? Math.max(0, minimum - margin) : minimum - margin, maximum + margin]
})

const x = (value: number) => padding.left
  + (value - xExtent.value[0]!) / (xExtent.value[1]! - xExtent.value[0]!) * plotWidth.value
const y = (value: number) => padding.top
  + (yExtent.value[1]! - value) / (yExtent.value[1]! - yExtent.value[0]!) * plotHeight.value
const ticks = (extent: number[], count: number) => Array.from({ length: count }, (_, index) =>
  extent[0]! + index / (count - 1) * (extent[1]! - extent[0]!))
const xTicks = computed(() => ticks(xExtent.value, xTickCount.value))
const yTicks = computed(() => ticks(yExtent.value, yTickCount.value))
const copy = computed(() => ({
  zh: { balanced: '供需匹配', shortfall: '缺供', oversupply: '过供', failed: '求解失败', unconfirmed: '求解未确认', solver: '失败 / 未确认', legend: '方案状态', empty: '暂无可绘制方案' },
  en: { balanced: 'Demand matched', shortfall: 'Shortfall', oversupply: 'Oversupply', failed: 'Solver failed', unconfirmed: 'Solver unconfirmed', solver: 'Failed / unconfirmed', legend: 'Solution status', empty: 'No plottable solutions' },
  ru: { balanced: 'Спрос покрыт', shortfall: 'Недопоставка', oversupply: 'Избыток', failed: 'Ошибка решения', unconfirmed: 'Решение не подтверждено', solver: 'Ошибка / не подтверждено', legend: 'Статус решения', empty: 'Нет данных для графика' },
}[props.locale as 'zh' | 'en' | 'ru'] || { balanced: 'Demand matched', shortfall: 'Shortfall', oversupply: 'Oversupply', failed: 'Solver failed', unconfirmed: 'Solver unconfirmed', solver: 'Failed / unconfirmed', legend: 'Solution status', empty: 'No plottable solutions' }))
function pointKind(point: Point) {
  if (point.solver_success !== true) return 'solver'
  if (point.unmet > 1e-5) return 'shortfall'
  if ((point.oversupply ?? 0) > 1e-5) return 'oversupply'
  return 'balanced'
}
function pointStatus(point: Point) {
  const states: string[] = []
  if (point.solver_success !== true) states.push(point.solver_success === false ? copy.value.failed : copy.value.unconfirmed)
  if (point.unmet > 1e-5) states.push(copy.value.shortfall)
  if ((point.oversupply ?? 0) > 1e-5) states.push(copy.value.oversupply)
  return states.join(' · ') || copy.value.balanced
}

function number(value: number, digits = 3) {
  return new Intl.NumberFormat(props.locale === 'zh' ? 'zh-CN' : props.locale, {
    maximumFractionDigits: digits,
  }).format(Object.is(value, -0) ? 0 : value)
}
function tickLabel(value: number, extent: number[], count: number) {
  const step = (extent[1]! - extent[0]!) / (count - 1)
  const digits = Math.min(6, Math.max(0, 1 - Math.floor(Math.log10(step))))
  return number(value, digits)
}
function pointLabel(point: Point & { index: number }) {
  const surplus = typeof point.oversupply === 'number' && Number.isFinite(point.oversupply) ? `, ${copy.value.oversupply} ${number(point.oversupply)} t/h` : ''
  return `${props.selectedLabel} ${point.index + 1}: ${pointStatus(point)}. ${props.fuelLabel} ${number(point.fuel)} kg/h, ${props.unmetLabel} ${number(point.unmet)} t/h${surplus}`
}
function selectFromKey(event: KeyboardEvent, index: number) {
  if (event.key !== 'Enter' && event.key !== ' ') return
  event.preventDefault()
  emit('select', index)
}
</script>

<template>
  <div class="pareto-chart">
    <div ref="plot" class="pareto-plot">
    <svg :viewBox="`0 0 ${width} ${height}`" role="group" :aria-label="`${fuelLabel} / ${unmetLabel}`">
      <g class="pareto-grid" aria-hidden="true">
        <g v-for="(value, index) in yTicks" :key="`y-${index}`">
          <line :x1="padding.left" :x2="width-padding.right" :y1="y(value)" :y2="y(value)" />
          <text :x="padding.left-9" :y="y(value)+4" text-anchor="end">{{ tickLabel(value, yExtent, yTickCount) }}</text>
        </g>
        <g v-for="(value, index) in xTicks" :key="`x-${index}`">
          <line :x1="x(value)" :x2="x(value)" :y1="padding.top" :y2="height-padding.bottom" />
          <text :x="x(value)" :y="height-padding.bottom+19" :text-anchor="index===0?'start':index===xTicks.length-1?'end':'middle'">{{ tickLabel(value, xExtent, xTickCount) }}</text>
        </g>
        <path class="pareto-axis" :d="`M ${padding.left} ${padding.top} V ${height-padding.bottom} H ${width-padding.right}`" />
        <text :x="padding.left" y="17" class="pareto-axis-label">{{ fuelLabel }} · kg/h</text>
        <text :x="width-padding.right" :y="height-9" text-anchor="end" class="pareto-axis-label">{{ unmetLabel }} · t/h</text>
      </g>
      <g
        v-for="point in validPoints"
        :key="point.id ?? point.index"
        class="pareto-point"
        :class="{ 'is-selected': point.index === selected, 'has-shortfall':point.unmet>1e-5, 'has-oversupply':(point.oversupply??0)>1e-5, 'solver-failed':point.solver_success!==true }"
        :data-point-status="pointKind(point)"
        role="button"
        tabindex="0"
        :aria-label="pointLabel(point)"
        :aria-pressed="point.index === selected"
        @click="emit('select', point.index)"
        @keydown="selectFromKey($event, point.index)"
      >
        <title>{{ pointLabel(point) }}</title>
        <circle class="pareto-hit" :cx="x(point.unmet)" :cy="y(point.fuel)" r="20" />
        <circle class="pareto-halo" :cx="x(point.unmet)" :cy="y(point.fuel)" r="12" />
        <g :transform="`translate(${x(point.unmet)},${y(point.fuel)})`" aria-hidden="true" class="pareto-symbol">
          <path v-if="pointKind(point)==='solver'" class="pareto-marker marker-cross" d="M -5 -5 L 5 5 M 5 -5 L -5 5" />
          <path v-else-if="pointKind(point)==='shortfall'" class="pareto-marker" d="M 0 -7 L 7 6 L -7 6 Z" />
          <path v-else-if="pointKind(point)==='oversupply'" class="pareto-marker" d="M 0 -7 L 7 0 L 0 7 L -7 0 Z" />
          <circle v-else class="pareto-marker" :r="point.index===selected?6:5" />
        </g>
      </g>
    </svg>
    <span v-if="!validPoints.length" class="pareto-empty">{{copy.empty}}</span>
    </div>
    <div class="pareto-status-legend" role="group" :aria-label="copy.legend">
      <span><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="4.5" class="legend-balanced" /></svg>{{copy.balanced}}</span>
      <span><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M 10 3 L 17 16 L 3 16 Z" class="legend-shortfall" /></svg>{{copy.shortfall}}</span>
      <span><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M 10 3 L 17 10 L 10 17 L 3 10 Z" class="legend-oversupply" /></svg>{{copy.oversupply}}</span>
      <span><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M 5 5 L 15 15 M 15 5 L 5 15" class="legend-solver" /></svg>{{copy.solver}}</span>
    </div>
  </div>
</template>

<style scoped>
.pareto-chart { position: relative; display:flex; flex-direction:column; min-width: 0; min-height: 0; }
.pareto-plot { position:relative; flex:1; min-height:160px; min-width:0; }
.pareto-plot > svg { display: block; width: 100%; height: 100%; overflow: visible; position:absolute; inset:0; }
.pareto-chart text { font-size: var(--fs-meta); fill: #b5b7bb; font-variant-numeric: tabular-nums; }
.pareto-grid line { stroke: #333538; stroke-dasharray: 3 6; }
.pareto-grid .pareto-axis { fill: none; stroke: #4e5053; }
.pareto-chart .pareto-axis-label { fill: #b5b7bb; }
.pareto-point { cursor: pointer; outline: none; }
.pareto-point .pareto-hit { fill: transparent; stroke: none; pointer-events: all; }
.pareto-point .pareto-halo { fill: none; stroke: transparent; stroke-width: 1.5; pointer-events: none; }
.pareto-symbol { pointer-events:none; }
.pareto-point .pareto-marker { fill: #6495df; stroke: #1b1d21; stroke-width: 1.5; pointer-events: none; }
.pareto-point.has-shortfall .pareto-marker { fill: #dcb87b; }
.pareto-point.has-oversupply:not(.has-shortfall) .pareto-marker { fill: #9fb8dd; }
.pareto-point.solver-failed .pareto-marker { fill: none; stroke:#e49aab; stroke-width:3; stroke-linecap:round; }
.pareto-point.is-selected .pareto-halo { fill: #ffffff12; stroke: #eef0f3; }
.pareto-point:hover .pareto-halo { stroke:#b5b7bb; }
.pareto-point:focus-visible .pareto-halo { stroke: #f5f6f8; stroke-width: 2; }
.pareto-status-legend{display:flex;gap:6px 18px;flex-wrap:wrap;padding:8px 12px 12px;flex-shrink:0;color:#b5b7bb;font-size:var(--fs-meta);line-height:1.5}
.pareto-status-legend>span{display:inline-flex;align-items:center;gap:6px;max-width:100%;overflow-wrap:anywhere}
.pareto-status-legend svg{width:20px;height:20px;flex-shrink:0}
.legend-balanced{fill:#6495df}.legend-shortfall{fill:#dcb87b}.legend-oversupply{fill:#9fb8dd}.legend-solver{fill:none;stroke:#e49aab;stroke-width:2.5;stroke-linecap:round}
.pareto-empty{position:absolute;inset:0;display:grid;place-items:center;color:#b5b7bb;font-size:13px;pointer-events:none}
@media(max-width:700px){.pareto-hit{r:22px}.pareto-status-legend{gap:6px 12px}}
</style>
