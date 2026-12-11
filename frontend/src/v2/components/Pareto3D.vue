<script setup lang="ts">
// Three-objective Pareto set in 3D (2026-11-13): x = fast reserve, y (up) = fuel, z = delivered steam.
// Drag to rotate, wheel to zoom, click a point to select it. Keyboard users select from the table in the
// parent panel; this canvas is a view of the same points.
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type * as ThreeNS from 'three'
import type { OrbitControls } from 'three/addons/controls/OrbitControls.js'

export type Point3 = { id: number; x: number; y: number; z: number; full: boolean }
const props = defineProps<{ points: Point3[]; selected: number; recommended: number | null
  labels: { x: string; y: string; z: string }; description: string; digits?: { x: number; y: number; z: number } }>()
const emit = defineEmits<{ select: [id: number] }>()

const host = ref<HTMLDivElement>(), failed = ref(false)
let THREE: typeof ThreeNS | undefined, renderer: ThreeNS.WebGLRenderer | undefined, scene: ThreeNS.Scene | undefined
let camera: ThreeNS.PerspectiveCamera | undefined, controls: OrbitControls | undefined, raycaster: ThreeNS.Raycaster | undefined
let content: ThreeNS.Group | undefined, observer: ResizeObserver | undefined, frame = 0, disposed = false
let spheres: ThreeNS.Mesh[] = [], down: { x: number; y: number } | null = null

const css = (name: string, fallback: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback

function render() {
  if (frame || !renderer) return
  frame = requestAnimationFrame(() => { frame = 0; controls?.update(); if (renderer && scene && camera) renderer.render(scene, camera) })
}

function label(text: string, color: string, size = 30) {
  const T = THREE!, canvas = document.createElement('canvas'), ctx = canvas.getContext('2d')!
  ctx.font = `${size}px ${css('--font', 'sans-serif')}`
  const w = Math.ceil(ctx.measureText(text).width) + 12
  canvas.width = w; canvas.height = size + 14
  ctx.font = `${size}px ${css('--font', 'sans-serif')}`
  ctx.fillStyle = color; ctx.textBaseline = 'middle'; ctx.fillText(text, 6, canvas.height / 2)
  const texture = new T.CanvasTexture(canvas); texture.colorSpace = T.SRGBColorSpace
  const sprite = new T.Sprite(new T.SpriteMaterial({ map: texture, depthTest: false, transparent: true }))
  const scale = 0.0055
  sprite.scale.set(canvas.width * scale, canvas.height * scale, 1)
  return sprite
}

function disposeGroup(group: ThreeNS.Object3D) {
  group.traverse(o => {
    const m = o as ThreeNS.Mesh
    m.geometry?.dispose()
    const mats = Array.isArray(m.material) ? m.material : m.material ? [m.material] : []
    for (const mat of mats) { (mat as ThreeNS.SpriteMaterial).map?.dispose(); mat.dispose() }
  })
}

function build() {
  if (!THREE || !scene) return
  const T = THREE
  if (content) { scene.remove(content); disposeGroup(content) }
  content = new T.Group(); spheres = []
  scene.add(content)
  const pts = props.points
  if (!pts.length) { render(); return }
  const range = (k: 'x' | 'y' | 'z') => { const v = pts.map(p => p[k]); const lo = Math.min(...v), hi = Math.max(...v); return [lo, hi > lo ? hi : lo + 1] as const }
  const rx = range('x'), ry = range('y'), rz = range('z')
  const map = (p: { x: number; y: number; z: number }) => new T.Vector3((p.x - rx[0]) / (rx[1] - rx[0]) * 2 - 1, (p.y - ry[0]) / (ry[1] - ry[0]) * 2 - 1, (p.z - rz[0]) / (rz[1] - rz[0]) * 2 - 1)
  const line = css('--line-strong', '#4a4d53'), text = css('--text-2', '#babcbf'), accent = css('--accent', '#7fa8de')
  const muted = css('--muted', '#94979c'), rec = css('--alarm-medium', '#ee8a35'), strong = css('--text', '#e8e9ea')

  // Box frame and floor grid.
  const box = new T.LineSegments(new T.EdgesGeometry(new T.BoxGeometry(2, 2, 2)), new T.LineBasicMaterial({ color: line, transparent: true, opacity: .55 }))
  content.add(box)
  const grid = new T.GridHelper(2, 6, line, line); grid.position.y = -1
  ;(grid.material as ThreeNS.Material).transparent = true; (grid.material as ThreeNS.Material).opacity = .35
  content.add(grid)

  // Axis names and end values.
  const d = props.digits ?? { x: 2, y: 0, z: 1 }
  const add = (s: ThreeNS.Sprite, x: number, y: number, z: number) => { s.position.set(x, y, z); content!.add(s) }
  add(label(props.labels.x, text), 0, -1.22, 1.25)
  add(label(rx[0].toFixed(d.x), muted, 24), -1, -1.2, 1.3); add(label(rx[1].toFixed(d.x), muted, 24), 1, -1.2, 1.3)
  add(label(props.labels.y, text), -1.35, 0, 1.1)
  add(label(ry[0].toFixed(d.y), muted, 24), -1.3, -1, 1); add(label(ry[1].toFixed(d.y), muted, 24), -1.3, 1, 1)
  add(label(props.labels.z, text), 1.3, -1.22, 0)
  add(label(rz[0].toFixed(d.z), muted, 24), 1.35, -0.95, -1); add(label(rz[1].toFixed(d.z), muted, 24), 1.35, -0.95, 1)

  // Lines joining points of the same steam level, ordered by reserve: each is one fuel-reserve trade-off curve.
  // Colour runs from muted (least steam) to accent (meets demand), so the quantity axis reads at a glance.
  const shade = (z: number) => new T.Color(muted).lerp(new T.Color(accent), (z - rz[0]) / (rz[1] - rz[0]))
  const levels = new Map<string, Point3[]>()
  for (const p of pts) { const k = p.z.toFixed(3); levels.set(k, [...(levels.get(k) ?? []), p]) }
  const ordered = [...levels.values()].map(g => g.slice().sort((a, b) => a.x - b.x)).sort((a, b) => a[0].z - b[0].z)
  for (const group of ordered) {
    if (group.length < 2) continue
    const g = new T.BufferGeometry().setFromPoints(group.map(map))
    content.add(new T.Line(g, new T.LineBasicMaterial({ color: shade(group[0].z), transparent: true, opacity: .9 })))
  }
  // Translucent surface between neighbouring steam levels. Each level is resampled to the same number of
  // points along its reserve order, then consecutive levels are joined by triangle strips.
  const N = 12
  const resample = (g: Point3[]) => Array.from({ length: N }, (_, i) => {
    const t = i / (N - 1) * (g.length - 1), j = Math.min(Math.floor(t), g.length - 2), f = t - j
    const a = g[j], b = g[Math.max(0, Math.min(j + 1, g.length - 1))]
    return map({ x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f, z: a.z + (b.z - a.z) * f })
  })
  const rows = ordered.filter(g => g.length >= 2).map(g => ({ z: g[0].z, pts: resample(g) }))
  if (rows.length >= 2) {
    const pos: number[] = [], col: number[] = []
    for (let r = 0; r + 1 < rows.length; r++) {
      const A = rows[r].pts, B = rows[r + 1].pts, ca = shade(rows[r].z), cb = shade(rows[r + 1].z)
      for (let i = 0; i + 1 < N; i++) {
        for (const [v, c] of [[A[i], ca], [B[i], cb], [A[i + 1], ca], [A[i + 1], ca], [B[i], cb], [B[i + 1], cb]] as [ThreeNS.Vector3, ThreeNS.Color][]) {
          pos.push(v.x, v.y, v.z); col.push(c.r, c.g, c.b)
        }
      }
    }
    const sg = new T.BufferGeometry()
    sg.setAttribute('position', new T.Float32BufferAttribute(pos, 3)); sg.setAttribute('color', new T.Float32BufferAttribute(col, 3))
    content.add(new T.Mesh(sg, new T.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: .18, side: T.DoubleSide, depthWrite: false })))
  }

  // Points.
  const geo = new T.SphereGeometry(1, 18, 12)
  for (const p of pts) {
    const isRec = p.id === props.recommended, isSel = p.id === props.selected
    const color = isSel ? new T.Color(strong) : isRec ? new T.Color(rec) : shade(p.z)
    const mesh = new T.Mesh(geo, new T.MeshBasicMaterial({ color }))
    mesh.scale.setScalar(isSel ? .055 : isRec ? .048 : .03)
    mesh.position.copy(map(p)); mesh.userData.id = p.id
    content.add(mesh); spheres.push(mesh)
    if (isSel) {
      const ring = new T.Mesh(new T.RingGeometry(.075, .09, 32), new T.MeshBasicMaterial({ color: strong, side: T.DoubleSide, transparent: true, opacity: .9 }))
      ring.position.copy(mesh.position); ring.userData.billboard = true
      content.add(ring)
    }
  }
  render()
}

function resize() {
  if (!host.value || !renderer || !camera) return
  const w = host.value.clientWidth, h = host.value.clientHeight
  if (!w || !h) return
  renderer.setSize(w, h, false); camera.aspect = w / h; camera.fov = w / h < 1.3 ? 50 : 38; camera.updateProjectionMatrix(); render()
}

function pointerDown(e: PointerEvent) { down = { x: e.clientX, y: e.clientY } }
function pointerUp(e: PointerEvent) {
  if (!down || !renderer || !camera || !raycaster || !THREE) return
  const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5
  down = null
  if (moved) return
  const rect = renderer.domElement.getBoundingClientRect()
  const ndc = new THREE.Vector2((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1)
  raycaster.setFromCamera(ndc, camera)
  // Pick the sphere nearest to the ray, within a tolerance, so small points stay easy to hit.
  let best: { id: number; d: number } | null = null
  for (const s of spheres) {
    const d = raycaster.ray.distanceToPoint(s.position)
    if (d < .09 && (!best || d < best.d)) best = { id: s.userData.id as number, d }
  }
  if (best) emit('select', best.id)
}

onMounted(async () => {
  try {
    const [three, { OrbitControls: Controls }] = await Promise.all([import('three'), import('three/addons/controls/OrbitControls.js')])
    if (disposed || !host.value) return
    THREE = three
    scene = new three.Scene()
    renderer = new three.WebGLRenderer({ antialias: true, alpha: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.setClearColor(0x000000, 0)
    renderer.outputColorSpace = three.SRGBColorSpace
    const canvas = renderer.domElement
    canvas.setAttribute('role', 'img'); canvas.setAttribute('aria-label', props.description)
    canvas.style.width = '100%'; canvas.style.height = '100%'; canvas.style.display = 'block'; canvas.style.touchAction = 'none'
    canvas.addEventListener('pointerdown', pointerDown); canvas.addEventListener('pointerup', pointerUp)
    host.value.appendChild(canvas)
    camera = new three.PerspectiveCamera(38, 1, .1, 50)
    camera.position.set(2.7, 1.5, 4.6)
    controls = new Controls(camera, canvas)
    controls.enablePan = false; controls.minDistance = 2.5; controls.maxDistance = 9; controls.target.set(0, -0.2, 0)
    controls.addEventListener('change', () => {
      // Keep the selection ring facing the camera.
      content?.traverse(o => { if (o.userData.billboard && camera) o.quaternion.copy(camera.quaternion) })
      render()
    })
    raycaster = new three.Raycaster()
    observer = new ResizeObserver(resize); observer.observe(host.value)
    resize(); build()
    content?.traverse(o => { if (o.userData.billboard && camera) o.quaternion.copy(camera.quaternion) })
    render()
  } catch { failed.value = true }
})

watch(() => [props.points, props.selected, props.recommended, props.labels.x], () => {
  build(); content?.traverse(o => { if (o.userData.billboard && camera) o.quaternion.copy(camera.quaternion) }); render()
})

onBeforeUnmount(() => {
  disposed = true
  if (frame) cancelAnimationFrame(frame)
  observer?.disconnect(); controls?.dispose()
  if (content) disposeGroup(content)
  renderer?.dispose(); renderer?.domElement.remove()
})
</script>

<template>
  <div class="pareto3d" data-v2-pareto3d>
    <div ref="host" class="host"></div>
    <p v-if="failed" class="meta" role="status"><slot name="fallback" /></p>
  </div>
</template>

<style scoped>
.pareto3d { position: relative; width: 100%; height: 380px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface-2); }
.host { position: absolute; inset: 0; cursor: grab; }
.host:active { cursor: grabbing; }
.pareto3d > p { position: absolute; inset: auto 12px 12px 12px; }
@media (max-width: 900px) { .pareto3d { height: 300px; } }
</style>
