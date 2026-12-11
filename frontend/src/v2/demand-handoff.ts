// Hand-off from the steam demand forecast to the unit-commitment planner on the same page (2026-11-11).
// The forecast panel publishes a scaled 24-hour demand; the planner picks it up and computes advice.
import { reactive } from 'vue'

export type DemandHandoff = {
  demand: number[]        // t/h per hour, scaled to the station (demonstration scaling)
  upper: number[]         // the forecast's 90 % upper bound, same scaling
  actual: number[] | null // actual demand afterwards, when the origin lies in the past
  basis: string           // stored with the advice record
  configKey: string
}

export const demandHandoff = reactive({ seq: 0, pending: null as DemandHandoff | null })

export function handOff(item: DemandHandoff) {
  demandHandoff.pending = item
  demandHandoff.seq += 1
}
