export type Language = 'zh'|'en'|'ru'
export const language = (value:string):Language => value==='zh'||value==='ru'?value:'en'
export const phrase = (locale:string, zh:string, en:string, ru:string) => ({zh,en,ru})[language(locale)]
export function number(value:unknown, locale:string, digits=2) {
  return typeof value==='number'&&Number.isFinite(value)?new Intl.NumberFormat(locale==='zh'?'zh-CN':locale,{minimumFractionDigits:digits,maximumFractionDigits:digits}).format(value):'—'
}
// Site time zone shared by the event center, assistant picker and experiments page.
export const siteTimeZone='Europe/Moscow'
export function siteDateTime(value:unknown, locale:string) {
  const date=typeof value==='string'&&value?new Date(value):null
  return date&&Number.isFinite(date.getTime())?new Intl.DateTimeFormat(locale==='zh'?'zh-CN':locale,{dateStyle:'short',timeStyle:'medium',timeZone:siteTimeZone}).format(date):'—'
}
export class ApiError extends Error {
  status:number
  code?:string
  fieldErrors?:Record<string,string[]>
  retryAfterSeconds?:number
  constructor(message:string,status:number,code?:string,fieldErrors?:Record<string,string[]>,retryAfterSeconds?:number){super(message);this.name='ApiError';this.status=status;this.code=code;this.fieldErrors=fieldErrors;this.retryAfterSeconds=retryAfterSeconds}
}
export async function request<T=any>(path:string,body?:unknown,options:{signal?:AbortSignal,timeoutMs?:number}={}):Promise<T> {
  const controller=new AbortController()
  const abort=()=>controller.abort()
  options.signal?.addEventListener('abort',abort,{once:true})
  if(options.signal?.aborted)controller.abort()
  const timeout=setTimeout(abort,options.timeoutMs??30000)
  const csrf=document.cookie.split(';').map(v=>v.trim()).find(v=>v.startsWith('csrftoken='))?.slice(10)
  try {
    const response=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',credentials:'same-origin',signal:controller.signal,...(body===undefined?{}:{headers:{'Content-Type':'application/json',...(csrf?{'X-CSRFToken':decodeURIComponent(csrf)}:{})},body:JSON.stringify(body)})})
    const payload=await response.json().catch(()=>null)
    if(!response.ok){
      const fieldErrors=payload?.field_errors&&typeof payload.field_errors==='object'&&!Array.isArray(payload.field_errors)
        ?Object.fromEntries(Object.entries(payload.field_errors).filter((entry):entry is [string,string[]]=>Array.isArray(entry[1])&&entry[1].every(value=>typeof value==='string'))):undefined
      throw new ApiError(payload?.error??`HTTP ${response.status}`,response.status,payload?.code??payload?.error,fieldErrors,typeof payload?.retry_after_seconds==='number'?payload.retry_after_seconds:undefined)
    }
    if(payload===null)throw new ApiError('Invalid response from server',response.status)
    return payload as T
  } catch(error) {
    if(controller.signal.aborted)throw new ApiError('Request timed out or was cancelled. A submitted task may still be running; check task history before retrying.',0,'request_timeout')
    throw error
  } finally {clearTimeout(timeout);options.signal?.removeEventListener('abort',abort)}
}
export const colors=['#e6e8eb','#6fa8ff','#e3a64a','#b59ad9']
export const isFiniteNumber=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value)
// Calendar strings without a zone retain source wall-clock spacing. UTC is
// only a numeric plotting coordinate, never an asserted source timezone.
export function sourceCoordinate(row:any,_index?:number):number {
  if(row&&Object.hasOwn(row,'time_s'))return isFiniteNumber(row.time_s)?row.time_s:NaN
  const raw=row?.timestamp??row?.time
  if(typeof raw==='string') {
    const iso=raw.trim().replace(' ','T')
    const match=/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?(?:[zZ]|[+-]\d{2}:?\d{2})?$/.exec(iso)
    if(!match)return NaN
    const [year,month,day,hour,minute,second]=match.slice(1,7).map(value=>Number(value??0))
    const days=new Date(Date.UTC(year,month,0)).getUTCDate()
    if(month<1||month>12||day<1||day>days||hour>23||minute>59||second>59)return NaN
    const value=Date.parse(/(?:[zZ]|[+-]\d{2}:?\d{2})$/.test(iso)?iso:iso+'Z')
    if(Number.isFinite(value))return value/1000
  }
  return NaN
}
export function sourceAxis(rows:any[],indices:number[]=rows.map((_,i)=>i),evidence?:{mode?:string}) {
  const values=rows.map(sourceCoordinate)
  const valid=rows.length>0&&evidence?.mode!=='index'&&values.every((value,i)=>isFiniteNumber(value)&&(!i||value>values[i-1]))
  const elapsed=rows.every(row=>row&&Object.hasOwn(row,'time_s'))
  const zones=new Set(rows.map(row=>typeof(row?.timestamp??row?.time)==='string'&&/(?:[zZ]|[+-]\d{2}:?\d{2})$/.test((row.timestamp??row.time).trim())))
  const calendar=rows.every(row=>!row||!Object.hasOwn(row,'time_s'))&&zones.size===1
  if(valid&&(elapsed||calendar))return {values,mode:elapsed?'elapsed' as const:'calendar' as const}
  return {values:indices,mode:'index' as const}
}
export function commandStart(row:any,metadata:any):number|null {
  const seconds=metadata?.parameters?.plant?.step_seconds
  return isFiniteNumber(row?.minute)&&isFiniteNumber(seconds)&&seconds>0?row.minute-seconds/60:null
}
export function boilerValues(rows:any[],id:string,field:string): (number|null)[] {
  return rows.map(row=>{const matches=Array.isArray(row?.boilers)?row.boilers.filter((b:any)=>b?.id===id):[];return matches.length===1&&isFiniteNumber(matches[0]?.[field])?matches[0][field]:null})
}
export function deliveryValues(rows:any[],useDelivery:boolean): (number|null)[] {
  return rows.map(row=>{const value=row?.[useDelivery?'delivered':'supply'];return isFiniteNumber(value)?value:null})
}
const stable=(value:any):string=>JSON.stringify(value&&typeof value==='object'?Array.isArray(value)?value.map(x=>JSON.parse(stable(x))):Object.fromEntries(Object.keys(value).sort().map(key=>[key,JSON.parse(stable(value[key]))])):value??null)
const complete=(value:any):boolean=>value!==null&&value!==undefined&&(typeof value!=='number'||Number.isFinite(value))&&(Array.isArray(value)?value.length>0&&value.every(complete):typeof value==='object'?Object.keys(value).length>0&&Object.values(value).every(complete):typeof value==='string'?value.trim().length>0:true)
function boundaryRows(rows:any[]) {
  return rows.map(row=>{
    if(!isFiniteNumber(row?.minute)||!isFiniteNumber(row?.demand)||!Array.isArray(row?.boilers)||!row.boilers.length)return null
    const devices=row.boilers.map((b:any)=>({id:b?.id,available:b?.available}))
    if(devices.some((b:any)=>typeof b.id!=='string'||!b.id.trim()||!isFiniteNumber(b.available))||new Set(devices.map((b:any)=>b.id)).size!==devices.length)return null
    return {minute:row.minute,demand:row.demand,availability:devices.sort((a:any,b:any)=>a.id.localeCompare(b.id))}
  })
}
export function comparisonIssues(a:any,b:any):string[] {
  const issues:string[]=[],ca=a?.configuration??{},cb=b?.configuration??{}
  function compare(key:string,left:any,right:any){if(!complete(left)||!complete(right))issues.push('missing:'+key);else if(stable(left)!==stable(right))issues.push(key)}
  for(const key of ['scenario','demand_scale','horizon','seed','strategy'])compare(key,ca[key],cb[key])
  if(stable(ca.selected_loads??null)!==stable(cb.selected_loads??null))issues.push('selected_loads')
  if((ca.sensor_profile??'nominal')!==(cb.sensor_profile??'nominal')||(ca.controller_mode??'standard')!==(cb.controller_mode??'standard'))issues.push('information')
  const initial=(run:any)=>{const value=run?.kpis?.initial_state;return value&&Array.isArray(value.loads)&&value.loads.length>0&&value.loads.every(isFiniteNumber)&&Array.isArray(value.boiler_energy_j)&&value.boiler_energy_j.length===value.loads.length&&value.boiler_energy_j.every(isFiniteNumber)&&isFiniteNumber(value.header_mass_kg)&&isFiniteNumber(value.pressure_bar_abs)?{loads:value.loads,boiler_energy_j:value.boiler_energy_j,header_mass_kg:value.header_mass_kg,pressure_bar_abs:value.pressure_bar_abs}:null}
  compare('initial_state',initial(a),initial(b))
  const ma=a?.metadata??{},mb=b?.metadata??{}
  if(ca.controller_mode==='estimated_sequence'&&cb.controller_mode==='estimated_sequence') {
    const sensor=(config:any,meta:any)=>({mode:meta.measurement_mode,profile:meta.advanced_control?.sensor_profiles?.[config.sensor_profile??'nominal'],observer:meta.advanced_control?.nominal_predictor_parameters,implementation:meta.code_sha256?.['advanced_control.py']})
    compare('measurement',sensor(ca,ma),sensor(cb,mb))
  }
  compare('process',ma.parameters?.plant,mb.parameters?.plant)
  compare('implementation',ma.code_sha256?.['plant.py'],mb.code_sha256?.['plant.py'])
  compare('constraints',{pressure:ma.pressure_bounds_bar,actuators:ma.parameters?.actuator_bounds,rate:ma.parameters?.max_load_change_per_min},{pressure:mb.pressure_bounds_bar,actuators:mb.parameters?.actuator_bounds,rate:mb.parameters?.max_load_change_per_min})
  const units=(m:any)=>Object.fromEntries(['time','pressure','fuel','delivered','demand'].map(key=>[key,m.units?.[key]]))
  compare('units',{...units(ma),pressure_basis:ma.pressure_basis},{...units(mb),pressure_basis:mb.pressure_basis})
  const at=a?.timesteps,bt=b?.timesteps
  if(!Array.isArray(at)||!Array.isArray(bt)||!at.length||!bt.length)issues.push('missing:timesteps')
  else {
    const completeTimeline=(run:any)=>{
      const steps=run.timesteps,dt=run.metadata?.parameters?.plant?.step_seconds,horizon=run.configuration?.horizon
      return Number.isInteger(horizon)&&horizon>0&&steps.length===horizon&&isFiniteNumber(dt)&&dt>0&&steps.every((row:any,i:number)=>isFiniteNumber(row?.minute)&&Math.abs(row.minute-(i+1)*dt/60)<1e-8)
    }
    if(!completeTimeline(a)||!completeTimeline(b))issues.push('missing:time_grid')
    const boundaryA=boundaryRows(at),boundaryB=boundaryRows(bt)
    if(boundaryA.some(x=>!x)||boundaryB.some(x=>!x))issues.push('missing:boundary')
    else if(stable(boundaryA)!==stable(boundaryB))issues.push('boundary')
  }
  return [...new Set(issues)]
}
