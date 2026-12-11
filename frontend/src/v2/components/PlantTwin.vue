<script setup lang="ts">
import { token } from '../chart-colors'
// Live 3D boiler house for the overview. Loads plant-scene.glb (tools/blender/build_plant.py), marks the parts that
// carry active alarms (pulsing while unacknowledged), keeps a label over each boiler and live value tags on the parts,
// runs flow light along pipes of measured systems and, when a target is focused, moves the camera to it and points a
// callout bubble at it. All data comes from the parent (unified alarms API and the readings endpoint).
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { dataName } from '../state'
import { sceneUrl, scenePipes, type Pipe } from '../plant-scenes'

export type Mark = { node: string; level: 'high' | 'medium' | 'low'; unacked: boolean }
export type BoilerLabel = { index: number; name: string; bound: boolean; alarms: number; unacked: number; level: Mark['level'] | null }
/** A live value hung on a part. `level` colours the tag when the point is in alarm. */
export type ValueTag = { key: string; node: string; name: string; value: string; unit: string; level: Mark['level'] | null }
/** Flow light per pipe system: speed 0..1.5 (relative to the recent band), on pipes of the listed boilers and shared headers. */
export type Flow = { system: string; speed: number; boilers: number[]; inferred?: boolean }
/** Burner flame per boiler: level 0..1.5 = latest firing (or fuel/steam) value relative to its recent band. No entry, no flame. */
export type Fire = { boiler: number; level: number }
/** `inset`: pixels covered by floating panels on each side; the scene and the callout are centred in the free gap. */
/** count: boilers in the scene (one Blender scene per count); the parent re-mounts the component when it changes. */
/** values: short "name value unit" lines per scene node, shown as captions in movie mode. */
const props = defineProps<{ count: number; boilers: BoilerLabel[]; marks: Mark[]; focus: string | null; tags?: ValueTag[]; flows?: Flow[]; fires?: Fire[]; values?: Record<string, string[]>; inset?: { left: number; right: number } }>()
const emit = defineEmits<{ pick: [hit: { unit: string; part: string }]; clear: []; fallback: [] }>()
const { t, te, locale } = useI18n()

const host = ref<HTMLDivElement | null>(null), status = ref<'loading' | 'ready' | 'failed'>('loading')
const labelEls = ref<HTMLElement[]>([]), tagEls = ref<Record<string, HTMLElement>>({}), bubble = ref<HTMLElement | null>(null), ring = ref<SVGCircleElement | null>(null)
const arrow = ref<SVGLineElement | null>(null), halo = ref<SVGLineElement | null>(null)
const calloutVisible = ref(false)
const touring = ref(false), caption = ref<{ title: string; lines: string[]; index: number; total: number } | null>(null)
const LEVEL = { high: 0xf0675f, medium: 0xee8a35, low: 0xe3c14e } as const

/* eslint-disable @typescript-eslint/no-explicit-any */
let THREE: any, renderer: any, scene: any, camera: any, controls: any, root: any, frame = 0, observer: ResizeObserver | undefined
let nodes = new Map<string, any>(), meshesOf = new Map<string, any[]>(), flight: { from: any; to: any; fromTarget: any; toTarget: any; start: number } | null = null
let down: { x: number; y: number } | null = null, disposed = false, home: { position: any; target: any }, last = 0
let flowLines: { system: string; boiler: number | null; mesh: any; texture: any; path: any; length: number; dots: any; u: Float32Array }[] = []
let composer: any = null, bloom: any = null
let fans: { group: any; system: string; boiler: number }[] = []
const reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
const FLOW_TINT: Record<string, number> = { steam: 0xffffff, water: 0xa9c8f3, air: 0xdfe6ee, gas: 0xf0e2b0, condensate: 0xb8e0e0, flue: 0xb5b8bd }

/** Moving light bands along every pipe; only pipes of a measured, flowing system are shown and animated. */
let dotTex: any = null
function dotTexture() {
  if (dotTex) return dotTex
  const c = document.createElement('canvas'); c.width = c.height = 32
  const g = c.getContext('2d')!, grad = g.createRadialGradient(16, 16, 0, 16, 16, 16)
  grad.addColorStop(0, 'rgba(255,255,255,1)'); grad.addColorStop(0.4, 'rgba(255,255,255,0.6)'); grad.addColorStop(1, 'rgba(255,255,255,0)')
  g.fillStyle = grad; g.fillRect(0, 0, 32, 32)
  dotTex = new THREE.CanvasTexture(c); return dotTex
}
function buildFlows(pipes: Pipe[]) {
  const canvas = document.createElement('canvas'); canvas.width = 64; canvas.height = 4
  const g = canvas.getContext('2d')!, grad = g.createLinearGradient(0, 0, 64, 0)
  grad.addColorStop(0, 'rgba(255,255,255,0)'); grad.addColorStop(0.55, 'rgba(255,255,255,0.95)'); grad.addColorStop(0.7, 'rgba(255,255,255,0)')
  g.fillStyle = grad; g.fillRect(0, 0, 64, 4)
  for (const pipe of pipes) {
    const points = pipe.points.map(p => new THREE.Vector3(p[0], p[1], p[2]))
    const path = new THREE.CurvePath()
    let length = 0
    for (let i = 1; i < points.length; i++) { path.add(new THREE.LineCurve3(points[i - 1], points[i])); length += points[i].distanceTo(points[i - 1]) }
    if (length < 0.5) continue
    const texture = new THREE.CanvasTexture(canvas); texture.wrapS = THREE.RepeatWrapping; texture.repeat.set(Math.max(1, length / 2.4), 1)
    const material = new THREE.MeshBasicMaterial({ map: texture, color: FLOW_TINT[pipe.system] ?? 0xffffff, transparent: true, depthWrite: false })
    const mesh = new THREE.Mesh(new THREE.TubeGeometry(path, Math.max(8, Math.ceil(length * 2)), pipe.radius * 1.35 + 0.02, 6, false), material)
    mesh.visible = false; mesh.renderOrder = 2; mesh.raycast = () => {}
    scene.add(mesh)
    // Glowing dots that travel along the pipe (2026-12-02): count by length, speed by the system's flow.
    const n = Math.min(40, Math.max(3, Math.ceil(length / 1.4))), u = new Float32Array(n)
    for (let k = 0; k < n; k++) u[k] = k / n + Math.random() * 0.3 / n
    const geometry = new THREE.BufferGeometry(); geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(n * 3), 3))
    const tint = new THREE.Color(FLOW_TINT[pipe.system] ?? 0xffffff).multiplyScalar(1.5)
    const dots = new THREE.Points(geometry, new THREE.PointsMaterial({ map: dotTexture(), color: tint, size: pipe.radius * 2.6 + 0.22, sizeAttenuation: true,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }))
    dots.visible = false; dots.renderOrder = 3; dots.raycast = () => {}; dots.frustumCulled = false; scene.add(dots)
    flowLines.push({ system: pipe.system, boiler: pipe.boiler, mesh, texture, path, length, dots, u })
  }
}
function stepFlows(dt: number) {
  let flowing = 0
  for (const line of flowLines) {
    const flow = props.flows?.find(f => f.system === line.system)
    const on = !!flow && flow.speed > 0 && (line.boiler === null ? flow.boilers.length > 0 : flow.boilers.includes(line.boiler))
    line.mesh.visible = on; line.dots.visible = on
    if (on) flowing++
    if (on && !reduced) line.texture.offset.x -= dt * (0.4 + 0.8 * Math.min(flow!.speed, 1.5))
    if (on) {
      line.mesh.material.opacity = flow!.inferred ? 0.3 : 0.8; line.dots.material.opacity = flow!.inferred ? 0.7 : 1
      const step = reduced ? 0 : dt * (1.2 + 3.5 * Math.min(flow!.speed, 1.5)) / line.length
      const pos = line.dots.geometry.attributes.position, v = new THREE.Vector3()
      for (let k = 0; k < line.u.length; k++) {
        line.u[k] = (line.u[k] + step) % 1
        line.path.getPointAt(line.u[k], v); pos.setXYZ(k, v.x, v.y, v.z)
      }
      pos.needsUpdate = true
    }
  }
  if (host.value && host.value.dataset.flowing !== String(flowing)) host.value.dataset.flowing = String(flowing)
}

/* ---- Burner flames and chimney smoke (2026-12-02, teacher: the 3D plant should move like a film) ----
   Illustrative, data-driven: a flame only on a boiler whose firing point reports a value, sized by it; smoke only
   while some boiler fires. Additive sprites drawn through the casing so the flame inside the furnace is visible. */
type Particle = { sprite: any; age: number; life: number; v: any }
let flames: { boiler: number; origin: any; dir: any; length: number; light: any; pool: Particle[]; spawn: number }[] = []
let smoke: { origin: any; pool: Particle[]; spawn: number } | null = null
let effectTextures: any[] = []
function glowTexture(stops: [number, string][]) {
  const c = document.createElement('canvas'); c.width = c.height = 64
  const g = c.getContext('2d')!, grad = g.createRadialGradient(32, 32, 0, 32, 32, 32)
  for (const [at, color] of stops) grad.addColorStop(at, color)
  g.fillStyle = grad; g.fillRect(0, 0, 64, 64)
  const texture = new THREE.CanvasTexture(c); texture.colorSpace = THREE.SRGBColorSpace; effectTextures.push(texture); return texture
}
function buildEffects() {
  const fire = glowTexture([[0, 'rgba(255,250,220,1)'], [0.25, 'rgba(255,200,90,0.85)'], [0.6, 'rgba(255,90,20,0.35)'], [1, 'rgba(255,40,0,0)']])
  const puff = glowTexture([[0, 'rgba(220,222,226,0.9)'], [0.5, 'rgba(180,184,190,0.45)'], [1, 'rgba(160,164,170,0)']])
  for (let i = 0; i < props.count; i++) {
    const burner = nodes.get(`boiler-${i}__Burner`), boiler = nodes.get(`boiler-${i}`)
    if (!burner || !boiler) continue
    const bb = new THREE.Box3().setFromObject(burner), box = new THREE.Box3().setFromObject(boiler)
    const origin = bb.getCenter(new THREE.Vector3()); origin.x = bb.max.x
    const light = new THREE.PointLight(0xffb060, 0, 10, 2); light.position.copy(origin).add(new THREE.Vector3(1.2, 0.4, 0)); scene.add(light)
    const pool: Particle[] = []
    for (let k = 0; k < 46; k++) {
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: fire, color: 0xffffff, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, depthTest: false }))
      sprite.visible = false; sprite.renderOrder = 4; sprite.raycast = () => {}; scene.add(sprite)
      pool.push({ sprite, age: 0, life: 0, v: new THREE.Vector3() })
    }
    flames.push({ boiler: i, origin, dir: new THREE.Vector3(1, 0, 0), length: Math.max(1.5, (box.max.x - bb.max.x) * 0.55), light, pool, spawn: 0 })
  }
  // Fans: the model has no separate impeller, so a rotor is drawn on the front of each fan housing and spun by
  // the air (forced) or flue-gas (induced) flow of its boiler.
  const steel = new THREE.MeshStandardMaterial({ color: 0xc9cdd3, metalness: 0.7, roughness: 0.35 })
  for (const [prefix, system] of [['forced-fan', 'air'], ['induced-fan', 'flue']] as const) {
    for (let i = 0; i < props.count; i++) {
      const node = nodes.get(`${prefix}-${i}`); if (!node) continue
      const box = new THREE.Box3().setFromObject(node), size = box.getSize(new THREE.Vector3()), c = box.getCenter(new THREE.Vector3())
      const r = Math.max(0.25, 0.4 * Math.min(size.y, size.z))
      const group = new THREE.Group(); group.position.set(box.min.x - 0.06, c.y, c.z)
      const hub = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.18, r * 0.18, 0.08, 16), steel); hub.rotation.z = Math.PI / 2; group.add(hub)
      for (let k = 0; k < 5; k++) {
        const blade = new THREE.Mesh(new THREE.BoxGeometry(0.03, r * 0.85, r * 0.22), steel)
        const holder = new THREE.Group(); holder.rotation.x = (k / 5) * Math.PI * 2; blade.position.y = r * 0.5; blade.rotation.y = 0.35
        holder.add(blade); group.add(holder)
      }
      group.traverse((o: any) => { o.raycast = () => {} })
      scene.add(group); fans.push({ group, system, boiler: i })
    }
  }
  const outlet = nodes.get('chimney-outlet') ?? nodes.get('chimney__Port_Chimney_out.001') ?? nodes.get('chimney')
  if (outlet) {
    const top = new THREE.Box3().setFromObject(outlet), origin = top.getCenter(new THREE.Vector3()); origin.y = top.max.y + 0.3
    const pool: Particle[] = []
    for (let k = 0; k < 60; k++) {
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: puff, color: 0xd4d7dc, transparent: true, depthWrite: false }))
      sprite.visible = false; sprite.renderOrder = 3; sprite.raycast = () => {}; scene.add(sprite)
      pool.push({ sprite, age: 0, life: 0, v: new THREE.Vector3() })
    }
    smoke = { origin, pool, spawn: 0 }
  }
}
function emit1(pool: Particle[], init: (p: Particle) => void) {
  const p = pool.find(x => !x.sprite.visible); if (!p) return
  p.age = 0; p.sprite.visible = true; init(p)
}
function stepEffects(dt: number, now: number) {
  let maxLevel = 0
  for (const f of flames) {
    const level = Math.min(1.5, Math.max(0, props.fires?.find(x => x.boiler === f.boiler)?.level ?? 0))
    maxLevel = Math.max(maxLevel, level)
    const on = level > 0.02
    f.light.intensity = on ? (3 + 5 * level) * (reduced ? 1 : 0.8 + 0.25 * Math.sin(now / 47) * Math.sin(now / 131)) : 0
    if (on && !reduced) {
      f.spawn += dt * (35 + 45 * level)
      while (f.spawn >= 1) {
        f.spawn -= 1
        emit1(f.pool, p => {
          p.life = 0.45 + Math.random() * 0.45
          p.v.set(f.length * (0.8 + 0.5 * level) / p.life, (Math.random() - 0.3) * 0.8, (Math.random() - 0.5) * 0.9)
          p.sprite.position.copy(f.origin).add(new THREE.Vector3(0, (Math.random() - 0.5) * 0.3, (Math.random() - 0.5) * 0.3))
        })
      }
    }
    for (const p of f.pool) {
      if (!p.sprite.visible) continue
      if (reduced && on) { p.age = 0.4; }
      p.age += reduced ? 0 : dt
      const t = p.age / p.life
      if (t >= 1 || !on) { p.sprite.visible = false; continue }
      if (!reduced) p.sprite.position.addScaledVector(p.v, dt)
      const s = (0.7 + 0.9 * level) * (0.6 + 0.9 * Math.sin(Math.PI * Math.min(1, t * 1.3)))
      p.sprite.scale.set(s, s, 1)
      p.sprite.material.opacity = 0.5 * (1 - t)
      p.sprite.material.color.setRGB(1, 0.92 - 0.55 * t, 0.7 - 0.66 * t)
    }
    if (reduced && on && !f.pool.some(p => p.sprite.visible)) {
      f.pool.slice(0, 6).forEach((p, k) => { p.sprite.visible = true; p.age = 0.1; p.life = 1; p.sprite.position.copy(f.origin).addScaledVector(f.dir, f.length * (0.15 + k * 0.14)) })
    }
  }
  if (smoke) {
    const on = maxLevel > 0.02
    if (on && !reduced) {
      smoke.spawn += dt * (6 + 10 * maxLevel)
      while (smoke.spawn >= 1) {
        smoke.spawn -= 1
        emit1(smoke.pool, p => {
          p.life = 4 + Math.random() * 2.5
          p.v.set(0.35 + Math.random() * 0.3, 1.6 + Math.random() * 0.8, 0.25 + (Math.random() - 0.5) * 0.4)
          p.sprite.position.copy(smoke!.origin).add(new THREE.Vector3((Math.random() - 0.5) * 0.4, 0, (Math.random() - 0.5) * 0.4))
        })
      }
    }
    for (const p of smoke.pool) {
      if (!p.sprite.visible) continue
      p.age += dt
      const t = p.age / p.life
      if (t >= 1) { p.sprite.visible = false; continue }
      p.sprite.position.addScaledVector(p.v, dt)
      p.v.y *= 1 - 0.25 * dt
      const s = 2 + 8 * t
      p.sprite.scale.set(s, s, 1)
      p.sprite.material.opacity = 0.75 * (1 - t) * Math.min(1, t * 5)
    }
  }
  for (const fan of fans) {
    const flow = props.flows?.find(f => f.system === fan.system && f.boilers.includes(fan.boiler))
    const speed = flow ? Math.min(flow.speed, 1.5) : 0
    if (!reduced && speed > 0) fan.group.rotation.x += dt * (3 + 12 * speed)
  }
  if (host.value) {
    const spinning = String(fans.filter(f => props.flows?.some(x => x.system === f.system && x.speed > 0 && x.boilers.includes(f.boiler))).length)
    if (host.value.dataset.fans !== spinning) host.value.dataset.fans = spinning
    const lit = String(flames.filter(f => f.light.intensity > 0).length)
    if (host.value.dataset.flames !== lit) host.value.dataset.flames = lit
  }
}
function disposeEffects() {
  for (const f of flames) { scene?.remove(f.light); for (const p of f.pool) { p.sprite.material.dispose(); scene?.remove(p.sprite) } }
  for (const p of smoke?.pool ?? []) { p.sprite.material.dispose(); scene?.remove(p.sprite) }
  for (const texture of effectTextures) texture.dispose()
  for (const fan of fans) { fan.group.traverse((o: any) => { if (o.isMesh) o.geometry.dispose() }); scene?.remove(fan.group) }
  flames = []; smoke = null; effectTextures = []; fans = []
}

/* ---- Movie mode: an automatic camera tour with captions ----
   Stops: overview -> burner -> upper drum -> steam outlet -> economizer -> chimney -> overview. Moves follow a raised
   arc (quadratic Bezier) with ease-in-out; at each stop the camera slowly orbits. Any drag, wheel or the button stops it. */
type Stop = { node: string | null; title: string }
let tour: { stops: Stop[]; index: number; phase: 'move' | 'dwell'; start: number; from: any; fromTarget: any; to: any; toTarget: any; ctrl: any } | null = null
const MOVE_MS = 2600, DWELL_MS = 3600
function tourStops(): Stop[] {
  const lit = flames.find(f => (props.fires?.find(x => x.boiler === f.boiler)?.level ?? 0) > 0.02)?.boiler ?? 0
  const name = (key: string) => te('plant.parts.' + key) ? t('plant.parts.' + key) : key
  const list: Stop[] = [{ node: null, title: t('plant.twin.tour.overview') }]
  for (const [node, title] of [[`boiler-${lit}__Burner`, name('Burner')], [`boiler-${lit}__UpperDrum`, name('UpperDrum')], [`boiler-${lit}__SteamOutlet`, name('SteamOutlet')],
    [`economizer-${lit}`, name('Economizer')], ['chimney', t('plant.twin.tour.chimney')]] as const) if (nodes.has(node)) list.push({ node, title })
  list.push({ node: null, title: t('plant.twin.tour.overview') })
  return list
}
function viewOf(name: string | null) {
  if (!name) return { to: home.position.clone(), toTarget: home.target.clone() }
  const node = nodes.get(name)
  const box = new THREE.Box3().setFromObject(node), size = box.getSize(new THREE.Vector3()).length(), to = box.getCenter(new THREE.Vector3())
  const direction = new THREE.Vector3(-1, 0.55, 0.6).normalize()
  // Tall chimney: frame its upper part so the smoke above it is in view.
  if (name === 'chimney') { to.y = box.max.y - (box.max.y - box.min.y) * 0.2; return { to: to.clone().add(direction.multiplyScalar(Math.max(size * 1.6, 12))), toTarget: to } }
  return { to: to.clone().add(direction.multiplyScalar(Math.max(size * 2.6, 12))), toTarget: to }
}
function beginLeg(now: number) {
  if (!tour) return
  const stop = tour.stops[tour.index], v = viewOf(stop.node)
  const from = camera.position.clone(), mid = from.clone().lerp(v.to, 0.5)
  tour.from = from; tour.fromTarget = controls.target.clone(); tour.to = v.to; tour.toTarget = v.toTarget
  tour.ctrl = mid.add(new THREE.Vector3(0, from.distanceTo(v.to) * 0.25 + 2, 0))
  tour.phase = 'move'; tour.start = now
  caption.value = { title: stop.title, lines: stop.node ? (props.values?.[stop.node] ?? []) : [], index: tour.index + 1, total: tour.stops.length }
}
function startTour() {
  if (!camera || touring.value) return
  flight = null
  tour = { stops: tourStops(), index: 0, phase: 'move', start: 0, from: null, fromTarget: null, to: null, toTarget: null, ctrl: null }
  touring.value = true; controls.enabled = false
  beginLeg(performance.now())
}
function stopTour() {
  if (!tour && !touring.value) return
  tour = null; touring.value = false; caption.value = null
  if (controls) controls.enabled = true
}
function stepTour(now: number, dt: number) {
  if (!tour) return
  if (tour.phase === 'move') {
    const k = reduced ? 1 : Math.min(1, (now - tour.start) / MOVE_MS), e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2
    const a = tour.from.clone().lerp(tour.ctrl, e), b = tour.ctrl.clone().lerp(tour.to, e)
    camera.position.copy(a.lerp(b, e)); controls.target.lerpVectors(tour.fromTarget, tour.toTarget, e)
    if (k >= 1) { tour.phase = 'dwell'; tour.start = now }
    return
  }
  if (!reduced) {  // slow orbit around the stop
    const offset = camera.position.clone().sub(controls.target)
    offset.applyAxisAngle(new THREE.Vector3(0, 1, 0), dt * 0.12)
    camera.position.copy(controls.target).add(offset)
  }
  if (now - tour.start >= DWELL_MS) {
    tour.index++
    if (tour.index >= tour.stops.length) { stopTour(); return }
    beginLeg(now)
  }
}
watch(() => props.values, () => { if (tour && caption.value) { const stop = tour.stops[tour.index]; caption.value = { ...caption.value, lines: stop.node ? (props.values?.[stop.node] ?? []) : [] } } }, { deep: true })

function meshes(name: string) {
  if (!meshesOf.has(name)) { const list: any[] = []; nodes.get(name)?.traverse((o: any) => { if (o.isMesh) list.push(o) }); meshesOf.set(name, list) }
  return meshesOf.get(name)!
}
function paint(now: number) {
  for (const list of meshesOf.values()) for (const mesh of list) { mesh.material.emissive.setHex(0); mesh.material.emissiveIntensity = 1 }
  const pulse = reduced ? 0.8 : 0.45 + 0.55 * (0.5 + 0.5 * Math.sin(now / 260))
  for (const mark of props.marks) for (const mesh of meshes(mark.node)) {
    mesh.material.emissive.setHex(LEVEL[mark.level]); mesh.material.emissiveIntensity = mark.unacked ? pulse : 0.55
  }
}
function centre(name: string) {
  const node = nodes.get(name); if (!node) return null
  return new THREE.Box3().setFromObject(node).getCenter(new THREE.Vector3())
}
function project(point: any) {
  const v = point.clone().project(camera), el = host.value!
  return { x: (v.x + 1) / 2 * el.clientWidth, y: (1 - v.y) / 2 * el.clientHeight, visible: v.z < 1 }
}
function place() {
  const el = host.value!; if (!el) return
  props.boilers.forEach((boiler, i) => {
    const label = labelEls.value[i], anchor = nodes.get(`boiler-${boiler.index}__Anchor_Label`) ?? nodes.get(`boiler-${boiler.index}`)
    if (!label || !anchor) return
    const p = project(anchor.getWorldPosition(new THREE.Vector3()).add(new THREE.Vector3(0, 1.2, 0)))
    label.style.transform = `translate(${Math.round(p.x)}px, ${Math.round(p.y)}px) translate(-50%, -100%)`
    label.style.visibility = p.visible ? 'visible' : 'hidden'
  })
  // Value tags: above the part's box; a tag that would overlap a boiler label or an earlier tag moves up until clear.
  const taken: { l: number; r: number; t: number; b: number }[] = labelEls.value.filter(Boolean).map(label => {
    const r = label.getBoundingClientRect(), base = el.getBoundingClientRect()
    return { l: r.left - base.left, r: r.right - base.left, t: r.top - base.top, b: r.bottom - base.top }
  })
  for (const tag of props.tags ?? []) {
    const tagEl = tagEls.value[tag.key], node = nodes.get(tag.node)
    if (!tagEl) continue
    if (!node) { tagEl.style.visibility = 'hidden'; continue }
    const box = new THREE.Box3().setFromObject(node), top = box.getCenter(new THREE.Vector3()); top.y = box.max.y
    const p = project(top), w = tagEl.offsetWidth, h = tagEl.offsetHeight
    let y = p.y - h
    for (let i = 0; i < 8; i++) {
      const hit = taken.find(r => p.x - w / 2 < r.r && p.x + w / 2 > r.l && y < r.b && y + h > r.t)
      if (!hit) break
      y = hit.t - h - 2
    }
    taken.push({ l: p.x - w / 2, r: p.x + w / 2, t: y, b: y + h })
    tagEl.style.transform = `translate(${Math.round(p.x - w / 2)}px, ${Math.round(y)}px)`
    tagEl.style.visibility = p.visible ? 'visible' : 'hidden'
  }
  const target = props.focus ? centre(props.focus) : null
  calloutVisible.value = !!target
  if (!target || !bubble.value || !arrow.value || !ring.value) return
  const p = project(target), w = bubble.value.offsetWidth, h = bubble.value.offsetHeight
  const minX = (props.inset?.left ?? 0) + 8, maxX = el.clientWidth - (props.inset?.right ?? 0) - w - 8
  const right = p.x < (minX + maxX + w) / 2
  const bx = Math.max(minX, Math.min(maxX, right ? p.x + 70 : p.x - 70 - w))
  const by = Math.max(8, Math.min(el.clientHeight - h - 8, p.y - h - 40))
  bubble.value.style.transform = `translate(${Math.round(bx)}px, ${Math.round(by)}px)`
  const ax = right ? bx : bx + w, ay = by + Math.min(h - 12, 28)
  // Stop the arrowhead at the ring's edge so it points at the part instead of covering it.
  const dx = p.x - ax, dy = p.y - ay, len = Math.hypot(dx, dy) || 1, ex = p.x - dx / len * 18, ey = p.y - dy / len * 18
  for (const line of [halo.value, arrow.value]) {
    line?.setAttribute('x1', String(ax)); line?.setAttribute('y1', String(ay)); line?.setAttribute('x2', String(ex)); line?.setAttribute('y2', String(ey))
  }
  ring.value.setAttribute('cx', String(p.x)); ring.value.setAttribute('cy', String(p.y))
}
function fly(name: string | null) {
  if (!camera) return
  if (!name) { flight = { from: camera.position.clone(), to: home.position, fromTarget: controls.target.clone(), toTarget: home.target, start: performance.now() }; return }
  const node = nodes.get(name)
  if (!node) return
  const box = new THREE.Box3().setFromObject(node), size = box.getSize(new THREE.Vector3()).length(), to = box.getCenter(new THREE.Vector3())
  // Auxiliary equipment sits behind or beside its boiler: approach from its own side so the boiler does not hide it.
  const owner = node.userData?.plant_boiler ? nodes.get(node.userData.plant_boiler) : null
  const side = owner ? to.clone().sub(new THREE.Box3().setFromObject(owner).getCenter(new THREE.Vector3())).setY(0) : null
  const direction = side && side.lengthSq() > 1 ? side.normalize().add(new THREE.Vector3(0, 0.8, 0)).normalize()
    : camera.position.clone().sub(controls.target).normalize()
  const distance = Math.max(size * 2.4, 14)
  flight = { from: camera.position.clone(), to: to.clone().add(direction.multiplyScalar(distance)), fromTarget: controls.target.clone(), toTarget: to, start: performance.now() }
}
function step(now: number) {
  if (!flight) return
  const k = reduced ? 1 : Math.min(1, (now - flight.start) / 700), e = 1 - Math.pow(1 - k, 3)
  camera.position.lerpVectors(flight.from, flight.to, e); controls.target.lerpVectors(flight.fromTarget, flight.toTarget, e)
  if (k >= 1) flight = null
}
function loop(now: number) {
  frame = requestAnimationFrame(loop)
  if (document.hidden) { last = now; return }
  const dt = last ? Math.min(0.1, (now - last) / 1000) : 0; last = now
  stepTour(now, dt); step(now); controls.update(); paint(now); stepFlows(dt); stepEffects(dt, now); if (composer) composer.render(); else renderer.render(scene, camera); place()
}
function hit(event: PointerEvent) {
  const el = renderer.domElement as HTMLCanvasElement, rect = el.getBoundingClientRect()
  const ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2((event.clientX - rect.left) / rect.width * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1), camera)
  for (const found of ray.intersectObject(root, true)) {
    let o = found.object
    while (o && !o.userData?.plant_part && !o.userData?.plant_unit) o = o.parent
    if (!o) continue
    emit('pick', { unit: o.userData.plant_boiler ?? o.userData.plant_unit, part: o.userData.plant_part ?? o.userData.plant_group ?? '' })
    return
  }
  emit('clear')
}
function resize() {
  const el = host.value; if (!el || !renderer) return
  const w = el.clientWidth, h = Math.max(el.clientHeight, 1)
  renderer.setSize(w, h); composer?.setSize(w, h); camera.aspect = w / h
  // Shift the view so the scene centre sits in the gap between the floating panels.
  const shift = ((props.inset?.left ?? 0) - (props.inset?.right ?? 0)) / 2
  if (shift) camera.setViewOffset(w, h, -shift, 0, w, h); else camera.clearViewOffset()
  camera.updateProjectionMatrix()
}
watch(() => props.inset, resize, { deep: true })
function resetView() { stopTour(); fly(null) }
defineExpose({ resetView, startTour, stopTour })

onMounted(async () => {
  try {
    THREE = await import('three')
    const [{ GLTFLoader }, { OrbitControls }, { RoomEnvironment }] = await Promise.all([
      import('three/addons/loaders/GLTFLoader.js'), import('three/addons/controls/OrbitControls.js'), import('three/addons/environments/RoomEnvironment.js')])
    const [gltf, pipes] = await Promise.all([new GLTFLoader().loadAsync(sceneUrl(props.count)), scenePipes(props.count)])
    if (disposed || !host.value) return
    renderer = new THREE.WebGLRenderer({ antialias: true }); renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
    renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.NeutralToneMapping
    renderer.domElement.setAttribute('aria-label', t('plant.twin.hint'))
    host.value.prepend(renderer.domElement)
    scene = new THREE.Scene(); scene.background = new THREE.Color(token('--stage-bg'))
    scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture
    scene.add(new THREE.HemisphereLight(0xffffff, 0x3a3d42, 0.8))
    const sun = new THREE.DirectionalLight(0xffffff, 1.4); sun.position.set(-30, 60, 40); scene.add(sun)
    root = gltf.scene; scene.add(root)
    root.traverse((o: any) => {
      if (o.name) nodes.set(o.name, o)
      if (o.isMesh) { o.material = o.material.clone(); o.material.emissive ??= new THREE.Color(0) }
    })
    for (const name of nodes.keys()) if (/^boiler-\d+__|^(economizer|forced-fan|induced-fan)-\d+$/.test(name)) meshes(name)
    buildFlows(pipes)
    buildEffects()
    const box = new THREE.Box3().setFromObject(root), size = box.getSize(new THREE.Vector3())
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(size.x + 20, size.z + 20), new THREE.MeshStandardMaterial({ color: token('--line'), roughness: 1 }))
    ground.rotation.x = -Math.PI / 2; ground.position.set(box.getCenter(new THREE.Vector3()).x, box.min.y - 0.02, box.getCenter(new THREE.Vector3()).z); scene.add(ground)
    camera = new THREE.PerspectiveCamera(35, 1, 0.5, 2000)
    controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true; controls.maxPolarAngle = Math.PI * 0.48
    // Glow (2026-12-02): one bloom pass with a high threshold, so only the flame and flow dots (colours above 1) glow.
    try {
      const [{ EffectComposer }, { RenderPass }, { UnrealBloomPass }, { OutputPass }] = await Promise.all([
        import('three/addons/postprocessing/EffectComposer.js'), import('three/addons/postprocessing/RenderPass.js'),
        import('three/addons/postprocessing/UnrealBloomPass.js'), import('three/addons/postprocessing/OutputPass.js')])
      composer = new EffectComposer(renderer); composer.addPass(new RenderPass(scene, camera))
      bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.4, 0.35, 1.3); composer.addPass(bloom); composer.addPass(new OutputPass())
    } catch { composer = null; bloom = null }
    const c = box.getCenter(new THREE.Vector3())
    // Boilers stand in a row along +z, burners facing -x: look at the fronts across the row so labels spread out.
    // Back off in proportion to how much of the width the floating panels cover.
    const free = host.value.clientWidth - (props.inset?.left ?? 0) - (props.inset?.right ?? 0)
    // Narrow (portrait) stages see less width at the same distance, so back off further there too.
    const aspect = host.value.clientWidth / Math.max(host.value.clientHeight, 1)
    const fit = Math.max(Math.min(1.6, Math.max(1, host.value.clientWidth / Math.max(free, 1)) * 0.8), Math.min(1.8, 1.25 / aspect))
    home = { position: c.clone().add(new THREE.Vector3(-1, 0.8, 0.45).normalize().multiplyScalar(size.length() * 0.62 * Math.max(1, fit))), target: c.clone() }
    camera.position.copy(home.position); controls.target.copy(home.target)
    renderer.domElement.addEventListener('pointerdown', (e: PointerEvent) => { stopTour(); down = { x: e.clientX, y: e.clientY } })
    renderer.domElement.addEventListener('wheel', () => stopTour(), { passive: true })
    renderer.domElement.addEventListener('pointerup', (e: PointerEvent) => { if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 5) hit(e); down = null })
    observer = new ResizeObserver(resize); observer.observe(host.value); resize()
    status.value = 'ready'
    if (props.focus) fly(props.focus)
    frame = requestAnimationFrame(loop)
  } catch {
    status.value = 'failed'; emit('fallback')
  }
})
watch(() => props.focus, name => { if (status.value === 'ready' && name) { stopTour(); fly(name) } })
onUnmounted(() => {
  disposed = true; cancelAnimationFrame(frame); observer?.disconnect(); controls?.dispose()
  root?.traverse((o: any) => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose() } })
  for (const line of flowLines) { line.mesh.geometry.dispose(); line.mesh.material.dispose(); line.texture.dispose(); line.dots.geometry.dispose(); line.dots.material.dispose() }
  flowLines = []
  disposeEffects()
  bloom?.dispose(); composer?.dispose(); dotTex?.dispose(); composer = null; bloom = null; dotTex = null
  scene?.environment?.dispose(); renderer?.dispose(); renderer?.domElement.remove()
})
</script>

<template>
  <div ref="host" class="twin" data-v2-twin :data-state="status">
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
        <defs><marker id="twin-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" /></marker></defs>
        <line ref="halo" class="halo" />
        <line ref="arrow" marker-end="url(#twin-arrow)" />
        <circle ref="ring" r="16" />
      </svg>
      <div ref="bubble" class="bubble" :class="{ on: calloutVisible }" role="dialog" :aria-hidden="!calloutVisible" data-twin-callout>
        <slot name="callout" />
      </div>
      <div class="movie" :style="{ left: `calc(${inset?.left ?? 0}px + (100% - ${(inset?.left ?? 0) + (inset?.right ?? 0)}px) / 2)` }">
        <div v-if="caption" class="caption" role="status" aria-live="polite" data-twin-caption>
          <span class="step num">{{ caption.index }} / {{ caption.total }}</span>
          <b>{{ caption.title }}</b>
          <span v-for="line in caption.lines" :key="line" class="line">{{ line }}</span>
        </div>
        <button type="button" class="movie-btn" :class="{ on: touring }" data-twin-movie @click="touring ? stopTour() : startTour()">
          {{ touring ? t('plant.twin.tour.stop') : t('plant.twin.tour.start') }}
        </button>
        <span class="movie-note">{{ t('plant.twin.tour.note') }}</span>
      </div>
    </template>
  </div>
</template>

<style scoped>
.twin { position: relative; width: 100%; height: 100%; min-height: 280px; overflow: hidden; background: var(--stage-bg); }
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
/* Accent line on a dark halo so the pointer stays visible over both light steel and the dark floor. */
.pointer line { stroke: var(--focus); stroke-width: 2.5; }
.pointer line.halo { stroke: var(--halo); stroke-width: 6; }
.pointer marker path { fill: var(--focus); }
.pointer circle { fill: none; stroke: var(--focus); stroke-width: 3; }
@media (prefers-reduced-motion: no-preference) { .pointer circle { animation: ring 1.2s ease-out infinite; transform-box: fill-box; transform-origin: center; } }
@keyframes ring { from { transform: scale(.6); opacity: 1; } to { transform: scale(1.4); opacity: 0; } }
.bubble { position: absolute; left: 0; top: 0; width: 300px; max-width: calc(100% - 16px); display: none; padding: 12px 14px; border-radius: var(--radius);
  background: var(--surface); border: 1px solid var(--line-strong); box-shadow: var(--shadow-lg); }
.bubble.on { display: grid; gap: 8px; }
.movie { position: absolute; top: 60px; transform: translateX(-50%); display: grid; justify-items: center; gap: 6px; pointer-events: none; max-width: calc(100% - 24px); }
.movie-btn { order: -2; pointer-events: auto; min-height: 36px; padding: 6px 16px; border-radius: var(--radius-pill); border: 1px solid var(--line-strong); background: var(--overlay); color: var(--text); font: inherit; cursor: pointer; }
.movie-btn:hover { border-color: var(--focus); }
.movie-btn.on { border-color: var(--tour); color: var(--tour); }
.movie-note { order: -1; font-size: var(--fs-caption); color: var(--muted); background: var(--overlay-weak); padding: 1px 8px; border-radius: var(--radius-sm); }
.caption { display: grid; justify-items: center; gap: 2px; padding: 10px 22px; border-radius: var(--radius-lg); background: var(--overlay-weak); border: 1px solid var(--hairline); text-align: center; }
.caption b { font-size: var(--fs-lead); color: var(--text-strong); letter-spacing: .02em; }
.caption .line { font-size: var(--fs-meta); color: var(--text-2); font-variant-numeric: tabular-nums; }
.caption .step { font-size: var(--fs-caption); color: var(--tour); }
@media (prefers-reduced-motion: no-preference) { .caption { animation: cap .5s ease-out; } }
@keyframes cap { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
</style>
