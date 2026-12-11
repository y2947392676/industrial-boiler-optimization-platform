/**
 * Process flow layer for PlantTwinV3 (2026-12-09, revised the same day after "the see-through goes too far").
 * Learned from industrial cutaway / ghosting views (see docs/research/2026-12-09/cutaway-3d/说明.md): keep the plant solid
 * and realistic, open only the equipment the process runs through, and keep the context intact.
 *   - Flow paths: each exported pipe and each path inside equipment (plant-xray.ts) is a glowing tube with dashes and
 *     particles moving in the flow direction. Always on; tubes are depth-tested, so walls hide them like real pipes.
 *   - Reveal ("透视", on by default): process equipment is cut open on the side facing the camera (per-unit clipping plane
 *     that turns with the view), pipes and ducts turn to glass, and flow paths still hidden behind something show as a
 *     faint trace. Structure, buildings and ground stay as they are.
 *   - Stage: its tubes and burning volumes stay bright, the others dim.
 * Speeds come from the overview flows (measured, or inferred from firing); nothing moves without data. Illustrative.
 */
import type { V3Kind, V3Pipe } from '../plant-v3'
import { XCOLOR, XGATE, xrayScene, xraySystem, type XLabel, type XP } from '../plant-xray'

/* eslint-disable @typescript-eslint/no-explicit-any */
export type XFlowAt = (system: string, boiler: number | null) => { speed: number; inferred: boolean } | null
export type Xray = {
  stages: string[]; labels: XLabel[]; systems: string[]; nodes: Record<string, string[]>
  systemsOf(stage: string): string[]
  setReveal(on: boolean): void; setStage(stage: string | null): void
  stageBox(stage: string | null): { centre: any; size: number } | null
  step(dt: number, flowAt: XFlowAt, level: (boiler: number) => number, camera: any): number
  dispose(): void
}

const TUBE_V = `varying vec2 vUv; varying float vF;
void main() {
  vUv = uv;
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vF = abs(dot(normalize(normalMatrix * normal), normalize(-mv.xyz)));
  gl_Position = projectionMatrix * mv;
}`
const TUBE_F = `uniform vec3 colorA; uniform vec3 colorB; uniform float offset; uniform float len; uniform float gap; uniform float run; uniform float uActive; uniform float uFaint;
varying vec2 vUv; varying float vF;
void main() {
  float s = vUv.x * len - offset;
  float ph = fract(s / gap);
  float dash = smoothstep(0.0, 0.12, ph) * (1.0 - smoothstep(0.3, 0.55, ph));
  vec3 c = mix(colorA, colorB, vUv.x);
  float core = 0.45 + 0.55 * vF;
  float glow = (0.5 + 1.5 * dash * run) * core;
  gl_FragColor = vec4(c * glow * uActive * uFaint, (0.35 + 0.6 * dash * run) * core * uActive * uFaint);
}`

export function createXray(THREE: any, scene: any, root: any, kind: V3Kind, pipes: V3Pipe[], scale: { dot: number; dotSize: number }): Xray {
  const def = xrayScene(kind)
  const textures: any[] = [], materials: any[] = [], geometries: any[] = []
  const glow = (stops: [number, string][]) => {
    const c = document.createElement('canvas'); c.width = c.height = 64
    const g = c.getContext('2d')!, grad = g.createRadialGradient(32, 32, 0, 32, 32, 32)
    for (const [at, colour] of stops) grad.addColorStop(at, colour)
    g.fillStyle = grad; g.fillRect(0, 0, 64, 64)
    const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace; textures.push(tex); return tex
  }
  const dotTex = glow([[0, 'rgba(255,255,255,1)'], [0.35, 'rgba(255,255,255,0.7)'], [1, 'rgba(255,255,255,0)']])
  const fireTex = glow([[0, 'rgba(255,250,225,1)'], [0.25, 'rgba(255,196,90,0.85)'], [0.6, 'rgba(255,90,20,0.35)'], [1, 'rgba(255,40,0,0)']])
  const blueTex = glow([[0, 'rgba(235,245,255,1)'], [0.3, 'rgba(120,180,255,0.8)'], [0.7, 'rgba(40,100,255,0.3)'], [1, 'rgba(20,60,255,0)']])

  /* ---- cutaway units and glass pipes ---- */
  const pipeIds = new Set(pipes.map(p => p.id))
  type Cut = { node: any; centre: any; plane: any; meshes: { mesh: any; side: number }[] }
  const cuts: Cut[] = []
  const cutOf = new Map<any, Cut>()
  for (const name of def.cut) {
    const node = root.getObjectByName(name); if (!node) continue
    const cut: Cut = { node, centre: new THREE.Box3().setFromObject(node).getCenter(new THREE.Vector3()), plane: new THREE.Plane(), meshes: [] }
    cuts.push(cut); cutOf.set(node, cut)
  }
  const glass: { mesh: any; transparent: boolean; opacity: number; depthWrite: boolean }[] = []
  root.traverse((o: any) => {
    if (!o.isMesh) return
    let cut: Cut | undefined, isGlass = false
    for (let p = o; p; p = p.parent) {
      if (!cut && cutOf.has(p)) cut = cutOf.get(p)
      if (p.name && (pipeIds.has(p.name) || def.glass?.test(p.name))) isGlass = true
    }
    if (isGlass) glass.push({ mesh: o, transparent: o.material.transparent, opacity: o.material.opacity, depthWrite: o.material.depthWrite })
    else if (cut) cut.meshes.push({ mesh: o, side: o.material.side })
  })
  // Cut through the main body (largest mesh), not the node's box: a node that also holds a long duct (the FGD absorber
  // with its outlet to the chimney) has its box centre behind the vessel, and the plane then removed the whole vessel.
  for (const cut of cuts) {
    let best = -1
    for (const { mesh } of cut.meshes) {
      const box = new THREE.Box3().setFromObject(mesh), size = box.getSize(new THREE.Vector3()), volume = size.x * size.y * size.z
      if (volume > best) { best = volume; box.getCenter(cut.centre) }
    }
  }

  /* ---- glowing tubes: a depth-tested pass, and a faint pass for the parts behind walls (reveal only) ---- */
  type Tube = { inner: boolean; stage: string; system: string; boiler: number | null; path: any; length: number; mesh: any; ghost: any; dots: any; u: Float32Array; a: any; b: any; offset: number }
  const tubes: Tube[] = []
  const group = new THREE.Group(); scene.add(group)
  const stageOfPipe = (id: string) => def.pipeStage.find(([re]) => re.test(id))?.[1] ?? null
  function addTube(inner: boolean, stage: string, system: string, to: string | undefined, boiler: number | null, points: XP[] | number[][], radius: number) {
    if (!XCOLOR[system]) return
    const v = points.map(p => new THREE.Vector3(p[0], p[1], p[2]))
    const path = new THREE.CurvePath(); let length = 0
    for (let i = 1; i < v.length; i++) { if (v[i].distanceTo(v[i - 1]) < 1e-4) continue; path.add(new THREE.LineCurve3(v[i - 1], v[i])); length += v[i].distanceTo(v[i - 1]) }
    if (length < 0.05) return
    const segments = Math.min(600, Math.max(8, Math.ceil(length / Math.max(radius, 0.05)) * 2))
    const geometry = new THREE.TubeGeometry(path, segments, radius, 10, false); geometries.push(geometry)
    const a = new THREE.Color(XCOLOR[system]), b = new THREE.Color(XCOLOR[to ?? system])
    const uniforms = () => ({ colorA: { value: a }, colorB: { value: b }, offset: { value: 0 }, len: { value: length }, gap: { value: Math.max(radius * 9, scale.dotSize * 6) }, run: { value: 0 }, uActive: { value: 1 }, uFaint: { value: 1 } })
    const material = new THREE.ShaderMaterial({ vertexShader: TUBE_V, fragmentShader: TUBE_F, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, uniforms: uniforms() })
    const ghostMat = new THREE.ShaderMaterial({ vertexShader: TUBE_V, fragmentShader: TUBE_F, transparent: true, depthWrite: false, depthFunc: THREE.GreaterDepth, blending: THREE.AdditiveBlending, uniforms: uniforms() })
    ghostMat.uniforms.uFaint.value = 0.28
    materials.push(material, ghostMat)
    const mesh = new THREE.Mesh(geometry, material); mesh.renderOrder = 4; mesh.raycast = () => {}; group.add(mesh)
    const ghost = new THREE.Mesh(geometry, ghostMat); ghost.renderOrder = 3; ghost.raycast = () => {}; ghost.visible = false; group.add(ghost)
    const n = Math.min(80, Math.max(3, Math.ceil(length / Math.max(radius * 5, scale.dotSize * 4)))), u = new Float32Array(n)
    for (let k = 0; k < n; k++) u[k] = (k + Math.random() * 0.5) / n
    const dg = new THREE.BufferGeometry(); dg.setAttribute('position', new THREE.BufferAttribute(new Float32Array(n * 3), 3)); dg.setAttribute('color', new THREE.BufferAttribute(new Float32Array(n * 3), 3)); geometries.push(dg)
    const dm = new THREE.PointsMaterial({ map: dotTex, size: Math.min(radius * 1.7, radius + 0.6) + scale.dotSize * 0.45, sizeAttenuation: true, vertexColors: true, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending })
    materials.push(dm)
    const dots = new THREE.Points(dg, dm); dots.renderOrder = 5; dots.frustumCulled = false; dots.raycast = () => {}; group.add(dots)
    tubes.push({ inner, stage, system, boiler, path, length, mesh, ghost, dots, u, a, b, offset: Math.random() * 10 })
  }
  for (const pipe of pipes) {
    const stage = stageOfPipe(pipe.id); if (!stage) continue
    const r = Math.min(1.1, Math.max(pipe.radius * 0.75, scale.dotSize * 0.7))
    addTube(false, stage, xraySystem(kind, pipe.id, pipe.system), undefined, pipe.boiler, pipe.points, r)
  }
  for (const p of def.inner) addTube(true, p.stage, p.system, p.to, p.boiler, p.points, p.radius)

  /* ---- burning volumes (depth-tested: seen through the cutaway, the peep holes or not at all) ---- */
  type Spark = { sprite: any; age: number; life: number; v: any }
  const fires = def.fires.map(f => {
    const min = new THREE.Vector3(...f.min), max = new THREE.Vector3(...f.max), size = max.clone().sub(min), dir = new THREE.Vector3(...f.dir)
    const count = kind === 'hotwater' ? 26 : 110, pool: Spark[] = []
    for (let k = 0; k < count; k++) {
      const m = new THREE.SpriteMaterial({ map: f.colour === 'blue' ? blueTex : fireTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }); materials.push(m)
      const sprite = new THREE.Sprite(m); sprite.visible = false; sprite.renderOrder = 6; sprite.raycast = () => {}; group.add(sprite); pool.push({ sprite, age: 0, life: 1, v: new THREE.Vector3() })
    }
    return { ...f, min, size, dir, pool, spawn: 0, extent: Math.max(size.x, size.y, size.z) }
  })

  const systems = [...new Set(tubes.map(t => t.system).concat(def.fires.length ? [def.fires[0].colour === 'blue' ? 'blueflame' : 'fire'] : []))]
  let reveal = false, stage: string | null = null
  const pos = new THREE.Vector3(), col = new THREE.Color(), n = new THREE.Vector3()

  function applyReveal() {
    for (const cut of cuts) for (const m of cut.meshes) {
      m.mesh.material.clippingPlanes = reveal ? [cut.plane] : null
      m.mesh.material.clipShadows = reveal
      m.mesh.material.side = reveal ? THREE.DoubleSide : m.side   // the inner face of the cut wall shows
      m.mesh.material.needsUpdate = true
    }
    for (const g of glass) {
      const mat = g.mesh.material
      mat.transparent = reveal ? true : g.transparent; mat.opacity = reveal ? 0.22 : g.opacity; mat.depthWrite = reveal ? false : g.depthWrite
      mat.needsUpdate = true
    }
    for (const t of tubes) t.ghost.visible = reveal
  }
  return {
    stages: def.stages, labels: def.labels, systems, nodes: def.nodes,
    systemsOf(value) {
      const own = tubes.filter(t => t.stage === value).map(t => t.system)
      if (fires.some(f => f.stage === value)) own.push(def.fires[0].colour === 'blue' ? 'blueflame' : 'fire')
      return systems.filter(s => own.includes(s))
    },
    setReveal(value) { if (value === reveal) return; reveal = value; applyReveal() },
    setStage(value) { stage = value },
    stageBox(value) {
      const box = new THREE.Box3()
      // Frame a stage on the paths inside its equipment; long exported runs (pipe rack, gas main) would push the camera far out.
      const own = tubes.filter(t => !value || t.stage === value), inner = own.filter(t => t.inner)
      for (const t of value && inner.length ? inner : own) box.expandByObject(t.mesh)
      for (const f of fires) if (!value || f.stage === value) { box.expandByPoint(f.min); box.expandByPoint(f.min.clone().add(f.size)) }
      if (box.isEmpty()) return null
      return { centre: box.getCenter(new THREE.Vector3()), size: box.getSize(new THREE.Vector3()).length() }
    },
    step(dt, flowAt, level, camera) {
      // Each unit opens toward the viewer: plane through its centre, normal pointing horizontally away from the camera
      // (three.js discards the negative side, i.e. the half nearer the camera).
      if (reveal) for (const cut of cuts) {
        n.copy(cut.centre).sub(camera.position); n.y = 0
        if (n.lengthSq() < 1e-6) n.set(0, 0, 1)
        cut.plane.setFromNormalAndCoplanarPoint(n.normalize(), cut.centre)
      }
      let running = 0
      for (const t of tubes) {
        const gate = XGATE[t.system]
        const lit = t.boiler === null ? Math.max(0, ...[0, 1, 2, 3].map(level)) : level(t.boiler)
        const flow = gate === 'fire' ? (lit > 0.02 ? { speed: lit, inferred: false } : null) : flowAt(gate, t.boiler)
        const go = !!flow && flow.speed > 0
        const act = !stage || t.stage === stage ? 1 : 0.15
        for (const m of [t.mesh.material.uniforms, t.ghost.material.uniforms]) { m.uActive.value = act; m.run.value = go ? 1 : 0 }
        if (go) { running++; t.offset += dt * scale.dot * (0.7 + 0.9 * Math.min(flow!.speed, 1.5)) * (t.system === 'fire' || t.system === 'blueflame' ? 1.6 : 1) }
        t.mesh.material.uniforms.offset.value = t.offset; t.ghost.material.uniforms.offset.value = t.offset
        t.dots.visible = go && act > 0.5
        if (!t.dots.visible) continue
        const p = t.dots.geometry.attributes.position, c = t.dots.geometry.attributes.color
        const du = dt * scale.dot * (0.7 + 0.9 * Math.min(flow!.speed, 1.5)) / t.length
        for (let k = 0; k < t.u.length; k++) {
          t.u[k] = (t.u[k] + du) % 1; t.path.getPointAt(t.u[k], pos); p.setXYZ(k, pos.x, pos.y, pos.z)
          col.copy(t.a).lerp(t.b, t.u[k]).multiplyScalar(1.15); c.setXYZ(k, col.r, col.g, col.b)
        }
        p.needsUpdate = true; c.needsUpdate = true
        t.dots.material.opacity = flow!.inferred ? 0.75 : 1
      }
      for (const f of fires) {
        const l = Math.min(1.5, level(f.boiler)), act = !stage || f.stage === stage ? 1 : 0.35
        if (l > 0.02) {
          f.spawn += dt * f.pool.length * 1.1 * Math.min(1.2, 0.35 + l)
          while (f.spawn >= 1) {
            f.spawn -= 1
            const s = f.pool.find(x => !x.sprite.visible); if (!s) { f.spawn = 0; break }
            s.age = 0; s.life = 0.7 + Math.random() * 0.6; s.sprite.visible = true
            const start = f.min.clone().add(new THREE.Vector3(Math.random() * f.size.x, Math.random() * f.size.y, Math.random() * f.size.z))
            if (f.dir.y > 0) start.y = f.min.y + Math.random() * f.size.y * 0.35   // rising bed fire: start low
            if (f.dir.z < 0) start.z = f.min.z + f.size.z * (0.75 + Math.random() * 0.25)   // front-wall jet: start at the burner
            if (f.dir.y < 0) start.y = f.min.y + f.size.y * (0.7 + Math.random() * 0.3)   // down-fired premix: start at the burner face
            s.sprite.position.copy(start)
            const along = (f.dir.z ? f.size.z : f.size.y) * (0.7 + Math.random() * 0.5) / s.life
            s.v.copy(f.dir).multiplyScalar(along).add(new THREE.Vector3((Math.random() - 0.5), (Math.random() - 0.5), (Math.random() - 0.5)).multiplyScalar(f.extent * 0.15))
          }
        }
        for (const s of f.pool) {
          if (!s.sprite.visible) continue
          s.age += dt; const k = s.age / s.life
          if (k >= 1) { s.sprite.visible = false; continue }
          s.sprite.position.addScaledVector(s.v, dt)
          const size = f.extent * (kind === 'hotwater' ? 0.4 : 0.22) * (0.5 + 0.8 * Math.sin(Math.PI * k)) * (0.6 + 0.4 * l)
          s.sprite.scale.set(size, size, 1); s.sprite.material.opacity = (kind === 'hotwater' ? 0.8 : 0.5) * (1 - k) * act
        }
      }
      return running
    },
    dispose() {
      if (reveal) { reveal = false; applyReveal() }
      scene.remove(group)
      for (const g of geometries) g.dispose()
      for (const m of materials) m.dispose()
      for (const t of textures) t.dispose()
    },
  }
}
