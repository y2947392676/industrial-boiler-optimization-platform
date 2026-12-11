/**
 * Per-source plant scenes (preview, 2026-12-03): each data source gets the plant it actually describes.
 *   coal      Zhejiang coal-fired high-pressure boiler island      tools/blender/build_coal.py
 *   refinery  TUPRAS refinery steam boiler island                  tools/blender/build_refinery.py
 *   hotwater  building 305 hall with two Raypak hot-water boilers  tools/blender/build_hotwater_hall.py
 * On by default since 2026-12-03 (user: "设为默认"). ?plant3d=old switches back to the DKVR scene in this browser
 * (localStorage 'boiler-plant3d' = 'old'); ?plant3d=v3 clears that.
 */
import type { Target } from './plant-binding'

export type V3Kind = 'coal' | 'refinery' | 'hotwater'
export type V3Pipe = { id: string; system: string; radius: number; boiler: number | null; points: number[][] }
type View = { position: number[]; target: number[] }
export type V3Anchors = {
  kind: V3Kind; note: string; camera: View & { fov: number }
  boilers: { unit: string; centre: number[]; anchors: Record<string, number[]> }[]
  equipment: Record<string, number[]>
  tour: (View & { title: string; nodes?: string[] })[]
  effects: {
    peep?: { node: string; boiler: number }[]; displays?: { node: string; boiler: number }[]
    plumes?: { anchor: string; boiler: number; scale: number; colour: string }[]
    fans?: { node: string; axis: number[]; system: string; boiler: number }[]; flare?: { anchor: string }[]
  }
}

const SCENES = import.meta.glob('./assets/plant-v3/*/plant-scene.glb', { query: '?url', import: 'default', eager: true }) as Record<string, string>
const PIPES = import.meta.glob('./assets/plant-v3/*/pipes.json', { import: 'default' }) as Record<string, () => Promise<{ pipes: V3Pipe[] }>>
const ANCHORS = import.meta.glob('./assets/plant-v3/*/anchors.json', { import: 'default' }) as Record<string, () => Promise<V3Anchors>>

export function previewEnabled(): boolean {
  try {
    const query = new URLSearchParams(location.search).get('plant3d') ?? new URLSearchParams(location.hash.split('?')[1] ?? '').get('plant3d')
    if (query === 'old') localStorage.setItem('boiler-plant3d', 'old')
    if (query === 'v3') localStorage.removeItem('boiler-plant3d')
    return query === 'v3' || (query !== 'old' && localStorage.getItem('boiler-plant3d') !== 'old')
  } catch { return true }
}

type Asset = { key: string; name: string; kind: string }
const boilerAssets = (assets: Asset[]) => assets.filter(a => /boiler|котел|котёл|锅炉/i.test(a.kind + ' ' + a.name))
/** Scene for a source from its boiler assets; null keeps the existing DKVR scene (simulated or unknown sources). */
export function v3Kind(assets: Asset[]): V3Kind | null {
  const boilers = boilerAssets(assets)
  if (!boilers.length) return null
  if (boilers.every(a => /hot_?water|hydronic|热水/i.test(a.kind + ' ' + a.name))) return 'hotwater'
  if (boilers.some(a => /coal|燃煤/i.test(a.kind + ' ' + a.name))) return 'coal'
  if (boilers.some(a => /steam_boiler|tupras|蒸汽/i.test(a.kind + ' ' + a.name))) return 'refinery'
  return null
}
export const v3SceneUrl = (kind: V3Kind) => SCENES[`./assets/plant-v3/${kind}/plant-scene.glb`]
export async function v3Pipes(kind: V3Kind) { const load = PIPES[`./assets/plant-v3/${kind}/pipes.json`]; return load ? (await load()).pipes : [] }
export async function v3Anchors(kind: V3Kind) { const load = ANCHORS[`./assets/plant-v3/${kind}/anchors.json`]; return load ? await load() : null }
export const v3Available = (kind: V3Kind | null) => !!kind && !!SCENES[`./assets/plant-v3/${kind}/plant-scene.glb`]

/* Point -> 3D node rules per scene. `node` is a boiler part (boiler-<i>__<part>) unless `equipment` names a node id. */
type Rule = { test: RegExp; part: string; equipment?: string; approx?: boolean }
const RULES: Record<V3Kind, Rule[]> = {
  coal: [
    { test: /desuperheat|attemperat|减温/i, part: 'Desuperheater' },
    { test: /drum|汽包/i, part: 'UpperDrum' },
    { test: /oxygen|\bo2\b|氧量|economi|省煤/i, part: 'BackPass' },
    { test: /primary_air|一次风/i, part: 'PrimaryAirFan', equipment: 'primary-fan-{i}' },
    { test: /secondary_air|二次风|air_flow|送风/i, part: 'SecondaryAirFan', equipment: 'secondary-fan-{i}' },
    { test: /induced|draft|引风|炉膛负压/i, part: 'InducedFan', equipment: 'induced-fan-0' },
    { test: /flue|exhaust|排烟|烟气/i, part: 'BackPass' },
    { test: /feed_?water|给水/i, part: 'FeedwaterInlet' },
    { test: /fuel|coal|给煤|燃料/i, part: 'CoalBunker', equipment: 'coal-bunker' },
    { test: /bed|furnace|炉膛|床温/i, part: 'Furnace' },
    { test: /steam|蒸汽/i, part: 'SteamOutlet' },
    { test: /pressure|压力/i, part: 'UpperDrum', approx: true },
    { test: /temp|温度/i, part: 'SteamOutlet', approx: true },
  ],
  refinery: [
    { test: /feed_?water|给水/i, part: 'FeedwaterInlet' },
    { test: /drum|汽包/i, part: 'UpperDrum' },
    { test: /oxygen|\bo2\b|氧量|flue|stack|排烟|烟气|economi|省煤/i, part: 'Economizer' },
    { test: /air|forced|送风/i, part: 'ForcedFan', equipment: 'forced-fan-{i}' },
    { test: /fuel|gas|oil|燃料|燃气/i, part: 'FuelInlet' },
    { test: /burner|flame|fir(e|ing)|燃烧/i, part: 'Burner' },
    { test: /steam|蒸汽/i, part: 'SteamOutlet' },
    { test: /pressure|压力/i, part: 'UpperDrum', approx: true },
    { test: /temp|温度/i, part: 'SteamOutlet', approx: true },
  ],
  hotwater: [
    { test: /flue|exhaust|stack|排烟|烟气/i, part: 'FlueOutlet' },
    { test: /burner|flame|fir(e|ing)_?\d*_?rate|燃烧器|燃烧率|火焰/i, part: 'Burner' },
    { test: /outlet|supply|sup\d|出水|供水/i, part: 'SupplyOutlet' },
    { test: /inlet|return|ret\d|进水|回水/i, part: 'ReturnInlet' },
    { test: /fuel|gas|燃料|燃气/i, part: 'GasInlet' },
    { test: /condensate|冷凝/i, part: 'Condensate' },
    { test: /relief|safety|安全阀|泄压/i, part: 'ReliefValve' },
    { test: /pressure|压力/i, part: 'SupplyOutlet', approx: true },
    { test: /temp|温度/i, part: 'SupplyOutlet', approx: true },
  ],
}
/* Manifest bindings written for the DKVR model, translated per scene (the imported data stays unchanged). */
const ALIAS: Record<V3Kind, Record<string, string>> = {
  coal: { ForcedFan: 'PrimaryAirFan', Economizer: 'BackPass', FlueOutlet: 'BackPass', Burner: 'Furnace' },
  refinery: { FlueOutlet: 'Economizer' },
  hotwater: { SteamOutlet: 'SupplyOutlet', FeedwaterInlet: 'ReturnInlet', FuelInlet: 'GasInlet', UpperDrum: 'SupplyOutlet', SafetyValves: 'ReliefValve' },
}
const EQUIPMENT_PART: Record<string, string> = { PrimaryAirFan: 'primary-fan-{i}', SecondaryAirFan: 'secondary-fan-{i}', InducedFan: 'induced-fan-0', ForcedFan: 'forced-fan-{i}', CoalBunker: 'coal-bunker' }

export function v3Target(kind: V3Kind, assetKey: string, point: { key: string; name?: string }, boilers: Map<string, number>, overrides: Record<string, string> = {}): Target | null {
  const index = boilers.get(assetKey)
  if (index === undefined) return null
  const unit = `boiler-${index}`
  let part: string | undefined, approx = false
  if (overrides[point.key]) part = ALIAS[kind][overrides[point.key]] ?? overrides[point.key]
  else {
    const rule = RULES[kind].find(r => r.test.test(point.key + ' ' + (point.name ?? '')))
    if (rule) { part = rule.part; approx = !!rule.approx }
  }
  if (!part) return { unit, node: unit, part: '', approx: true }
  const equipment = EQUIPMENT_PART[part]
  return { unit, node: equipment ? equipment.replace('{i}', String(index)) : `${unit}__${part}`, part, approx }
}
/** Node for a click: equipment nodes are addressed by their own id, boiler parts as boiler-<i>__<part>. */
export function v3NodeOf(unit: string, part: string, node?: string) {
  if (node) return node
  return part ? `${unit}__${part}` : unit
}
