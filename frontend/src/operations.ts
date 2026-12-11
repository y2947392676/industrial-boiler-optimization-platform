/**
 * Read-only facts derived from an experiment, never a live equipment connection.
 * Backend references: api/engine.py (rows, units, nominal capacities) and
 * api/plant.py (supply is generation; delivered is actual header outflow).
 */
export interface OperationBoiler {
  id: string
  name: string
  load: number | null
  control: number | null
  steam: number | null
  fuel: number | null
  efficiency: number | null
  pressure: number | null
  available: number | null
  stored_heat_mj: number | null
  capacity: number | null
  nominalCapacity: number | null
}

export interface OperationFrame {
  minute: number | null
  pressure: number | null
  fuel: number | null
  efficiency: number | null
  demand: number | null
  supply: number | null
  delivered: number | null
  unserved: number | null
  status: string | null
  events: string[]
  boilers: OperationBoiler[]
}

export interface OperationPoint {
  id: string
  labelKey: string
  value: number | null
  unit: string
  source: 'simulation'
  quality: 'computed' | 'unavailable'
  minute: number | null
}

export interface OperationEventSpan {
  key: string
  /** Inclusive frame indices, not elapsed minutes. */
  start: number
  end: number
  startMinute: number | null
  endMinute: number | null
  active: boolean
}

export interface Operations {
  current: OperationFrame
  /** -1 means no frame exists. Otherwise a clamped integer array index. */
  currentFrame: number
  boilers: OperationBoiler[]
  pressureBounds: [number, number] | null
  pressureUnit: string
  delivered: number | null
  production: number | null
  demand: number | null
  shortfall: number | null
  nominalCapacity: number | null
  /** Nominal capacity minus demand; NOT derated, transient or delivered reserve. */
  capacityMargin: number | null
  activeEvents: string[]
  /** Full-record event spans, including frames after the selected frame. */
  eventSpans: OperationEventSpan[]
  points: OperationPoint[]
}

type JsonObject = Record<string, unknown>
const object = (value: unknown): JsonObject =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? value as JsonObject : {}
const array = (value: unknown): unknown[] => Array.isArray(value) ? value : []
const finite = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null
const text = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() ? value.trim() : null
const positive = (value: unknown): number | null => {
  const result = finite(value)
  return result !== null && result > 0 ? result : null
}
const events = (row: JsonObject): string[] =>
  [...new Set(array(row.events).map(text).filter((event): event is string => event !== null))]

function pressureUnitFor(metadata: JsonObject): string {
  const declared = text(object(metadata.units).pressure)
  const basis = text(metadata.pressure_basis)?.toLowerCase()
  // The legacy experiment schema used bar without declaring absolute/gauge.
  // Delivered being present does not establish the pressure basis.
  if (declared && !/^bar(?:\b|\()/i.test(declared)) return declared
  if (basis === 'absolute' || /^(bar absolute|bar\(a\))$/i.test(declared ?? '')) return 'bar(a)'
  if (basis === 'gauge' || /^(bar gauge|bar\(g\))$/i.test(declared ?? '')) return 'bar(g)'
  return declared ?? 'bar'
}

function pressureBoundsFor(metadata: JsonObject, unit: string): [number, number] | null {
  // pressure_bounds_bar cannot be compared to an unrelated declared unit.
  if (!/^bar(?:\b|\()/i.test(unit)) return null
  const bounds = array(metadata.pressure_bounds_bar)
  const low = finite(bounds[0]), high = finite(bounds[1])
  return bounds.length === 2 && low !== null && high !== null && low < high ? [low, high] : null
}

function boilerStates(row: JsonObject, definitions: JsonObject[]): OperationBoiler[] {
  const rows = array(row.boilers).map(object)
  const byId = new Map<string, JsonObject | null>()
  for (const definition of definitions) {
    const id = text(definition.id)
    // Duplicate identity makes the whole definition ambiguous, even when the
    // capacities happen to match. Keep it unknown instead of choosing a winner.
    if (id) byId.set(id, byId.has(id) ? null : definition)
  }
  // Keep the experiment frame order; never align a reordered named device by index.
  const entries: JsonObject[] = rows.length ? rows : definitions.map(definition => ({ id: definition.id, name: definition.name }))
  return entries.map((state, index) => {
    const id = text(state.id) ?? `boiler-${index + 1}`
    const definition = byId.get(id) ?? {}
    const capacity = positive(definition.capacity)
    return {
      id, name: text(state.name) ?? text(definition.name) ?? id,
      load: finite(state.load), control: finite(state.control), steam: finite(state.steam),
      fuel: finite(state.fuel), efficiency: finite(state.efficiency), pressure: finite(state.pressure),
      // Backend available is a derating fraction (including 0.5), not a boolean.
      // Boolean legacy flags cannot be coerced into a numerical capacity claim.
      available: finite(state.available), stored_heat_mj: finite(state.stored_heat_mj),
      capacity, nominalCapacity: capacity,
    }
  })
}

function nominalTotal(definitions: JsonObject[], boilers: OperationBoiler[]): number | null {
  if (!definitions.length) return null
  const ids = definitions.map(definition => text(definition.id))
  const capacities = definitions.map(definition => positive(definition.capacity))
  // A partial or ambiguous metadata set must not masquerade as a station total.
  if (ids.some(id => id === null) || new Set(ids).size !== ids.length || capacities.some(value => value === null)) return null
  if (boilers.some(boiler => !ids.includes(boiler.id))) return null
  return finite(capacities.reduce<number>((sum, value) => sum + (value ?? 0), 0))
}

function spansFor(rows: JsonObject[], selected: number): OperationEventSpan[] {
  const spans: OperationEventSpan[] = []
  const open = new Map<string, OperationEventSpan>()
  rows.forEach((row, index) => {
    const keys = new Set(events(row))
    for (const key of open.keys()) if (!keys.has(key)) open.delete(key)
    for (const key of keys) {
      const previous = open.get(key)
      if (previous) {
        previous.end = index
        previous.endMinute = finite(row.minute)
      } else {
        const span = { key, start: index, end: index, startMinute: finite(row.minute), endMinute: finite(row.minute), active: false }
        spans.push(span)
        open.set(key, span)
      }
    }
  })
  return spans.map(span => ({ ...span, active: selected >= span.start && selected <= span.end }))
}

/** Pure derivation; accepts malformed/legacy JSON without inventing measurements. */
export function buildOperations(simulation: unknown, frame: unknown = 0): Operations {
  const experiment = object(simulation)
  // Keep invalid entries as unavailable frames, preserving replay indices and gaps.
  const rows = array(experiment.timesteps).map(object)
  const requested = finite(frame) ?? 0
  const currentFrame = rows.length ? Math.max(0, Math.min(rows.length - 1, Math.floor(requested))) : -1
  const row = rows[currentFrame] ?? {}
  const metadata = object(experiment.metadata)
  const definitions = array(experiment.boilers).map(object)
  const boilers = boilerStates(row, definitions)
  const pressureUnit = pressureUnitFor(metadata)
  const demand = finite(row.demand), delivered = finite(row.delivered), production = finite(row.supply)
  // Only actual delivery supports an arithmetic shortfall; legacy supply is generation.
  // If unserved is explicitly present but invalid, keep that invalid fact unavailable.
  const shortfall = Object.prototype.hasOwnProperty.call(row, 'unserved')
    ? finite(row.unserved)
    : demand !== null && delivered !== null ? finite(Math.max(0, demand - delivered)) : null
  const nominalCapacity = nominalTotal(definitions, boilers)
  const capacityMargin = nominalCapacity !== null && demand !== null ? finite(nominalCapacity - demand) : null
  const activeEvents = events(row)
  const current: OperationFrame = {
    minute: finite(row.minute), pressure: finite(row.pressure), fuel: finite(row.fuel), efficiency: finite(row.efficiency),
    demand, supply: production, delivered, unserved: shortfall,
    status: text(row.status), events: activeEvents, boilers,
  }
  const points: OperationPoint[] = []
  const point = (id: string, labelKey: string, value: number | null, unit: string) => {
    const safe = finite(value)
    points.push({ id, labelKey, value: safe, unit, source: 'simulation', quality: safe === null ? 'unavailable' : 'computed', minute: current.minute })
  }
  point('plant.pressure', 'pressure', current.pressure, pressureUnit)
  point('plant.delivered', 'delivered', delivered, 't/h')
  point('plant.production', 'production', production, 't/h')
  point('plant.demand', 'demand', demand, 't/h')
  point('plant.shortfall', 'shortfall', shortfall, 't/h')
  point('plant.fuel', 'fuel', current.fuel, 'kg/h')
  point('plant.nominal_capacity', 'nominal_capacity', nominalCapacity, 't/h')
  point('plant.nominal_capacity_margin', 'nominal_capacity_margin', capacityMargin, 't/h')
  for (const boiler of boilers) {
    point(`${boiler.id}.load`, 'boiler_load', boiler.load === null ? null : boiler.load * 100, '%')
    point(`${boiler.id}.production`, 'boiler_production', boiler.steam, 't/h')
    point(`${boiler.id}.fuel`, 'boiler_fuel', boiler.fuel, 'kg/h')
    // plant.py has no drum-level/boiler-temperature dynamics. Its constant header
    // temperature parameter is a model assumption, not a generated boiler sensor.
    point(`${boiler.id}.water_level`, 'boiler_water_level', null, '%')
    point(`${boiler.id}.temperature`, 'boiler_temperature', null, '°C')
  }
  return {
    current, currentFrame, boilers, pressureBounds: pressureBoundsFor(metadata, pressureUnit), pressureUnit,
    delivered, production, demand, shortfall, nominalCapacity, capacityMargin,
    activeEvents, eventSpans: spansFor(rows, currentFrame), points,
  }
}
