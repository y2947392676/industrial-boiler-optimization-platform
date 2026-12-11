<script setup lang="ts">
import { token } from '../chart-colors'
// Per-source 3D plant (preview, 2026-12-03). Same role and look as PlantTwin.vue (labels, value tags, alarm marking,
// callout, flow dots, movie mode), but the scene is the plant the data source describes: a coal-fired boiler island,
// a refinery steam boiler, or the building-305 hot-water hall. Camera, tour stops and effects (furnace peep holes,
// control screens, plumes, fan rotors, flare) come from anchors.json exported with each Blender scene.
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { dataName } from '../state'
import { v3SceneUrl, v3Pipes, v3Anchors, type V3Kind, type V3Pipe, type V3Anchors } from '../plant-v3'
import { XCOLOR, xrayScene } from '../plant-xray'
import { createXray, type Xray } from './xray3d'

export type Mark = { node: string; level: 'high' | 'medium' | 'low'; unacked: boolean }
export type BoilerLabel = { index: number; name: string; bound: boolean; alarms: number; unacked: number; level: Mark['level'] | null }
export type ValueTag = { key: string; node: string; name: string; value: string; unit: string; level: Mark['level'] | null }
export type Flow = { system: string; speed: number; boilers: number[]; inferred?: boolean }
export type Fire = { boiler: number; level: number; stale?: boolean }
const props = defineProps<{ kind: V3Kind; boilers: BoilerLabel[]; marks: Mark[]; focus: string | null; tags?: ValueTag[]; flows?: Flow[]; fires?: Fire[]; values?: Record<string, string[]>; inset?: { left: number; right: number } }>()
const emit = defineEmits<{ pick: [hit: { unit: string; part: string; node: string }]; clear: []; fallback: [] }>()
const { t, te, locale } = useI18n()

const host = ref<HTMLDivElement | null>(null), status = ref<'loading' | 'ready' | 'failed'>('loading')
const labelEls = ref<HTMLElement[]>([]), tagEls = ref<Record<string, HTMLElement>>({}), bubble = ref<HTMLElement | null>(null), ring = ref<SVGCircleElement | null>(null)
const arrow = ref<SVGLineElement | null>(null), halo = ref<SVGLineElement | null>(null), movieEl = ref<HTMLElement | null>(null), dockEl = ref<HTMLElement | null>(null)
const calloutVisible = ref(false)
/* Reveal (cutaway + glass pipes, 2026-12-09): on by default, remembered per browser. One guide (process steps) replaces the old movie tour. */
const XRAY_KEY = 'boiler-3d-xray'
const xrayOn = ref((() => { try { return localStorage.getItem(XRAY_KEY) !== 'off' } catch { return true } })())
const xStage = ref<string | null>(null), guiding = ref(false), xLabelEls = ref<Record<string, HTMLElement>>({})
const xDef = xrayScene(props.kind), xSystems = ref<string[]>([]), xStageSystems = ref<Record<string, string[]>>({}), infoOpen = ref(false)
// Overlays centre on the free part of the stage (between the side panels).
const legendSystems = computed(() => xStage.value ? (xStageSystems.value[xStage.value] ?? xSystems.value) : xSystems.value)
const centred = computed(() => ({ left: `calc(${props.inset?.left ?? 0}px + (100% - ${(props.inset?.left ?? 0) + (props.inset?.right ?? 0)}px) / 2)`, maxWidth: `calc(100% - ${(props.inset?.left ?? 0) + (props.inset?.right ?? 0) + 24}px)` }))
const hex = (n: number) => '#' + n.toString(16).padStart(6, '0')
const LEVEL = { high: 0xf0675f, medium: 0xee8a35, low: 0xe3c14e } as const
/* Plant scale per scene: label lift, minimum fly distance, clip planes, orbit limit, shadow extent, dot speed (m/s). */
const SCALE = {
  coal: { pull: 1.6, home: 0.62, label: 2.5, fly: 16, near: 0.5, far: 2000, maxDist: 320, shadow: 95, dot: 6, dotSize: 0.35, dotGap: 3 },
  refinery: { pull: 1.6, home: 0.7, label: 1.5, fly: 9, near: 0.3, far: 1500, maxDist: 260, shadow: 70, dot: 3.5, dotSize: 0.25, dotGap: 2 },
  hotwater: { pull: 1.35, home: 0.5, label: 0.5, fly: 3.2, near: 0.1, far: 500, maxDist: 70, shadow: 26, dot: 1.4, dotSize: 0.12, dotGap: 1.2 },
} as const
const S = () => SCALE[props.kind]

/* eslint-disable @typescript-eslint/no-explicit-any */
let THREE: any, renderer: any, scene: any, camera: any, controls: any, root: any, frame = 0, observer: ResizeObserver | undefined
let nodes = new Map<string, any>(), meshesOf = new Map<string, any[]>(), flight: { from: any; to: any; fromTarget: any; toTarget: any; start: number; ms?: number } | null = null
let down: { x: number; y: number } | null = null, disposed = false, home: { position: any; target: any }, last = 0
let anchors: V3Anchors | null = null, composer: any = null, bloom: any = null, xr: Xray | null = null, groundMesh: any = null
const reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches

let effectTextures: any[] = []
function glowTexture(stops: [number, string][]) {
  const c = document.createElement('canvas'); c.width = c.height = 64
  const g = c.getContext('2d')!, grad = g.createRadialGradient(32, 32, 0, 32, 32, 32)
  for (const [at, color] of stops) grad.addColorStop(at, color)
  g.fillStyle = grad; g.fillRect(0, 0, 64, 64)
  const texture = new THREE.CanvasTexture(c); texture.colorSpace = THREE.SRGBColorSpace; effectTextures.push(texture); return texture
}
/* ---- Effects from anchors.json ----
   peep: furnace observation ports glow with the firing level (no flame through the casing); displays: control screens of
   the hot-water boilers (amber firing, blue-grey stopped, dim on a last-valid value); plumes: vapour or haze at stacks;
   fans: rotors spin with their system's flow; flare: the refinery flare (context, always burning). All illustrative. */
type Particle = { sprite: any; age: number; life: number; v: any }
let peeps: { boiler: number; meshes: any[] }[] = [], displays: { boiler: number; meshes: any[] }[] = []
let plumes: { boiler: number; origin: any; scale: number; haze: boolean; pool: Particle[]; spawn: number }[] = []
let fans: { rotor: any; axis: any; system: string; boiler: number }[] = [], flares: { origin: any; pool: Particle[] }[] = []
const level = (boiler: number) => boiler < 0 ? Math.max(0, ...(props.fires ?? []).map(f => f.level)) : props.fires?.find(f => f.boiler === boiler)?.level ?? 0
function meshesUnder(name: string, test: RegExp) { const out: any[] = []; nodes.get(name)?.traverse((o: any) => { if (o.isMesh && test.test(o.material?.name ?? '')) out.push(o) }); return out }
function pool(count: number, texture: any, color: number, additive = false) {
  const list: Particle[] = []
  for (let k = 0; k < count; k++) {
    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, color, transparent: true, depthWrite: false, blending: additive ? THREE.AdditiveBlending : THREE.NormalBlending }))
    sprite.visible = false; sprite.renderOrder = 3; sprite.raycast = () => {}; scene.add(sprite); list.push({ sprite, age: 0, life: 0, v: new THREE.Vector3() })
  }
  return list
}
function buildEffects() {
  const fx = anchors?.effects ?? {}
  for (const p of fx.peep ?? []) { const m = meshesUnder(p.node, /Peep_Glow/); if (m.length) peeps.push({ boiler: p.boiler, meshes: m }) }
  for (const d of fx.displays ?? []) { const m = meshesUnder(d.node, /Display_Glass/); if (m.length) displays.push({ boiler: d.boiler, meshes: m }) }
  const puff = glowTexture([[0, 'rgba(236,238,240,0.85)'], [0.5, 'rgba(210,214,218,0.4)'], [1, 'rgba(200,204,210,0)']])
  for (const p of fx.plumes ?? []) {
    const anchor = nodes.get(p.anchor); if (!anchor) continue
    plumes.push({ boiler: p.boiler, origin: anchor.getWorldPosition(new THREE.Vector3()), scale: p.scale, haze: p.colour === 'haze', pool: pool(36, puff, p.colour === 'haze' ? 0xb9bcc0 : 0xe8eaec), spawn: 0 })
  }
  for (const f of fx.fans ?? []) {
    const rotor = nodes.get(f.node); if (!rotor) continue
    // The exported rotor carries its offset twice (blade geometry sits at 2x the pivot, outside the housing), so spinning
    // the node swung the blades around a wide circle in mid-air (2026-12-09). Centre the blades on the pivot first.
    const centre = rotor.worldToLocal(new THREE.Box3().setFromObject(rotor).getCenter(new THREE.Vector3()))
    for (const child of rotor.children) child.position.sub(centre)
    fans.push({ rotor, axis: new THREE.Vector3(...f.axis).normalize(), system: f.system, boiler: f.boiler })
  }
  const fire = glowTexture([[0, 'rgba(255,250,220,1)'], [0.3, 'rgba(255,190,80,0.8)'], [0.7, 'rgba(255,80,20,0.3)'], [1, 'rgba(255,40,0,0)']])
  for (const f of fx.flare ?? []) { const anchor = nodes.get(f.anchor); if (anchor) flares.push({ origin: anchor.getWorldPosition(new THREE.Vector3()), pool: pool(14, fire, 0xffffff, true) }) }
}
function emit1(list: Particle[], init: (p: Particle) => void) { const p = list.find(x => !x.sprite.visible); if (!p) return; p.age = 0; p.sprite.visible = true; init(p) }
function stepEffects(dt: number, now: number) {
  let lit = 0, firing = 0
  const flicker = reduced ? 1 : 0.85 + 0.15 * Math.sin(now / 53) * Math.sin(now / 137)
  for (const p of peeps) {
    const l = Math.min(1.5, level(p.boiler)), on = l > 0.02
    if (on) lit++
    for (const mesh of p.meshes) if (mesh.material.emissive) { mesh.material.emissive.setHex(on ? 0xff8a30 : 0x2a1a10); mesh.material.emissiveIntensity = on ? (0.8 + 1.6 * l) * flicker : 0.3 }
  }
  for (const d of displays) {
    const fire = props.fires?.find(x => x.boiler === d.boiler)
    const state = !fire ? 'none' : fire.level <= 0.02 ? 'stopped' : fire.stale ? 'stale' : 'firing'
    if (state === 'firing' || state === 'stale') firing++
    if (props.marks.some(m => m.node === `boiler-${d.boiler}__Display`)) continue
    for (const mesh of d.meshes) {
      if (!mesh.material.emissive) continue
      mesh.material.emissive.setHex(state === 'firing' || state === 'stale' ? 0xffa04a : state === 'stopped' ? 0x5f9ed8 : 0)
      mesh.material.emissiveIntensity = state === 'firing' ? 0.6 + 0.6 * Math.min(1.2, fire!.level) : state === 'stale' ? 0.35 : state === 'none' ? 0 : 0.3
    }
  }
  for (const plume of plumes) {
    const l = Math.min(1.5, level(plume.boiler))
    if (l > 0.02 && !reduced) {
      plume.spawn += dt * (3 + 5 * l)
      while (plume.spawn >= 1) {
        plume.spawn -= 1
        emit1(plume.pool, p => {
          p.life = (2.4 + Math.random() * 1.4) * Math.sqrt(plume.scale)
          p.v.set((0.15 + Math.random() * 0.2) * plume.scale, (0.8 + Math.random() * 0.4) * plume.scale, (Math.random() - 0.5) * 0.2 * plume.scale)
          p.sprite.position.copy(plume.origin)
        })
      }
    }
    for (const p of plume.pool) {
      if (!p.sprite.visible) continue
      p.age += dt
      const k = p.age / p.life
      if (k >= 1) { p.sprite.visible = false; continue }
      p.sprite.position.addScaledVector(p.v, dt)
      const size = (0.4 + 1.8 * k) * (0.7 + 0.4 * l) * plume.scale
      p.sprite.scale.set(size, size, 1)
      p.sprite.material.opacity = (plume.haze ? 0.28 : 0.6) * (1 - k) * Math.min(1, k * 6)
    }
  }
  for (const fan of fans) {
    const flow = props.flows?.find(f => f.system === fan.system && f.boilers.includes(fan.boiler))
    if (!reduced && flow && flow.speed > 0) fan.rotor.rotateOnWorldAxis(fan.axis, dt * (3 + 10 * Math.min(flow.speed, 1.5)))
  }
  for (const f of flares) {
    if (!reduced) emit1(f.pool, p => { p.life = 0.5 + Math.random() * 0.4; p.v.set((Math.random() - 0.5) * 1.2, 3 + Math.random() * 2, (Math.random() - 0.5) * 1.2); p.sprite.position.copy(f.origin) })
    for (const p of f.pool) {
      if (!p.sprite.visible) continue
      p.age += reduced ? 0 : dt
      const k = p.age / p.life
      if (k >= 1 && !reduced) { p.sprite.visible = false; continue }
      p.sprite.position.addScaledVector(p.v, reduced ? 0 : dt)
      const size = 2.2 + 3.0 * Math.sin(Math.PI * Math.min(1, k))
      p.sprite.scale.set(size, size * 1.3, 1); p.sprite.material.opacity = 0.75 * (1 - Math.min(1, k))
    }
  }
  if (host.value) {
    const spinning = String(fans.filter(f => props.flows?.some(x => x.system === f.system && x.speed > 0 && x.boilers.includes(f.boiler))).length)
    for (const [key, value] of [['peep', String(lit)], ['firing', String(firing)], ['fans', spinning]] as const) if (host.value.dataset[key] !== value) host.value.dataset[key] = value
  }
}
function disposeEffects() {
  for (const p of [...plumes.flatMap(x => x.pool), ...flares.flatMap(x => x.pool)]) { p.sprite.material.dispose(); scene?.remove(p.sprite) }
  for (const texture of effectTextures) texture.dispose()
  peeps = []; displays = []; plumes = []; fans = []; flares = []; effectTextures = []
}

/* ---- X-ray process view: see-through plant, glowing flow paths, stage by stage ---- */
const xCaption = ref<{ title: string; text: string; lines: string[]; index: number } | null>(null)
let guide: { index: number; start: number } | null = null
const GUIDE_MS = 8500
function flowAt(system: string, boiler: number | null) {
  const f = props.flows?.find(x => x.system === system && (boiler === null ? x.boilers.length > 0 : x.boilers.includes(boiler)))
  if (f) return f.speed > 0 ? { speed: f.speed, inferred: !!f.inferred } : null
  // No flow for this medium: it moves while the boiler fires (inferred), like the overview's other inferred systems.
  const lit = boiler === null ? level(-1) : level(boiler)
  return lit > 0.02 ? { speed: lit, inferred: true } : null
}
function stageText(stage: string) { return { title: t(`plant.xray.stage.${props.kind}.${stage}.t`), text: t(`plant.xray.stage.${props.kind}.${stage}.d`) } }
function selectStage(stage: string | null, fromGuide = false) {
  if (!xr || !camera) return
  if (!fromGuide) stopGuide()
  xStage.value = stage; xr.setStage(stage)
  if (!stage) { xCaption.value = null; flight = { from: camera.position.clone(), to: home.position.clone(), fromTarget: controls.target.clone(), toTarget: home.target.clone(), start: performance.now(), ms: 1400 }; return }
  const index = xr.stages.indexOf(stage)
  xCaption.value = { ...stageText(stage), lines: (xDef.nodes[stage] ?? []).flatMap(n => props.values?.[n] ?? []).slice(0, 3), index: index + 1 }
  const box = xr.stageBox(stage); if (!box) return
  const dir = home.position.clone().sub(home.target).normalize()
  const dist = Math.min(S().maxDist * 0.9, Math.max(S().fly * 2.2, box.size * 2.1))
  // Aim a little below the subject so it sits above the step caption docked at the bottom of the stage.
  const aim = box.centre.clone().add(new THREE.Vector3(0, -dist * 0.06, 0))
  flight = { from: camera.position.clone(), to: aim.clone().add(dir.multiplyScalar(dist)), fromTarget: controls.target.clone(), toTarget: aim, start: performance.now(), ms: 1600 }
}
function startGuide() {
  if (!xr) return
  guide = { index: 0, start: performance.now() }; guiding.value = true
  selectStage(xr.stages[0], true)
}
function stopGuide() { guide = null; guiding.value = false }
function stepGuide(now: number) {
  if (!guide || !xr) return
  if (now - guide.start < GUIDE_MS) return
  guide.index++; guide.start = now
  if (guide.index >= xr.stages.length) { stopGuide(); selectStage(null); return }
  selectStage(xr.stages[guide.index], true)
}
function setXray(on: boolean) {
  xrayOn.value = on
  try { localStorage.setItem(XRAY_KEY, on ? 'on' : 'off') } catch { /* private mode */ }
}
watch(xrayOn, on => { xr?.setReveal(on); applyLook() })
function applyLook() {
  if (!host.value) return
  host.value.dataset.xray = xStage.value ?? 'all'
  host.value.dataset.reveal = xrayOn.value && xr ? 'on' : 'off'
}
watch(xStage, () => applyLook())
watch(() => props.values, () => { if (xCaption.value && xStage.value) xCaption.value = { ...xCaption.value, lines: (xDef.nodes[xStage.value] ?? []).flatMap(n => props.values?.[n] ?? []).slice(0, 3) } }, { deep: true })

/* ---- Alarm marking, labels, tags, callout ---- */
function meshes(name: string) {
  if (!meshesOf.has(name)) { const list: any[] = []; nodes.get(name)?.traverse((o: any) => { if (o.isMesh) list.push(o) }); meshesOf.set(name, list) }
  return meshesOf.get(name)!
}
function paint(now: number) {
  for (const list of meshesOf.values()) for (const mesh of list) { mesh.material.emissive.setHex(0); mesh.material.emissiveIntensity = 1 }
  // The selected process step glows faintly warm; alarms paint over it.
  if (xStage.value) for (const node of xDef.nodes[xStage.value] ?? []) for (const mesh of meshes(node)) { mesh.material.emissive.setHex(0xff8a30); mesh.material.emissiveIntensity = 0.22 }
  const pulse = reduced ? 0.8 : 0.45 + 0.55 * (0.5 + 0.5 * Math.sin(now / 260))
  for (const mark of props.marks) for (const mesh of meshes(mark.node)) { mesh.material.emissive.setHex(LEVEL[mark.level]); mesh.material.emissiveIntensity = mark.unacked ? pulse : 0.55 }
}
function centre(name: string) { const node = nodes.get(name); return node ? new THREE.Box3().setFromObject(node).getCenter(new THREE.Vector3()) : null }
function project(point: any) {
  const v = point.clone().project(camera), el = host.value!
  return { x: (v.x + 1) / 2 * el.clientWidth, y: (1 - v.y) / 2 * el.clientHeight, visible: v.z < 1 }
}
function place() {
  const el = host.value!; if (!el) return
  const taken: { l: number; r: number; t: number; b: number }[] = []
  // Labels never slide under the controls at the top (view buttons, steps, caption).
  const hostBox = el.getBoundingClientRect(), blocks = [movieEl.value, dockEl.value].map(e => e?.getBoundingClientRect()).filter(Boolean) as DOMRect[]
  const under = (x: number, y: number, w: number, h: number) => blocks.some(mb => x - w / 2 < mb.right - hostBox.left + 6 && x + w / 2 > mb.left - hostBox.left - 6 && y < mb.bottom - hostBox.top + 6 && y + h > mb.top - hostBox.top - 6)
  const free = (x: number, y: number, w: number, h: number) => !taken.some(r => x - w / 2 < r.r + 4 && x + w / 2 > r.l - 4 && y < r.b + 3 && y + h > r.t - 3)
  const clear = (x: number, y0: number, w: number, h: number) => {
    let y = y0
    for (let i = 0; i < 8; i++) { const hit = taken.find(r => x - w / 2 < r.r && x + w / 2 > r.l && y < r.b && y + h > r.t); if (!hit) break; y = hit.t - h - 3 }
    taken.push({ l: x - w / 2, r: x + w / 2, t: y, b: y + h }); return y
  }
  props.boilers.forEach((boiler, i) => {
    const label = labelEls.value[i], anchor = nodes.get(`boiler-${boiler.index}__Anchor_Label`) ?? nodes.get(`boiler-${boiler.index}`)
    if (!label || !anchor) return
    const p = project(anchor.getWorldPosition(new THREE.Vector3()).add(new THREE.Vector3(0, S().label, 0)))
    const w = label.offsetWidth, h = label.offsetHeight, y = clear(p.x, p.y - h, w, h)
    label.style.transform = `translate(${Math.round(p.x - w / 2)}px, ${Math.round(y)}px)`
    label.style.visibility = p.visible && !under(p.x, y, w, h) ? 'visible' : 'hidden'
  })
  for (const tag of props.tags ?? []) {
    const tagEl = tagEls.value[tag.key], node = nodes.get(tag.node)
    if (!tagEl) continue
    if (!node) { tagEl.style.visibility = 'hidden'; continue }
    const box = new THREE.Box3().setFromObject(node), top = box.getCenter(new THREE.Vector3()); top.y = box.max.y
    const p = project(top), w = tagEl.offsetWidth, h = tagEl.offsetHeight, y = clear(p.x, p.y - h, w, h)
    tagEl.style.transform = `translate(${Math.round(p.x - w / 2)}px, ${Math.round(y)}px)`
    tagEl.style.visibility = p.visible && !under(p.x, y, w, h) ? 'visible' : 'hidden'
  }
  for (const label of xDef.labels) {
    const el2 = xLabelEls.value[label.key]
    if (!el2) continue
    // A picked step shows only its own equipment names; otherwise a name that would overlap another is left out
    // instead of being stacked above it (stacked names read as clutter and drift away from their equipment).
    const p = project(new THREE.Vector3(...label.at)), w = el2.offsetWidth, h = el2.offsetHeight, y = p.y - h
    const show = p.visible && (!xStage.value || label.stage === xStage.value) && !under(p.x, y, w, h) && free(p.x, y, w, h)
    if (show) taken.push({ l: p.x - w / 2, r: p.x + w / 2, t: y, b: y + h })
    el2.style.transform = `translate(${Math.round(p.x - w / 2)}px, ${Math.round(y)}px)`
    el2.style.visibility = show ? 'visible' : 'hidden'
  }
  const target = props.focus ? centre(props.focus) : null
  calloutVisible.value = !!target
  if (!target || !bubble.value || !arrow.value || !ring.value) return
  const p = project(target), w = bubble.value.offsetWidth, h = bubble.value.offsetHeight
  const minX = (props.inset?.left ?? 0) + 8, maxX = el.clientWidth - (props.inset?.right ?? 0) - w - 8
  const right = p.x < (minX + maxX + w) / 2
  const bx = Math.max(minX, Math.min(maxX, right ? p.x + 70 : p.x - 70 - w)), by = Math.max(8, Math.min(el.clientHeight - h - 8, p.y - h - 40))
  bubble.value.style.transform = `translate(${Math.round(bx)}px, ${Math.round(by)}px)`
  const ax = right ? bx : bx + w, ay = by + Math.min(h - 12, 28)
  const dx = p.x - ax, dy = p.y - ay, len = Math.hypot(dx, dy) || 1, ex = p.x - dx / len * 18, ey = p.y - dy / len * 18
  for (const line of [halo.value, arrow.value]) { line?.setAttribute('x1', String(ax)); line?.setAttribute('y1', String(ay)); line?.setAttribute('x2', String(ex)); line?.setAttribute('y2', String(ey)) }
  ring.value.setAttribute('cx', String(p.x)); ring.value.setAttribute('cy', String(p.y))
}
function fly(name: string | null) {
  if (!camera) return
  if (!name) { flight = { from: camera.position.clone(), to: home.position, fromTarget: controls.target.clone(), toTarget: home.target, start: performance.now() }; return }
  const node = nodes.get(name); if (!node) return
  const box = new THREE.Box3().setFromObject(node), size = box.getSize(new THREE.Vector3()).length(), to = box.getCenter(new THREE.Vector3())
  const dir = camera.position.clone().sub(controls.target).normalize()
  const end = to.clone().add(dir.multiplyScalar(Math.max(size * 2.0, S().fly))); end.y = Math.max(end.y, 1)
  flight = { from: camera.position.clone(), to: end, fromTarget: controls.target.clone(), toTarget: to, start: performance.now() }
}
function step(now: number) {
  if (!flight) return
  const k = reduced ? 1 : Math.min(1, (now - flight.start) / (flight.ms ?? 800)), e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2
  camera.position.lerpVectors(flight.from, flight.to, e); controls.target.lerpVectors(flight.fromTarget, flight.toTarget, e)
  if (k >= 1) flight = null
}
function loop(now: number) {
  frame = requestAnimationFrame(loop)
  if (document.hidden) { last = now; return }
  const dt = last ? Math.min(0.1, (now - last) / 1000) : 0; last = now
  stepGuide(now); step(now); controls.update(); paint(now); stepEffects(dt, now)
  if (xr) { const running = xr.step(reduced ? 0 : dt, flowAt, level, camera); if (host.value && host.value.dataset.xrayFlowing !== String(running)) host.value.dataset.xrayFlowing = String(running) }
  if (composer) composer.render(); else renderer.render(scene, camera)
  place()
}
function hit(event: PointerEvent) {
  const el = renderer.domElement as HTMLCanvasElement, rect = el.getBoundingClientRect()
  const ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2((event.clientX - rect.left) / rect.width * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1), camera)
  for (const found of ray.intersectObject(root, true)) {
    let o = found.object
    while (o && !o.userData?.plant_part && !o.userData?.plant_unit) o = o.parent
    if (!o || o.userData.plant_kind === 'structure') continue
    emit('pick', { unit: o.userData.plant_boiler ?? o.userData.plant_unit, part: o.userData.plant_part ?? o.userData.plant_group ?? '', node: o.name })
    return
  }
  emit('clear')
}
function resize() {
  const el = host.value; if (!el || !renderer) return
  const w = el.clientWidth, h = Math.max(el.clientHeight, 1)
  renderer.setSize(w, h); composer?.setSize(w, h); camera.aspect = w / h
  const shift = ((props.inset?.left ?? 0) - (props.inset?.right ?? 0)) / 2
  if (shift) camera.setViewOffset(w, h, -shift, 0, w, h); else camera.clearViewOffset()
  camera.updateProjectionMatrix()
}
watch(() => props.inset, resize, { deep: true })
function resetView() { stopGuide(); if (xStage.value) selectStage(null); else fly(null) }
defineExpose({ resetView, startGuide, stopGuide })

/* Embedded GLB textures (baked ground) load through <img>: the platform CSP allows blob: images but not blob: fetches. */
function gltfLoader(GLTFLoader: any) {
  const loader = new GLTFLoader()
  loader.register((parser: any) => { parser.textureLoader = new THREE.TextureLoader(parser.options.manager); return { name: 'csp_image_textures' } })
  return loader
}
onMounted(async () => {
  try {
    THREE = await import('three')
    const [{ GLTFLoader }, { OrbitControls }, { RoomEnvironment }] = await Promise.all([
      import('three/addons/loaders/GLTFLoader.js'), import('three/addons/controls/OrbitControls.js'), import('three/addons/environments/RoomEnvironment.js')])
    const [gltf, pipes, anchorData] = await Promise.all([gltfLoader(GLTFLoader).loadAsync(v3SceneUrl(props.kind)), v3Pipes(props.kind), v3Anchors(props.kind)])
    if (disposed || !host.value) return
    anchors = anchorData
    renderer = new THREE.WebGLRenderer({ antialias: true }); renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
    renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.NeutralToneMapping
    renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap
    renderer.domElement.setAttribute('aria-label', t('plant.twin.hint'))
    host.value.prepend(renderer.domElement)
    scene = new THREE.Scene(); scene.background = new THREE.Color(token('--stage-bg'))
    scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture
    scene.add(new THREE.HemisphereLight(0xffffff, 0x3a3d42, 0.8))
    const at = new THREE.Vector3(...(anchors?.camera.target ?? [0, 0, 0])), ext = S().shadow
    const sun = new THREE.DirectionalLight(0xffffff, 1.4); sun.position.copy(at).add(new THREE.Vector3(-0.55, 1, 0.75).multiplyScalar(ext * 1.4)); sun.target.position.copy(at)
    sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0005; sun.shadow.normalBias = ext / 1500
    Object.assign(sun.shadow.camera, { left: -ext, right: ext, top: ext, bottom: -ext, near: 1, far: ext * 4 }); scene.add(sun, sun.target)
    root = gltf.scene; scene.add(root)
    root.traverse((o: any) => {
      if (o.name) nodes.set(o.name, o)
      if (o.isMesh) {
        o.material = o.material.clone(); o.material.emissive ??= new THREE.Color(0)
        o.receiveShadow = true; o.castShadow = !/Ground|Floor|Lamp|Peep|Display/.test(o.name)
        if (/Lamp_Emissive/.test(o.material.name)) o.material.emissiveIntensity = 0.35   // lamps read as lit, without a bloom halo
      }
    })
    for (const name of nodes.keys()) if (/^boiler-\d+__[A-Z][A-Za-z]+$|^[a-z][a-z-]+(-\d+)?$/.test(name) && !/^(site|hall|room)$/.test(name)) meshes(name)
    buildEffects()
    const box = new THREE.Box3().setFromObject(root), size = box.getSize(new THREE.Vector3())
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(size.x * 3, size.z * 3), new THREE.MeshStandardMaterial({ color: token('--stage-ground'), roughness: 1 }))
    groundMesh = ground; ground.rotation.x = -Math.PI / 2; ground.position.set(box.getCenter(new THREE.Vector3()).x, box.min.y - 0.05, box.getCenter(new THREE.Vector3()).z); ground.receiveShadow = true; scene.add(ground)
    camera = new THREE.PerspectiveCamera(anchors?.camera.fov ?? 35, 1, S().near, S().far)
    controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true; controls.maxPolarAngle = Math.PI * 0.48
    controls.minDistance = S().fly * 0.3; controls.maxDistance = S().maxDist
    controls.listenToKeyEvents(host.value)
    try {
      const [{ EffectComposer }, { RenderPass }, { UnrealBloomPass }, { OutputPass }] = await Promise.all([
        import('three/addons/postprocessing/EffectComposer.js'), import('three/addons/postprocessing/RenderPass.js'),
        import('three/addons/postprocessing/UnrealBloomPass.js'), import('three/addons/postprocessing/OutputPass.js')])
      composer = new EffectComposer(renderer); composer.addPass(new RenderPass(scene, camera))
      bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.4, 0.35, 1.5); composer.addPass(bloom); composer.addPass(new OutputPass())
    } catch { composer = null; bloom = null }
    const free = host.value.clientWidth - (props.inset?.left ?? 0) - (props.inset?.right ?? 0)
    const aspect = host.value.clientWidth / Math.max(host.value.clientHeight, 1)
    const fit = Math.max(Math.min(1.6, Math.max(1, host.value.clientWidth / Math.max(free, 1)) * 0.8), Math.min(1.8, 1.25 / aspect))
    const from = new THREE.Vector3(...(anchors?.camera.position ?? [30, 20, 30]))
    // Hot-water hall (bug fix 2026-12-09): the exported framing centred the empty hall and left the two boilers tiny in a corner.
    const look = props.kind === 'hotwater' ? new THREE.Vector3(-4.1, 1.2, -3.9) : at.clone()
    home = { position: look.clone().add(from.sub(at).multiplyScalar(Math.max(S().home, fit * S().home))), target: look }
    camera.position.copy(home.position); controls.target.copy(home.target)
    renderer.domElement.addEventListener('pointerdown', (e: PointerEvent) => { stopGuide(); down = { x: e.clientX, y: e.clientY } })
    renderer.domElement.addEventListener('wheel', () => stopGuide(), { passive: true })
    renderer.domElement.addEventListener('pointerup', (e: PointerEvent) => { if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 5) hit(e); down = null })
    host.value.addEventListener('keydown', (e: KeyboardEvent) => {
      if (e.key === 'Escape') { stopGuide(); infoOpen.value = false }
      else if ((e.key === 'r' || e.key === 'R' || e.key === 'Home') && e.target === host.value) resetView()
      else if (e.key.startsWith('Arrow')) stopGuide()
    })
    observer = new ResizeObserver(resize); observer.observe(host.value); resize()
    if (location.search.includes('debug3d')) (window as any).__plantTwin = { THREE, scene, renderer, camera, controls }
    try { renderer.localClippingEnabled = true; xr = createXray(THREE, scene, root, props.kind, pipes, S()); xr.setReveal(xrayOn.value); xSystems.value = xr.systems; xStageSystems.value = Object.fromEntries(xr.stages.map(st => [st, xr!.systemsOf(st)])) } catch { xr = null }
    applyLook()
    status.value = 'ready'
    if (props.focus) fly(props.focus)
    frame = requestAnimationFrame(loop)
  } catch {
    status.value = 'failed'; emit('fallback')
  }
})
watch(() => props.focus, name => { if (status.value === 'ready' && name) { stopGuide(); fly(name) } })
onUnmounted(() => {
  disposed = true; cancelAnimationFrame(frame); observer?.disconnect(); controls?.dispose()
  root?.traverse((o: any) => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose() } })
  disposeEffects()
  xr?.dispose(); xr = null
  bloom?.dispose(); composer?.dispose(); composer = null; bloom = null
  scene?.environment?.dispose(); renderer?.dispose(); renderer?.domElement.remove()
})
</script>

<template>
  <div ref="host" class="twin" data-v2-twin data-v3 :data-state="status" :data-kind="kind" tabindex="0" :aria-label="t('plant.twin.hint')">
    <p v-if="status === 'loading'" class="meta overlay" role="status">{{ t('plant.twin.loading') }}</p>
    <template v-if="status === 'ready'">
      <div v-for="(boiler, i) in boilers" :key="boiler.index" :ref="el => { if (el) labelEls[i] = el as HTMLElement }"
        class="label" :class="[boiler.level ?? '', { unbound: !boiler.bound }]" :data-twin-label="boiler.index">
        <b>{{ dataName(boiler.name, locale) }}</b>
        <span v-if="!boiler.bound">{{ t('plant.twin.unbound') }}</span>
        <span v-else-if="boiler.alarms">⚠ {{ t('plant.twin.alarmCount', { n: boiler.alarms }) }}<template v-if="boiler.unacked"> · {{ boiler.unacked }} {{ t('plant.twin.unacked') }}</template></span>
        <span v-else>{{ t('plant.twin.normal') }}</span>
      </div>
      <div v-for="tag in tags ?? []" :key="tag.key" :ref="el => { if (el) tagEls[tag.key] = el as HTMLElement }"
        class="vtag" :class="tag.level ?? ''" :data-twin-tag="tag.key">
        <span class="n">{{ dataName(tag.name, locale) }}</span> <b class="num">{{ tag.value }}</b> <span v-if="tag.unit" class="u">{{ tag.unit }}</span>
      </div>
      <svg class="pointer" :class="{ on: calloutVisible }" aria-hidden="true">
        <defs><marker id="twin-arrow-v3" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" /></marker></defs>
        <line ref="halo" class="halo" />
        <line ref="arrow" marker-end="url(#twin-arrow-v3)" />
        <circle ref="ring" r="16" />
      </svg>
      <div ref="bubble" class="bubble" :class="{ on: calloutVisible }" role="dialog" :aria-hidden="!calloutVisible" data-twin-callout>
        <slot name="callout" />
      </div>
      <!-- One toolbar at the top, steps and legend docked at the bottom, notes behind "i" (2026-12-09 declutter). -->
      <div ref="movieEl" class="bar" :style="centred">
        <div class="tb" role="toolbar" :aria-label="t('plant.xray.steps')">
          <slot name="tools" />
          <span class="sep" aria-hidden="true" />
          <button type="button" class="tb-btn" :class="{ xon: xrayOn }" :aria-pressed="xrayOn" data-twin-xray @click="setXray(!xrayOn)">
            <i class="sw" aria-hidden="true" />{{ t('plant.xray.on') }}</button>
          <button type="button" class="tb-btn" :class="{ on: guiding }" data-twin-guide @click="guiding ? stopGuide() : startGuide()">{{ guiding ? t('plant.xray.stop') : t('plant.xray.play') }}</button>
          <button type="button" class="tb-btn icon" :class="{ on: infoOpen }" :aria-expanded="infoOpen" aria-controls="twin-info" data-twin-info @click="infoOpen = !infoOpen">ⓘ {{ t('plant.xray.info') }}</button>
        </div>
        <div v-show="infoOpen" id="twin-info" class="info" data-twin-infobox>
          <p>{{ t('plant.xray.note') }}</p>
          <slot name="info" />
        </div>
      </div>
      <div ref="dockEl" class="dock" :style="centred">
        <div v-if="xCaption" class="caption xcap" role="status" aria-live="polite" data-twin-xcaption>
          <span class="step num">{{ xCaption.index }} / {{ xDef.stages.length }}</span>
          <b>{{ xCaption.title }}</b>
          <span class="desc">{{ xCaption.text }}</span>
          <span v-for="line in xCaption.lines" :key="line" class="line">{{ line }}</span>
        </div>
        <nav class="steps" :aria-label="t('plant.xray.steps')" data-twin-steps>
          <button type="button" :class="{ on: !xStage }" :aria-pressed="!xStage" data-twin-stage="all" @click="selectStage(null)">{{ t('plant.xray.all') }}</button>
          <button v-for="(st, i) in xDef.stages" :key="st" type="button" :class="{ on: xStage === st }" :aria-pressed="xStage === st" :data-twin-stage="st" @click="selectStage(st)">
            <span class="num">{{ i + 1 }}</span>{{ t(`plant.xray.stage.${kind}.${st}.s`) }}</button>
        </nav>
        <ul class="xlegend" data-twin-xlegend>
          <li v-for="sys in legendSystems" :key="sys"><i :style="{ background: hex(XCOLOR[sys]), color: hex(XCOLOR[sys]) }" />{{ t('plant.xray.sys.' + sys) }}</li>
          <li v-if="!(fires ?? []).some(f => f.level > 0.02)" class="idle">{{ t('plant.xray.idle') }}</li>
        </ul>
      </div>
      <div v-for="label in xDef.labels" :key="label.key" :ref="el => { if (el) xLabelEls[label.key] = el as HTMLElement }" class="xlabel"
        :class="{ dim: xStage && label.stage !== xStage, hot: xStage === label.stage }" :data-twin-xlabel="label.key">{{ t('plant.xray.label.' + label.key) }}</div>

    </template>
  </div>
</template>

<style scoped>
.twin { position: relative; width: 100%; height: 100%; min-height: 280px; overflow: hidden; background: var(--stage-bg); }
.twin:focus-visible { outline: 2px solid var(--focus); outline-offset: -2px; }
.twin :deep(canvas) { display: block; width: 100%; height: 100%; touch-action: none; cursor: grab; }
.overlay { position: absolute; inset: 0; display: grid; place-items: center; margin: 0; }
.label { position: absolute; left: 0; top: 0; pointer-events: none; display: grid; gap: 1px; padding: 4px 10px; border-radius: var(--radius); white-space: nowrap;
  background: var(--overlay); border: 1px solid var(--line-strong); font-size: var(--fs-meta); color: var(--text-2); }
.label b { color: var(--text); font-size: var(--fs-body); }
.label.unbound { opacity: .75; border-style: dashed; }
.label.high { border: 2px solid var(--alarm-high); color: var(--alarm-high); }
.label.medium { border: 2px solid var(--alarm-medium); color: var(--alarm-medium); }
.label.low { border: 2px solid var(--alarm-low); color: var(--alarm-low); }
.vtag { position: absolute; left: 0; top: 0; pointer-events: none; display: flex; align-items: baseline; gap: 4px; padding: 2px 8px; border-radius: var(--radius); white-space: nowrap;
  background: var(--overlay); border: 1px solid var(--line-strong); font-size: var(--fs-caption); color: var(--text-2); }
.vtag .n { max-width: 120px; overflow: hidden; text-overflow: ellipsis; }
.vtag b { color: var(--text); font-size: var(--fs-body); font-weight: 500; }
.vtag.high { border: 2px solid var(--alarm-high); } .vtag.high b { color: var(--alarm-high); }
.vtag.medium { border: 2px solid var(--alarm-medium); } .vtag.medium b { color: var(--alarm-medium); }
.vtag.low { border: 2px solid var(--alarm-low); } .vtag.low b { color: var(--alarm-low); }
.pointer { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; opacity: 0; }
.pointer.on { opacity: 1; }
.pointer line { stroke: var(--focus); stroke-width: 2.5; }
.pointer line.halo { stroke: var(--bg); stroke-width: 6; }
.pointer marker path { fill: var(--focus); }
.pointer circle { fill: none; stroke: var(--focus); stroke-width: 3; }
@media (prefers-reduced-motion: no-preference) { .pointer circle { animation: ring 1.2s ease-out infinite; transform-box: fill-box; transform-origin: center; } }
@keyframes ring { from { transform: scale(.6); opacity: 1; } to { transform: scale(1.4); opacity: 0; } }
.bubble { position: absolute; left: 0; top: 0; width: 300px; max-width: calc(100% - 16px); display: none; padding: 12px 14px; border-radius: var(--radius);
  background: var(--surface); border: 1px solid var(--line-strong); box-shadow: var(--shadow-lg); }
.bubble.on { display: grid; gap: 8px; }
.bar, .dock { position: absolute; transform: translateX(-50%); width: max-content; display: grid; justify-items: center; gap: 6px; pointer-events: none; z-index: 3; }
.bar { top: 16px; }
.dock { bottom: 14px; }
.tb { pointer-events: auto; display: flex; align-items: center; gap: 2px; padding: 4px; border-radius: var(--radius-lg); background: var(--overlay); border: 1px solid var(--line-strong); box-shadow: var(--shadow); }
.tb .sep { width: 1px; align-self: stretch; margin: 4px 4px; background: var(--line-strong); }
.tb-btn { min-height: 34px; padding: 4px 12px; border-radius: var(--radius); border: 1px solid transparent; background: transparent; color: var(--text); font: inherit; font-size: var(--fs-meta); cursor: pointer; display: inline-flex; align-items: center; gap: 7px; white-space: nowrap; }
.tb-btn:hover { background: var(--surface-2); }
.tb-btn.on { color: var(--tour); }
.tb-btn .sw { position: relative; width: 26px; height: 14px; border-radius: var(--radius); background: var(--surface-3); transition: background .15s; }
.tb-btn .sw::after { content: ''; position: absolute; top: 2px; left: 2px; width: 10px; height: 10px; border-radius: 50%; background: var(--text-2); transition: transform .15s; }
.tb-btn.xon .sw { background: var(--wall-blue); }
.tb-btn.xon .sw::after { transform: translateX(12px); background: var(--text-strong); }
.tb :slotted(.btn) { min-height: 34px; font-size: var(--fs-meta); white-space: nowrap; padding-inline: 10px; }
@media (max-width: 600px) { .tb { flex-wrap: wrap; justify-content: center; } .tb .sep { display: none; } }
.info { pointer-events: auto; max-width: min(640px, 100%); display: grid; gap: 4px; padding: 10px 14px; border-radius: var(--radius-lg); background: var(--overlay); border: 1px solid var(--line-strong); font-size: var(--fs-caption); color: var(--text-2); line-height: 1.5; }
.info p { margin: 0; }
.steps { pointer-events: auto; display: flex; flex-wrap: wrap; justify-content: center; gap: 4px; padding: 4px; border-radius: var(--radius-lg); background: var(--overlay-weak); border: 1px solid rgb(var(--wall-rgb) / .25); }
.steps button { min-height: 30px; padding: 3px 10px; border-radius: var(--radius); border: 1px solid transparent; background: transparent; color: var(--text-2); font: inherit; font-size: var(--fs-meta); cursor: pointer; display: inline-flex; gap: 5px; align-items: center; }
.steps button .num { color: var(--wall-blue); font-weight: 600; }
.steps button:hover { border-color: rgb(var(--wall-rgb) / .5); color: var(--text); }
.steps button.on { background: rgb(var(--wall-rgb) / .18); border-color: var(--wall-blue); color: var(--text-strong); }
.xcap { max-width: 600px; padding: 8px 18px; }
.xcap b { font-size: var(--fs-h3); }
.xcap .desc { font-size: var(--fs-meta); color: var(--wall-title); line-height: 1.5; }
.xlabel { position: absolute; left: 0; top: 0; pointer-events: none; padding: 2px 8px; border-radius: var(--radius-sm); white-space: nowrap; font-size: var(--fs-caption); color: var(--wall-title);
  background: var(--overlay-weak); border: 1px solid rgb(var(--wall-rgb) / .45); visibility: hidden; transition: opacity .3s; }
.xlabel.dim { opacity: .35; }
.xlabel.hot { color: var(--text-strong); border-color: var(--tour); background: var(--alarm-medium-soft); }
.xlegend { margin: 0; padding: 2px 10px; list-style: none; display: flex; flex-wrap: wrap; justify-content: center; gap: 2px 12px; border-radius: var(--radius); background: var(--overlay-weak); font-size: var(--fs-caption); color: var(--text-2); }
.xlegend li { display: flex; align-items: center; gap: 6px; }
.xlegend i { width: 14px; height: 4px; border-radius: var(--radius-sm); box-shadow: 0 0 6px currentColor; }
.xlegend .idle { color: var(--tour); }
@media (max-width: 600px) { .steps button { padding: 3px 6px; } .xlegend { display: none; } .xcap .desc { font-size: var(--fs-meta); } }
/* Phones: keep the button, drop the note line so it cannot cover the boiler label. */
@media (max-width: 600px) { .movie-note { display: none; } }
.caption { display: grid; justify-items: center; gap: 2px; padding: 10px 22px; border-radius: var(--radius-lg); background: var(--overlay-weak); border: 1px solid var(--hairline); text-align: center; }
.caption b { font-size: var(--fs-lead); color: var(--text-strong); letter-spacing: .02em; }
.caption .line { font-size: var(--fs-meta); color: var(--text-2); font-variant-numeric: tabular-nums; }
.caption .step { font-size: var(--fs-caption); color: var(--tour); }
@media (prefers-reduced-motion: no-preference) { .caption { animation: cap .5s ease-out; } }
@keyframes cap { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
</style>
