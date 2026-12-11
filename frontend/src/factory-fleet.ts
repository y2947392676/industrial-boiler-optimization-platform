import type {OperationBoiler, Operations} from './operations'

/** Example layout only. The number never changes the recorded plant or controller. */
export const FACTORY_LAYOUT_KEY = 'industrial-factory-layout-v1'
export const DEFAULT_FACTORY_LAYOUT_COUNT = 3
export const MIN_FACTORY_LAYOUT_COUNT = 1
export const MAX_FACTORY_LAYOUT_COUNT = 100
export const FACTORY_STEAM_EPSILON_TPH = 1e-6

export type FactoryUnitState = 'producing'|'derated'|'unavailable'|'no-production'|'missing'|'ambiguous'|'unconfigured'|'unknown'
export interface FactoryUnit {
  /** Stable presentation identity; recordId remains the actual recorded identity. */
  id: string
  index: number
  label: string
  recordId: string|null
  /** Index into the current Operations.boilers array, never the layout index. */
  sourceIndex: number|null
  /** A uniquely associated recorded frame, NOT a live plant connection. */
  connected: boolean
  state: FactoryUnitState
  steamTph: number|null
  fuelKgh: number|null
  loadPct: number|null
  efficiencyPct: number|null
  pressure: number|null
  availability: number|null
}
export interface FactoryCoverage {known:number;total:number;complete:boolean}
interface FactoryInventoryEntry {recordId:string|null;label:string;ambiguous:boolean}
interface FactoryFrameIdentity {ids:readonly string[];ambiguousIds:readonly string[]}
export interface FactoryInventory {
  entries: readonly FactoryInventoryEntry[]
  /** Null means that only the current Operations array was provided. */
  frames: readonly FactoryFrameIdentity[]|null
  source: 'whole-record'|'current-frame'
}
export interface FactoryFleet {
  units: FactoryUnit[]
  count: number
  requestedCount: number
  recordCount: number
  mappedCount: number
  missingCount: number
  ambiguousCount: number
  unconfiguredCount: number
  inventoryScope: FactoryInventory['source']
  /** Known per-device values only. Inspect coverage before labelling a total. */
  recordedSteamTph: number|null
  recordedFuelKgh: number|null
  steamCoverage: FactoryCoverage
  fuelCoverage: FactoryCoverage
  steamUnit: 't/h'
  fuelUnit: 'kg/h'
  pressureUnit: string
}

type ObjectValue = Record<string, unknown>
const object = (value:unknown):ObjectValue => value !== null && typeof value === 'object' && !Array.isArray(value) ? value as ObjectValue : {}
const array = (value:unknown):unknown[] => Array.isArray(value) ? value : []
const text = (value:unknown):string|null => typeof value === 'string' && value.trim() ? value.trim() : null
const finite = (value:unknown):number|null => typeof value === 'number' && Number.isFinite(value) ? value : null
const nonnegative = (value:unknown):number|null => {const number=finite(value);return number !== null && number >= 0 ? number : null}
const fraction = (value:unknown):number|null => {const number=finite(value);return number !== null && number >= 0 && number <= 1 ? number : null}

export function validFactoryLayoutCount(value:unknown):value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= MIN_FACTORY_LAYOUT_COUNT && value <= MAX_FACTORY_LAYOUT_COUNT
}

export function loadFactoryLayoutCount(storage?:Pick<Storage,'getItem'>):number {
  try {
    const target=storage ?? (typeof window === 'undefined' ? undefined : window.localStorage)
    const value=JSON.parse(target?.getItem(FACTORY_LAYOUT_KEY) ?? 'null')
    return value && !Array.isArray(value) && validFactoryLayoutCount(value.count) ? value.count : DEFAULT_FACTORY_LAYOUT_COUNT
  } catch {return DEFAULT_FACTORY_LAYOUT_COUNT}
}

export function saveFactoryLayoutCount(count:unknown,storage?:Pick<Storage,'setItem'>):{saved:boolean;count:number;error?:'invalid-count'|'storage-unavailable'} {
  if (!validFactoryLayoutCount(count)) return {saved:false,count:DEFAULT_FACTORY_LAYOUT_COUNT,error:'invalid-count'}
  try {
    const target=storage ?? (typeof window === 'undefined' ? undefined : window.localStorage)
    if (!target) return {saved:false,count,error:'storage-unavailable'}
    target.setItem(FACTORY_LAYOUT_KEY,JSON.stringify({count}))
    return {saved:true,count}
  } catch {return {saved:false,count,error:'storage-unavailable'}}
}

/**
 * Collect identities once per experiment, outside the playback tick. Historical
 * and future frames supply identity only: no earlier/later measurement is filled in.
 * Repeated rows with the same ID do not establish additional physical devices.
 */
export function collectFleetInventory(simulation:unknown):FactoryInventory {
  const record=object(simulation), entries:FactoryInventoryEntry[]=[], byId=new Map<string,FactoryInventoryEntry>()
  const add=(row:unknown) => {
    const value=object(row), id=text(value.id)
    if (!id || byId.has(id)) return
    const entry={recordId:id,label:text(value.name) ?? id,ambiguous:false}
    entries.push(entry);byId.set(id,entry)
  }
  const identities=(rows:unknown[]) => {
    const counts=new Map<string,number>()
    let unidentified=0
    for (const row of rows) {
      const id=text(object(row).id)
      if (id) counts.set(id,(counts.get(id) ?? 0)+1)
      else unidentified++
      add(row)
    }
    return {ids:[...counts.keys()],ambiguousIds:[...counts].filter(([,count])=>count>1).map(([id])=>id),unidentified}
  }
  const definitions=identities(array(record.boilers))
  for (const id of definitions.ambiguousIds) byId.get(id)!.ambiguous=true
  let unidentified=definitions.unidentified
  const frames=array(record.timesteps).map(frame=>{
    const current=identities(array(object(frame).boilers))
    unidentified=Math.max(unidentified,current.unidentified)
    return {ids:current.ids,ambiguousIds:current.ambiguousIds}
  })
  // Missing identities are retained as explicitly ambiguous record slots. They
  // cannot inherit buildOperations' generated array-position fallback IDs.
  for (let index=0;index<unidentified;index++) entries.push({recordId:null,label:`?${index+1}`,ambiguous:true})
  return {entries,frames,source:'whole-record'}
}

function currentInventory(operations:Operations):FactoryInventory {
  const inventory=collectFleetInventory({boilers:operations.boilers})
  return {...inventory,frames:null,source:'current-frame'}
}

function stateFor(steam:number|null,availability:number|null):FactoryUnitState {
  if (availability === 0) return 'unavailable'
  if (availability !== null && availability > 0 && availability < 1) return 'derated'
  if (steam !== null) return steam > FACTORY_STEAM_EPSILON_TPH ? 'producing' : 'no-production'
  return 'unknown'
}

function emptyUnit(entry:FactoryInventoryEntry,index:number,state:FactoryUnitState):FactoryUnit {
  return {id:entry.recordId === null ? `unidentified:${index}` : `record:${entry.recordId}`,index,label:entry.label,
    recordId:entry.recordId,sourceIndex:null,connected:false,state,
    steamTph:null,fuelKgh:null,loadPct:null,efficiencyPct:null,pressure:null,availability:null}
}

function mappedUnit(entry:FactoryInventoryEntry,index:number,boiler:OperationBoiler,sourceIndex:number):FactoryUnit {
  const steam=nonnegative(boiler.steam), availability=fraction(boiler.available)
  const load=finite(boiler.load), efficiency=finite(boiler.efficiency)
  return {...emptyUnit(entry,index,stateFor(steam,availability)),sourceIndex,connected:true,
    steamTph:steam,fuelKgh:nonnegative(boiler.fuel),loadPct:load === null ? null : load*100,
    efficiencyPct:efficiency === null ? null : efficiency*100,pressure:finite(boiler.pressure),availability}
}

function aggregate(units:FactoryUnit[],field:'steamTph'|'fuelKgh',total:number):{value:number|null;coverage:FactoryCoverage} {
  const values=units.filter(unit=>unit.connected).map(unit=>unit[field]).filter((value):value is number=>value !== null)
  const sum=values.reduce((value,next)=>value+next,0)
  return {value:values.length && Number.isFinite(sum) ? sum : null,coverage:{known:values.length,total,complete:total>0 && values.length===total && Number.isFinite(sum)}}
}

/** Identity-based display mapping; never changes readings, controls or plant size. */
export function buildFactoryFleet(operations:Operations,requestedCount:unknown=DEFAULT_FACTORY_LAYOUT_COUNT,suppliedInventory?:FactoryInventory):FactoryFleet {
  const inventory=suppliedInventory ?? currentInventory(operations)
  const entries=inventory.entries.map(entry=>({...entry}))
  const knownIds=new Set(entries.flatMap(entry=>entry.recordId === null ? [] : [entry.recordId]))
  const indices=new Map<string,number[]>()
  operations.boilers.forEach((boiler,index)=>{
    const id=text(boiler.id)
    if (!id) return
    indices.set(id,[...(indices.get(id) ?? []),index])
    // A caller's stale catalogue must not hide a newly recorded identity. Raw
    // frame identity below still decides whether its readings can be mapped.
    if (!knownIds.has(id) && (!suppliedInventory || suppliedInventory.frames === null)) {
      knownIds.add(id);entries.push({recordId:id,label:text(boiler.name) ?? id,ambiguous:false})
    }
  })
  const frame=inventory.frames === null ? null : inventory.frames[operations.currentFrame]
  const units=entries.map((entry,index)=>{
    if (entry.ambiguous || entry.recordId === null || (indices.get(entry.recordId)?.length ?? 0)>1 || frame?.ambiguousIds.includes(entry.recordId)) return emptyUnit(entry,index,'ambiguous')
    const sourceIndex=indices.get(entry.recordId)?.[0]
    if (operations.currentFrame<0 || sourceIndex === undefined || (inventory.frames !== null && !frame?.ids.includes(entry.recordId))) return emptyUnit(entry,index,'missing')
    return mappedUnit(entry,index,operations.boilers[sourceIndex],sourceIndex)
  })
  const recordCount=units.length
  const configured=validFactoryLayoutCount(requestedCount) ? requestedCount : DEFAULT_FACTORY_LAYOUT_COUNT
  const count=Math.max(MIN_FACTORY_LAYOUT_COUNT,configured,recordCount)
  const occupiedLabels=new Set(units.flatMap(unit=>[unit.label,unit.recordId].filter((value):value is string=>value!==null)))
  for (let index=units.length;index<count;index++) {
    let number=index+1
    while (occupiedLabels.has(`B${number}`)) number++
    const label=`B${number}`;occupiedLabels.add(label)
    units.push({...emptyUnit({recordId:null,label,ambiguous:false},index,'unconfigured'),id:`unconfigured:${index}`})
  }
  const steam=aggregate(units,'steamTph',recordCount),fuel=aggregate(units,'fuelKgh',recordCount)
  return {units,count,requestedCount:configured,recordCount,mappedCount:units.filter(unit=>unit.connected).length,
    missingCount:units.filter(unit=>unit.state==='missing').length,ambiguousCount:units.filter(unit=>unit.state==='ambiguous').length,
    unconfiguredCount:units.filter(unit=>unit.state==='unconfigured').length,inventoryScope:inventory.source,
    recordedSteamTph:steam.value,recordedFuelKgh:fuel.value,steamCoverage:steam.coverage,fuelCoverage:fuel.coverage,
    steamUnit:'t/h',fuelUnit:'kg/h',pressureUnit:operations.pressureUnit}
}
