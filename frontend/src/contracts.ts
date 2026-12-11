/** API read contracts. Unknown extensions are retained for scientific provenance.
 * Legacy experiments may lack delivery/events/metadata: never invent those facts.
 */
export type JsonRecord = Record<string, unknown>
export interface RunConfiguration extends JsonRecord {
  scenario: string; strategy: string; demand_scale: number; horizon: number; seed: number
  predictor?: string; controller_mode?: string; sensor_profile?: string
  selected_loads?: number[] | null; selection_context?: JsonRecord | null
}
export interface BoilerFrame extends JsonRecord {
  id: string; name?: string; load?: number | null; control?: number | null
  steam?: number | null; fuel?: number | null; efficiency?: number | null
  pressure?: number | null; available?: number | boolean | null
}
export interface Frame extends JsonRecord {
  minute: number; demand: number; supply: number; pressure: number; fuel: number
  efficiency?: number | null; delivered?: number | null; unserved?: number | null
  events?: string[]; boilers: BoilerFrame[]; status?: string
}
export interface RunMetadata extends JsonRecord {
  predictor?: {actual?: string; selected?: string; report_sha256?: string | null}
  engineering_validation?: {control_report_sha256?: string | null}
}
export interface Experiment {
  [key: string]: unknown
  experiment_id?: number | null; created_at?: string; engine_version?: string
  configuration: RunConfiguration; timesteps: Frame[]; kpis: JsonRecord
  metadata?: RunMetadata; boilers?: JsonRecord[]
  baseline?: {timesteps: Frame[]; kpis: JsonRecord; [key: string]: unknown}
}
export interface ExperimentSummary {
  id: number; created_at: string; configuration: RunConfiguration
  kpis: JsonRecord; metadata?: RunMetadata
}
export interface Allocation extends BoilerFrame {load: number}
export interface OptimizationPoint extends JsonRecord {
  id: number; steam: number; fuel: number; unmet: number
  allocations: Allocation[]; solver_success: boolean
}
export interface Optimization extends JsonRecord {
  demand: number; strategy: string; pareto: OptimizationPoint[]
  selected: OptimizationPoint; allocations: Allocation[]
}
export interface Bootstrap extends JsonRecord {
  simulation: Experiment; sources: JsonRecord[]; models?: unknown
  control_model?: {report_sha256?: string | null; [key: string]: unknown}
}
export interface PageInfo {
  page: number; page_size: number; total: number; total_pages: number
  has_next: boolean; has_previous: boolean
}
export interface ExperimentPage extends PageInfo {experiments: ExperimentSummary[]}
export interface HistoryFilter {scenario?: string; status?: string; kind?: string; date_from?: string; date_to?: string}
export const emptyPage = (): PageInfo => ({page:1,page_size:20,total:0,total_pages:1,has_next:false,has_previous:false})
export function historyQuery(page: number, filters: HistoryFilter = {}, pageSize = 20): string {
  const query = new URLSearchParams({page:String(page),page_size:String(pageSize)})
  for (const [key,value] of Object.entries(filters)) if (value) query.set(key,value)
  return query.toString()
}

export class ContractError extends Error {
  constructor(public path: string) {
    super(`服务器数据格式不兼容 / Incompatible server data / Несовместимый формат: ${path}`)
    this.name = 'ContractError'
  }
}
export function object(value: unknown, path: string): JsonRecord {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new ContractError(path)
  return value as JsonRecord
}
function array(value: unknown, path: string): unknown[] {
  if (!Array.isArray(value)) throw new ContractError(path)
  return value
}
export function finite(value: unknown, path: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) throw new ContractError(path)
  return value
}
export function string(value: unknown, path: string): string {
  if (typeof value !== 'string' || !value.trim()) throw new ContractError(path)
  return value
}
function integer(value: unknown, path: string, min = 0): number {
  const number = finite(value,path)
  if (!Number.isInteger(number) || number < min) throw new ContractError(path)
  return number
}
export function boolean(value: unknown, path: string): boolean {
  if (typeof value !== 'boolean') throw new ContractError(path)
  return value
}
function date(value: unknown, path: string) {
  if (!Number.isFinite(Date.parse(string(value,path)))) throw new ContractError(path)
}
function optionalNumbers(row: JsonRecord, keys: string[], path: string) {
  for (const key of keys) if (row[key] != null) finite(row[key],`${path}.${key}`)
}
function configuration(value: unknown, path: string): RunConfiguration {
  const row = object(value,path)
  string(row.scenario,`${path}.scenario`); string(row.strategy,`${path}.strategy`)
  finite(row.demand_scale,`${path}.demand_scale`)
  integer(row.horizon,`${path}.horizon`,1); integer(row.seed,`${path}.seed`)
  for (const key of ['predictor','controller_mode','sensor_profile']) if (row[key] != null) string(row[key],`${path}.${key}`)
  if (row.selected_loads != null) array(row.selected_loads,`${path}.selected_loads`).forEach((v,i)=>finite(v,`${path}.selected_loads[${i}]`))
  if (row.selection_context != null) object(row.selection_context,`${path}.selection_context`)
  return row as RunConfiguration
}
function boiler(value: unknown, path: string): BoilerFrame {
  const row = object(value,path)
  string(row.id,`${path}.id`)
  optionalNumbers(row,['load','control','steam','fuel','efficiency','pressure','stored_heat_mj'],path)
  // Old records contain boolean availability; preserve it as unknown capacity.
  if (row.available != null && typeof row.available !== 'boolean') finite(row.available,`${path}.available`)
  return row as BoilerFrame
}
function frames(value: unknown, path: string): Frame[] {
  const rows = array(value,path); let previous = -Infinity
  if (!rows.length) throw new ContractError(path)
  return rows.map((value,index)=>{
    const key = `${path}[${index}]`, row = object(value,key)
    const minute = finite(row.minute,`${key}.minute`)
    if (minute <= previous) throw new ContractError(`${key}.minute (order)`)
    previous = minute
    for (const name of ['demand','supply','pressure','fuel']) finite(row[name],`${key}.${name}`)
    optionalNumbers(row,['delivered','unserved','efficiency'],key)
    const boilers = array(row.boilers,`${key}.boilers`).map((v,i)=>boiler(v,`${key}.boilers[${i}]`))
    if (new Set(boilers.map(b=>b.id)).size !== boilers.length) throw new ContractError(`${key}.boilers (duplicate id)`)
    if (row.events !== undefined) array(row.events,`${key}.events`).forEach((v,i)=>string(v,`${key}.events[${i}]`))
    return row as Frame
  })
}
function metadata(value: unknown, path: string) {
  if (value === undefined) return
  const row=object(value,path)
  for(const field of ['predictor','engineering_validation']) if(row[field]!=null) object(row[field],`${path}.${field}`)
}
export function parseExperiment(value: unknown): Experiment {
  const row = object(value,'experiment')
  configuration(row.configuration,'experiment.configuration')
  frames(row.timesteps,'experiment.timesteps'); object(row.kpis,'experiment.kpis')
  metadata(row.metadata,'experiment.metadata')
  if (row.experiment_id != null) integer(row.experiment_id,'experiment.experiment_id',1)
  if (row.baseline != null) {
    const baseline = object(row.baseline,'experiment.baseline')
    frames(baseline.timesteps,'experiment.baseline.timesteps'); object(baseline.kpis,'experiment.baseline.kpis')
  }
  return row as unknown as Experiment
}
function point(value: unknown, path: string): OptimizationPoint {
  const row = object(value,path)
  integer(row.id,`${path}.id`)
  for (const key of ['steam','fuel','unmet']) finite(row[key],`${path}.${key}`)
  boolean(row.solver_success,`${path}.solver_success`)
  const allocations=array(row.allocations,`${path}.allocations`)
  if(!allocations.length) throw new ContractError(`${path}.allocations`)
  allocations.forEach((v,i)=>{const b=boiler(v,`${path}.allocations[${i}]`);finite(b.load,`${path}.allocations[${i}].load`)})
  return row as OptimizationPoint
}
export function parseOptimization(value: unknown): Optimization {
  const row = object(value,'optimization')
  finite(row.demand,'optimization.demand'); string(row.strategy,'optimization.strategy')
  const points = array(row.pareto,'optimization.pareto').map((v,i)=>point(v,`optimization.pareto[${i}]`))
  const selected=point(row.selected,'optimization.selected')
  if (!points.length || new Set(points.map(p=>p.id)).size!==points.length || !points.some(p=>p.id===selected.id)) throw new ContractError('optimization.selected.id')
  array(row.allocations,'optimization.allocations').forEach((v,i)=>boiler(v,`optimization.allocations[${i}]`))
  return row as Optimization
}
export function parseBootstrap(value: unknown): Bootstrap {
  const row = object(value,'bootstrap')
  parseExperiment(row.simulation)
  array(row.sources,'bootstrap.sources').forEach((v,i)=>object(v,`bootstrap.sources[${i}]`))
  if(row.control_model!=null)object(row.control_model,'bootstrap.control_model')
  return row as Bootstrap
}
export function parsePage(value: unknown): PageInfo {
  const row = object(value,'page')
  for(const key of ['page','page_size','total_pages']) integer(row[key],`page.${key}`,1)
  integer(row.total,'page.total'); boolean(row.has_next,'page.has_next'); boolean(row.has_previous,'page.has_previous')
  if (Number(row.page)>Number(row.total_pages)) throw new ContractError('page.page')
  return row as unknown as PageInfo
}
export function parseExperimentPage(value: unknown): ExperimentPage {
  parsePage(value); const row=object(value,'page')
  array(row.experiments,'experiments').forEach((v,i)=>{
    const p=`experiments[${i}]`,r=object(v,p)
    integer(r.id,`${p}.id`,1); date(r.created_at,`${p}.created_at`)
    configuration(r.configuration,`${p}.configuration`); object(r.kpis,`${p}.kpis`);metadata(r.metadata,`${p}.metadata`)
  })
  return row as unknown as ExperimentPage
}
