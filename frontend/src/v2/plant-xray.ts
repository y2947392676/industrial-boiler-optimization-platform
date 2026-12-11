/**
 * Process view on the 3D plant (2026-12-09, user: "god view with a special ability — see how the gas flows step by step
 * through each treatment stage"; then: the see-through went too far). The plant stays solid; the process equipment is
 * opened by a cutaway and pipes turn to glass, as in industrial cutaway / ghosting views. Per scene: the process stages in order, which exported pipes belong to each
 * stage, and the paths *inside* equipment that the pipe export does not have (furnace, cyclones, drum, water walls,
 * precipitator, absorber, chimney, boiler coil...). Coordinates are scene metres (three.js axes, y up), read from the
 * node bounding boxes of the Blender scenes (tools/blender/build_*.py). All paths are schematic: they show where a
 * medium goes, not the real tube routing.
 */
import type { V3Kind } from './plant-v3'

export type XP = [number, number, number]
/** A path inside equipment. `to` makes the colour change along the path (water → steam, return → supply, flame → flue). */
export type XPath = { stage: string; system: string; to?: string; boiler: number | null; radius: number; points: XP[] }
/** A burning volume: sprites rise (or jet) inside the box while the boiler fires. */
export type XFire = { stage: string; boiler: number; min: XP; max: XP; dir: XP; colour: 'fire' | 'blue' }
export type XLabel = { key: string; stage: string; at: XP }
/** `cut`: equipment opened by a cutaway (the half facing the camera is removed); `glass`: nodes shown as glass besides the
 *  exported pipes (long or thin bodies that a vertical cut would chop badly). */
export type XScene = { stages: string[]; pipeStage: [RegExp, string][]; inner: XPath[]; fires: XFire[]; labels: XLabel[]; nodes: Record<string, string[]>; cut: string[]; glass: RegExp | null }

/** Display colours of the media in the X-ray view. */
export const XCOLOR: Record<string, number> = {
  coal: 0xd08a3c, solids: 0xc77a3a, air: 0x6fd6ff, gas: 0xffd84a, fire: 0xff6a14, blueflame: 0x4a90ff, flue: 0xc2b3a3,
  water: 0x2f7bff, mix: 0x9cc4ff, steam: 0xf4f7ff, supply: 0xff4f3a, return: 0x3d8bff, condensate: 0x9fd8ff,
}
/** Which flow (from the overview) drives a medium. `fire` follows the boiler's firing level. */
export const XGATE: Record<string, string> = {
  coal: 'coal', solids: 'coal', air: 'air', gas: 'gas', fire: 'fire', blueflame: 'fire', flue: 'flue', water: 'water',
  mix: 'water', steam: 'steam', supply: 'supply', return: 'return', condensate: 'flue',
}

const helix = (cx: number, cz: number, r: number, y0: number, y1: number, turns: number, n = 14): XP[] => {
  const out: XP[] = []
  for (let k = 0; k <= turns * n; k++) { const a = (k / n) * Math.PI * 2, y = y0 + (y1 - y0) * k / (turns * n); out.push([cx + r * Math.cos(a), y, cz + r * Math.sin(a)]) }
  return out
}
const zigzag = (x0: number, x1: number, ys: number[], z: number): XP[] => ys.flatMap((y, i) => i % 2 ? [[x1, y, z], [x0, y, z]] as XP[] : [[x0, y, z], [x1, y, z]] as XP[])

function coal(): XScene {
  const inner: XPath[] = []
  const add = (stage: string, system: string, radius: number, points: XP[], to?: string) => inner.push({ stage, system, to, boiler: 0, radius, points })
  // 1 fuel: conveyor gallery → tripper house → two bins → feeders (the chutes are exported pipes)
  add('fuel', 'coal', 0.5, [[-58.5, 4, 8], [-56, 4.4, 8], [-6.5, 30.2, 8], [3, 30.2, 8]])
  for (const x of [-3, 3]) add('fuel', 'coal', 0.45, [[x, 29.6, 8], [x, 15.4, 8], [x, 13.4, 7.2]])
  // 2 air: windbox → up through the distributor into the bed; secondary-air nozzles on the front wall
  add('air', 'air', 0.5, [[-3.2, 2.6, -4], [2.6, 2.6, -4]])
  for (const x of [-2.4, 0, 2.4]) add('air', 'air', 0.3, [[x, 2.8, -4], [x, 6.8, -4]])
  for (const x of [-3, -1, 1, 3]) add('air', 'air', 0.22, [[x, 11.5, 0.6], [x, 11.5, 0], [x, 10.6, -0.9]])
  // 3 combustion: hot gas rising through the furnace (flame colour turning into flue gas)
  for (const x of [-2.6, 0, 2.6]) add('burn', 'fire', 0.55, [[x, 7, -4], [x, 32.4, -4]], 'flue')
  // 4 cyclones: furnace exit → swirl down the cyclone → solids back through the loop seal; gas up the vortex finder
  for (const s of [-2.7, 2.7]) {
    add('cyclone', 'flue', 0.6, [[s, 32.4, -4], [s, 32.6, -8.6]])
    add('cyclone', 'flue', 0.3, helix(s, -10.2, 1.5, 31, 16, 3.5))
    add('cyclone', 'solids', 0.42, [[s, 15.6, -10.2], [s, 10.2, -10.2], [s * 0.85, 9.6, -7.6], [s * 0.7, 8.4, -5]])
    add('cyclone', 'flue', 0.45, [[s, 21, -10.2], [s, 33.5, -10.2]])
  }
  // 5 water: economizer coil in the back pass; drum; water walls rising (water turning into steam)
  add('water', 'water', 0.2, [[3.7, 9.6, -14], ...zigzag(3.2, -3.2, [10.6, 12.6, 14.6, 16.6, 18.6, 20.6, 22.6], -14.6), [-3.7, 24, -13]])
  add('water', 'water', 0.5, [[-4.6, 37, -2.2], [4.6, 37, -2.2]])
  for (const x of [-3.4, -1.2, 1.2, 3.4]) add('water', 'mix', 0.22, [[x, 5.2, -0.9], [x, 34, -0.9], [x * 0.7, 36.6, -1.8]], 'steam')
  for (const z of [-2.8, -5.6]) for (const x of [-4.2, 4.2]) add('water', 'mix', 0.22, [[x, 5.2, z], [x, 34, z], [x * 0.75, 36.6, -2]], 'steam')
  // 6 steam: drum → superheater coil at the top of the back pass → desuperheater (main steam line is exported)
  add('steam', 'steam', 0.24, [[2, 37.6, -2.2], [3, 36.8, -8], [3, 34.2, -13.6], ...zigzag(3, -3, [33, 31.6, 30.2, 28.8], -16.6), [5.6, 28.8, -16.6], [6.3, 33, -15.6], [3, 33, -15.5]])
  // 7 flue: down the back pass → precipitator → ID fans (exported) → absorber → chimney
  add('flue', 'flue', 0.85, [[0, 33.2, -13.6], [0, 32, -15.4], [0, 5, -15.4], [0, 4.2, -18.2]])
  add('flue', 'flue', 1.0, [[0, 13, -26], [0, 13.5, -32.5], [0, 14, -39]])
  add('flue', 'flue', 1.2, [[14, 6, -45.8], [17.5, 7, -46.5], [17.5, 31.5, -46.5], [17.5, 32, -46]])
  add('flue', 'flue', 1.25, [[4, 34, -58], [0, 34, -58], [0, 89, -58]])
  return {
    stages: ['fuel', 'air', 'burn', 'cyclone', 'water', 'steam', 'flue'],
    pipeStage: [[/coal-bunker_chute/, 'fuel'], [/primary-fan|secondary-fan/, 'air'], [/Cyclone__toBackpass/, 'cyclone'],
      [/downcomer|FeedwaterInlet/, 'water'], [/SteamOutlet/, 'steam'], [/precipitator|induced-fan|fgd/, 'flue']],
    inner,
    fires: [{ stage: 'burn', boiler: 0, min: [-3.8, 6.4, -6.8], max: [3.8, 16, -1.2], dir: [0, 1, 0], colour: 'fire' }],
    labels: [
      { key: 'conveyor', stage: 'fuel', at: [-34, 21, 8] }, { key: 'bunker', stage: 'fuel', at: [0, 32.4, 8] },
      { key: 'pfan', stage: 'air', at: [-11.5, 5.4, -15] }, { key: 'sfan', stage: 'air', at: [11.8, 5.2, -15] },
      { key: 'furnace', stage: 'burn', at: [0, 22, -0.6] }, { key: 'cyclone', stage: 'cyclone', at: [5.4, 26, -10.2] },
      { key: 'drum', stage: 'water', at: [0, 39.2, -2.2] }, { key: 'feed', stage: 'water', at: [40, 10.6, -11] },
      { key: 'backpass', stage: 'steam', at: [0, 35, -16] }, { key: 'steamOut', stage: 'steam', at: [40, 12.8, -9.6] },
      { key: 'esp', stage: 'flue', at: [0, 22.6, -31.5] }, { key: 'idfan', stage: 'flue', at: [0, 8, -46] },
      { key: 'fgd', stage: 'flue', at: [14, 36.4, -50] }, { key: 'chimney', stage: 'flue', at: [0, 92, -58] }],
    nodes: {
      fuel: ['conveyor', 'coal-bunker'], air: ['primary-fan-0', 'secondary-fan-0', 'boiler-0__Windbox'], burn: ['boiler-0__Furnace'],
      cyclone: ['boiler-0__Cyclone'], water: ['boiler-0__UpperDrum', 'boiler-0__FeedwaterInlet'], steam: ['boiler-0__SteamOutlet', 'boiler-0__Desuperheater'],
      flue: ['boiler-0__BackPass', 'precipitator', 'induced-fan-0', 'fgd', 'chimney'],
    },
    cut: ['boiler-0__Furnace', 'boiler-0__Cyclone', 'boiler-0__BackPass', 'boiler-0__UpperDrum', 'boiler-0__Windbox', 'boiler-0__Desuperheater', 'precipitator', 'fgd', 'chimney', 'coal-bunker'],
    glass: /^conveyor__(gallery|transfer)/,
  }
}

function refinery(): XScene {
  const inner: XPath[] = []
  const add = (stage: string, system: string, radius: number, points: XP[], to?: string) => inner.push({ stage, system, to, boiler: 0, radius, points })
  for (const y of [3.6, 6.4]) add('air', 'air', 0.3, [[3, 5, 7.8], [1.2, 5, 8.6], [0, y, 8.6], [0, y, 7.4]])
  for (const y of [3.6, 6.4]) add('burn', 'fire', 0.5, [[0, y, 7.2], [0, y, -3.6]], 'flue')
  add('feed', 'water', 0.22, [[-14, 14.6, 0.5], [-9, 14.6, 0.5], [-10.8, 9, 2.4], [-10.8, 1.5, 3]])
  add('feed', 'water', 0.14, [[-2.3, 12, -5.4], ...zigzag(-2, 2, [14.8, 14, 13.2, 12.4], -5.4), [2.3, 12, -5.4]])
  add('water', 'water', 0.16, [[1.2, 10.2, -6.6], [1.2, 0.5, -6.9], [-3, 0.5, -6.9]])
  add('water', 'water', 0.16, [[1.2, 0.5, -6.9], [3, 0.5, -6.9]])
  for (const z of [-5, -1.5, 2, 5.5]) for (const x of [-3, 3]) add('water', 'mix', 0.13, [[x, 0.6, z], [x, 9.4, z], [1.2, 10.4, z]], 'steam')
  add('steam', 'steam', 0.16, [[1.2, 10.9, 5.6], [1.2, 11.2, -2]])
  add('flue', 'flue', 0.7, [[0, 5, -3.6], [0, 5, -6.4], [0, 9.8, -5.6], [0, 15.4, -5.4]])
  add('flue', 'flue', 0.8, [[0, 16.6, -14.5], [0, 45.6, -14.5]])
  return {
    stages: ['gas', 'air', 'burn', 'feed', 'water', 'steam', 'flue'],
    pipeStage: [[/FuelInlet/, 'gas'], [/forced-fan/, 'air'], [/FeedwaterInlet/, 'feed'], [/SteamOutlet/, 'steam'], [/stack/, 'flue']],
    inner,
    fires: [{ stage: 'burn', boiler: 0, min: [-1.6, 2.4, -3.6], max: [1.6, 7.6, 6.8], dir: [0, 0, -1], colour: 'fire' }],
    labels: [
      { key: 'gasMain', stage: 'gas', at: [-24, 8, -12] }, { key: 'burner', stage: 'gas', at: [-1, 9.2, 10] }, { key: 'fan', stage: 'air', at: [9.5, 8, 13] },
      { key: 'deaerator', stage: 'feed', at: [-11.8, 18, 0.5] }, { key: 'pumps', stage: 'feed', at: [-10.8, 3.8, 5] }, { key: 'eco', stage: 'flue', at: [0, 16.4, -3.4] },
      { key: 'drum', stage: 'water', at: [1.2, 12.4, 4.5] }, { key: 'rack', stage: 'steam', at: [34, 11.4, -21] }, { key: 'stack', stage: 'flue', at: [0, 47.5, -14.5] }],
    nodes: {
      gas: ['boiler-0__FuelInlet', 'boiler-0__Burner'], air: ['forced-fan-0', 'boiler-0__Burner'], burn: ['boiler-0__Furnace'],
      feed: ['deaerator', 'feed-pumps', 'boiler-0__FeedwaterInlet', 'boiler-0__Economizer'], water: ['boiler-0__UpperDrum', 'boiler-0__Furnace'],
      steam: ['boiler-0__SteamOutlet', 'boiler-0__UpperDrum'], flue: ['boiler-0__Economizer', 'stack'],
    },
    cut: ['boiler-0__Furnace', 'boiler-0__Burner', 'boiler-0__Economizer', 'boiler-0__UpperDrum', 'deaerator', 'stack'],
    glass: null,
  }
}

function hotwater(): XScene {
  const inner: XPath[] = [], fires: XFire[] = []
  for (const b of [0, 1]) {
    const d = 1.4 * b, add = (stage: string, system: string, radius: number, points: XP[], to?: string) => inner.push({ stage, system, to, boiler: b, radius, points: points.map(p => [p[0] + d, p[1], p[2]] as XP) })
    add('gas', 'gas', 0.035, [[-6.4, 1.6, -3.2], [-6.4, 1.62, -2.7], [-6.22, 1.62, -2.5]])
    add('air', 'air', 0.045, [[-6, 1.9, -2.8], [-6, 1.66, -2.7], [-6.18, 1.64, -2.5]])
    add('burn', 'blueflame', 0.07, [[-6.2, 1.52, -2.4], [-6.2, 0.62, -2.4]], 'flue')
    add('heat', 'return', 0.04, [[-6, 0.5, -3.3], [-6.05, 0.5, -2.72], ...helix(-6.2, -2.4, 0.3, 0.55, 1.36, 4, 12), [-6.05, 1.4, -2.72], [-6, 1.4, -3.3]], 'supply')
    add('vent', 'flue', 0.05, [[-6.2, 0.5, -2.4], [-6.4, 0.42, -2.82], [-6.4, 1.9, -2.8]])
    add('vent', 'condensate', 0.03, [[-6.3, 0.34, -2.9], [-6.5, 0.16, -3.25], [-7.05, 0.1, -3.35]])
    fires.push({ stage: 'burn', boiler: b, min: [-6.42 + d, 0.8, -2.62], max: [-5.98 + d, 1.5, -2.18], dir: [0, -1, 0], colour: 'blue' })
  }
  const add = (stage: string, system: string, radius: number, points: XP[]) => inner.push({ stage, system, boiler: null, radius, points })
  add('loop', 'supply', 0.1, [[-1.6, 2.6, -6.4], [-1.25, 2.75, -6.35], [-0.8, 2.9, -6.4]])
  add('loop', 'return', 0.1, [[-0.8, 1.5, -6.4], [-1.25, 1.35, -6.35], [-1.6, 1.2, -6.4]])
  add('zones', 'supply', 0.13, [[7.4, 2.9, -6.6], [7.4, 4, -8.6], [7.4, 4, -10.4], [3.4, 4, -10.4]])
  add('zones', 'supply', 0.13, [[7.4, 4, -10.4], [13, 4, -10.4]])
  add('zones', 'return', 0.13, [[13.1, 1.9, -11.3], [1.8, 1.6, -11.3]])
  return {
    stages: ['gas', 'air', 'burn', 'heat', 'vent', 'loop', 'zones'],
    pipeStage: [[/^gas-/, 'gas'], [/^air-/, 'air'], [/^flue-/, 'vent'], [/branch|header-run/, 'loop'], [/system-pumps|manifolds/, 'zones']],
    inner, fires,
    labels: [
      { key: 'gasTrain', stage: 'gas', at: [9, 4.9, -5.2] }, { key: 'vent', stage: 'vent', at: [-5.7, 12.5, -2.8] },
      { key: 'separator', stage: 'loop', at: [-1.25, 4.2, -6.35] }, { key: 'sysPumps', stage: 'zones', at: [3.3, 3.9, -8.2] },
      { key: 'manifolds', stage: 'zones', at: [8, 5, -10.8] }, { key: 'zonesOut', stage: 'zones', at: [8.2, 9.2, -11.8] }, { key: 'expansion', stage: 'zones', at: [15.5, 3.6, -10.3] }],
    nodes: {
      gas: ['gas-train', 'boiler-0__GasInlet', 'boiler-1__GasInlet'], air: ['boiler-0__AirInlet', 'boiler-1__AirInlet'], burn: ['boiler-0__Burner', 'boiler-1__Burner'],
      heat: ['boiler-0__Cabinet', 'boiler-1__Cabinet'], vent: ['flue-0', 'flue-1', 'boiler-0__Condensate', 'boiler-1__Condensate'],
      loop: ['supply-header', 'return-header', 'hydraulic-separator'], zones: ['system-pumps', 'manifolds'],
    },
    cut: ['boiler-0__Cabinet', 'boiler-1__Cabinet', 'boiler-0__Front', 'boiler-1__Front', 'boiler-0__Burner', 'boiler-1__Burner', 'hydraulic-separator'],
    glass: /^(supply-header|return-header|flue-\d)$/,
  }
}

/** Pipes of the export whose medium the X-ray view shows differently (hot-water hall: primary and zone loops). */
export function xraySystem(kind: V3Kind, id: string, system: string) {
  if (kind !== 'hotwater') return system
  if (system === 'primary') return /returnmain/.test(id) ? 'return' : 'supply'
  if (system === 'zone') return /zoneR/.test(id) ? 'return' : 'supply'
  return system
}
const SCENES: Record<V3Kind, () => XScene> = { coal, refinery, hotwater }
export const xrayScene = (kind: V3Kind) => SCENES[kind]()
