<script setup lang="ts">
// Knowledge graph drawing (2026-11-26): plant parts as boxes laid out along the process (air -> flue gas, drum ->
// steam outlet, desuperheater), measured points inside them, learned edges as arrows. Solid accent arrows are on the
// process skeleton and used for diagnosis; dashed grey ones were learned but contradict the skeleton.
// In simulation mode the points are tinted by their residual z-score and the diagnosed root and its edges are marked.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

export type KgEdge = { id: string; source: string; target: string; gain_test: number; lag_s: number; sign: number; confidence: 'high' | 'low' }
const props = defineProps<{
  edges: KgEdge[]; selectedEdge?: string | null; selectedNode?: string | null
  z?: Record<string, number>; threshold?: number; root?: string | null; truth?: string | null; path?: string[]
}>()
const emit = defineEmits<{ edge: [id: string]; node: [key: string] }>()
const { t } = useI18n()

const PARTS: Record<string, { x: number; y: number; w: number; h: number }> = {
  air: { x: 20, y: 170, w: 170, h: 200 },
  flue: { x: 260, y: 20, w: 290, h: 112 },
  drum: { x: 290, y: 212, w: 180, h: 112 },
  steam: { x: 610, y: 150, w: 236, h: 262 },
  desuperheater: { x: 290, y: 424, w: 390, h: 100 },
}
const NODES: Record<string, { x: number; y: number; part: string; side?: 'right' }> = {
  primary_air_flow: { x: 105, y: 238, part: 'air' }, secondary_air_flow: { x: 105, y: 318, part: 'air' },
  oxygen_left: { x: 335, y: 82, part: 'flue' }, oxygen_right: { x: 475, y: 82, part: 'flue' },
  drum_pressure: { x: 380, y: 266, part: 'drum' },
  steam_flow: { x: 650, y: 205, part: 'steam', side: 'right' }, steam_pressure: { x: 650, y: 283, part: 'steam', side: 'right' }, steam_temperature_c: { x: 650, y: 361, part: 'steam', side: 'right' },
  desuperheater_valve: { x: 395, y: 474, part: 'desuperheater', side: 'right' }, desuperheating_water_flow: { x: 575, y: 474, part: 'desuperheater', side: 'right' },
}
const R = 17

function geometry(e: KgEdge, i: number) {
  const a = NODES[e.source], b = NODES[e.target]
  if (!a || !b) return null
  const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1
  const ux = dx / len, uy = dy / len
  const bend = 18 + (i % 3) * 10
  const sx = a.x + ux * R, sy = a.y + uy * R, ex = b.x - ux * (R + 6), ey = b.y - uy * (R + 6)
  const cx = (sx + ex) / 2 - uy * bend, cy = (sy + ey) / 2 + ux * bend
  return { d: `M${sx},${sy} Q${cx},${cy} ${ex},${ey}`, lx: (sx + 2 * cx + ex) / 4, ly: (sy + 2 * cy + ey) / 4 }
}
const drawn = computed(() => props.edges.map((e, i) => ({ e, g: geometry(e, i) })).filter(x => x.g))
const onPath = (id: string) => (props.path || []).includes(id)
const focus = computed(() => props.selectedNode || null)
const dim = (e: KgEdge) => !!focus.value && e.source !== focus.value && e.target !== focus.value

function tint(key: string) {
  const z = props.z?.[key]
  if (z === undefined) return undefined
  const th = props.threshold || 5
  const r = Math.min(1, Math.max(0, (z - 1) / th))
  return `color-mix(in srgb, var(--alarm-high) ${Math.round(r * 85)}%, var(--surface-2))`
}
</script>

<template>
  <svg class="kg" viewBox="0 0 860 536" role="group" :aria-label="t('kg.graph.aria')">
    <defs>
      <marker id="kg-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerUnits="userSpaceOnUse" markerWidth="11" markerHeight="11" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(--accent)" /></marker>
      <marker id="kg-arrow-low" viewBox="0 0 10 10" refX="8" refY="5" markerUnits="userSpaceOnUse" markerWidth="10" markerHeight="10" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(--muted)" /></marker>
      <marker id="kg-arrow-hot" viewBox="0 0 10 10" refX="8" refY="5" markerUnits="userSpaceOnUse" markerWidth="12" markerHeight="12" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(--alarm-high)" /></marker>
    </defs>
    <g v-for="(p, key) in PARTS" :key="key" class="part">
      <rect :x="p.x" :y="p.y" :width="p.w" :height="p.h" rx="10" />
      <text :x="p.x + 10" :y="p.y + 18" class="part-label">{{ t('kg.parts.' + key) }}</text>
    </g>
    <g v-for="{ e, g } in drawn" :key="e.id" class="edge" :class="[e.confidence, { sel: selectedEdge === e.id, hot: onPath(e.id), dim: dim(e) }]"
       tabindex="0" role="button" :aria-label="t('kg.graph.edgeAria', { a: t('kg.points.' + e.source), b: t('kg.points.' + e.target), g: Math.round(e.gain_test * 100) })"
       :data-kg-edge="e.id" @click="emit('edge', e.id)" @keydown.enter.prevent="emit('edge', e.id)" @keydown.space.prevent="emit('edge', e.id)">
      <path class="hit" :d="g!.d" />
      <path class="line" :d="g!.d" :stroke-width="1.2 + e.gain_test * 5"
            :marker-end="onPath(e.id) ? 'url(#kg-arrow-hot)' : e.confidence === 'high' ? 'url(#kg-arrow)' : 'url(#kg-arrow-low)'" />
    </g>
    <g v-for="(n, key) in NODES" :key="key" class="node" :class="{ sel: selectedNode === key, root: root === key, truth: truth === key }"
       tabindex="0" role="button" :aria-label="t('kg.points.' + key)" :data-kg-node="key"
       @click="emit('node', key)" @keydown.enter.prevent="emit('node', key)" @keydown.space.prevent="emit('node', key)">
      <circle :cx="n.x" :cy="n.y" :r="R" :style="tint(key) ? { fill: tint(key) } : undefined" />
      <text v-if="z && z[key] !== undefined" :x="n.x" :y="n.y + 4" class="z">{{ z[key].toFixed(1) }}</text>
      <text v-if="n.side === 'right'" :x="n.x + R + 8" :y="n.y + 4" class="label side">{{ t('kg.short.' + key) }}</text>
      <text v-else :x="n.x" :y="n.y + R + 15" class="label">{{ t('kg.short.' + key) }}</text>
    </g>
  </svg>
</template>

<style scoped>
.kg { width: 100%; height: auto; display: block; user-select: none; }
.part rect { fill: var(--surface-2); stroke: var(--line); }
.part-label { fill: var(--muted); font-size: var(--fs-meta); }
.edge { cursor: pointer; outline: none; }
.edge .hit { stroke: transparent; stroke-width: 14; fill: none; }
.edge .line { fill: none; stroke: var(--accent); opacity: .85; }
.edge.low .line { stroke: var(--muted); stroke-dasharray: 5 4; opacity: .6; }
.edge.dim .line { opacity: .12; }
.edge.sel .line, .edge:focus-visible .line { stroke: var(--text); opacity: 1; }
.edge.hot .line { stroke: var(--alarm-high); opacity: 1; }
.node { cursor: pointer; outline: none; }
.node circle { fill: var(--surface); stroke: var(--accent); stroke-width: 2; }
.node.sel circle, .node:focus-visible circle { stroke: var(--text); stroke-width: 3; }
.node.truth circle { stroke: var(--tour); stroke-width: 3; stroke-dasharray: 4 3; }
.node.root circle { stroke: var(--alarm-high); stroke-width: 4; }
.label { fill: var(--text-2); font-size: var(--fs-meta); text-anchor: middle; paint-order: stroke; stroke: var(--surface-2); stroke-width: 4px; stroke-linejoin: round; }
.label.side { text-anchor: start; }
.z { fill: var(--text); font-size: var(--fs-tiny); text-anchor: middle; font-variant-numeric: tabular-nums; pointer-events: none; }
</style>
