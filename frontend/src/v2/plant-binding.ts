/**
 * Where a measurement point lives in the 3D plant (plant-scene.glb from tools/blender/build_plant.py).
 *
 * Boilers: the source's boiler assets are bound to boiler-0, boiler-1, ... in their configured order.
 * Points: a source can state the part explicitly in metadata.plant_binding = { "<point key>": "<part or equipment group>" };
 * otherwise the rules below match the point key and name. A match marked `approx` means the model has no separate
 * part for it (e.g. the DKVR model has no desuperheater), so the nearest part is highlighted and the label says so.
 */
export type Asset = { key: string; name: string; kind: string }
export type PointRef = { key: string; name?: string }
export type Target = { unit: string; node: string; part: string; approx: boolean }

/** Boiler parts present as named nodes in boiler.glb. */
export const BOILER_PARTS = ['UpperDrum', 'LowerDrum', 'SteamOutlet', 'SafetyValves', 'Burner', 'FuelInlet', 'FeedwaterInlet',
  'FlueOutlet', 'ConvectionBank', 'WaterWallsLeft', 'WaterWallsRight', 'Refractory', 'Blowdown', 'Instruments'] as const
/** Per-boiler auxiliary equipment in the layout (node id = '<prefix>-<boiler index>'). */
export const BOILER_EQUIPMENT: Record<string, string> = { Economizer: 'economizer', ForcedFan: 'forced-fan', InducedFan: 'induced-fan' }

const RULES: { test: RegExp; part: string; approx?: boolean }[] = [
  { test: /desuperheat|attemperat|减温/i, part: 'SteamOutlet', approx: true },
  { test: /drum|汽包/i, part: 'UpperDrum' },
  { test: /oxygen|\bo2\b|氧量|economi|省煤/i, part: 'Economizer' },
  { test: /primary_air|secondary_air|air_flow|forced|一次风|二次风|送风/i, part: 'ForcedFan' },
  { test: /induced|draft|引风|furnace_pressure|炉膛负压/i, part: 'InducedFan' },
  { test: /flue|exhaust|排烟|烟气/i, part: 'FlueOutlet' },
  { test: /feed_?water|给水/i, part: 'FeedwaterInlet' },
  { test: /fuel|gas_flow|coal|燃料|燃气|给煤/i, part: 'FuelInlet' },
  { test: /burner|flame|fir(e|ing)_?\d*_?rate|燃烧器|燃烧率|火焰/i, part: 'Burner' },
  { test: /steam|蒸汽/i, part: 'SteamOutlet' },
  { test: /safety|安全阀/i, part: 'SafetyValves' },
  { test: /blowdown|排污/i, part: 'Blowdown' },
  { test: /pressure|压力/i, part: 'UpperDrum', approx: true },
  { test: /temp|温度/i, part: 'SteamOutlet', approx: true },
]

export const isBoiler = (asset: Asset) => /boiler|котел|котёл|锅炉/i.test(asset.kind + ' ' + asset.name)

/** Layout boiler index of each bound asset key. */
export function boilerIndex(assets: Asset[]): Map<string, number> {
  return new Map(assets.filter(isBoiler).map((asset, index) => [asset.key, index]))
}

export function partOf(point: PointRef, overrides: Record<string, string> = {}): { part: string; approx: boolean } | null {
  if (overrides[point.key]) return { part: overrides[point.key], approx: false }
  const text = point.key + ' ' + (point.name ?? '')
  const rule = RULES.find(r => r.test.test(text))
  return rule ? { part: rule.part, approx: !!rule.approx } : null
}

/** 3D node for a point on an asset; null when the asset is not a bound boiler. Unmatched points fall back to the whole boiler. */
export function targetOf(assetKey: string, point: PointRef, boilers: Map<string, number>, overrides: Record<string, string> = {}): Target | null {
  const index = boilers.get(assetKey)
  if (index === undefined) return null
  const unit = `boiler-${index}`, match = partOf(point, overrides)
  if (!match) return { unit, node: unit, part: '', approx: true }
  const prefix = BOILER_EQUIPMENT[match.part]
  return { unit, node: prefix ? `${prefix}-${index}` : `${unit}__${match.part}`, part: match.part, approx: match.approx }
}

/** Overview headline readings: the first point of each role, in this order. */
export const KPI_ROLES: { role: string; test: RegExp }[] = [
  { role: 'steamFlow', test: /steam_flow|主蒸汽流量|steam.*flow/i },
  { role: 'steamPressure', test: /steam_pressure|蒸汽压力|header_pressure/i },
  { role: 'steamTemperature', test: /steam_temp|蒸汽温度/i },
  { role: 'drumPressure', test: /drum_pressure|汽包压力/i },
  { role: 'oxygen', test: /oxygen|氧量/i },
]
