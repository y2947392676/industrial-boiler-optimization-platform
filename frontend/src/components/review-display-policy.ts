/** Browser display preferences only. These never define plant alarms or edit events. */
export interface ReviewDisplayPolicy { enabled:boolean; minimumShortfallTph:number; minimumDurationMinutes:number }
export const DEFAULT_REVIEW_POLICY:Readonly<ReviewDisplayPolicy>={enabled:true,minimumShortfallTph:.1,minimumDurationMinutes:2}
export const REVIEW_POLICY_KEY='steamlab-review-display-v1'
const finite=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value)
export function validReviewPolicy(value:unknown):value is ReviewDisplayPolicy {
  const p=value as ReviewDisplayPolicy|null
  return !!p&&typeof p.enabled==='boolean'&&finite(p.minimumShortfallTph)&&p.minimumShortfallTph>=0&&p.minimumShortfallTph<=10000
    &&finite(p.minimumDurationMinutes)&&p.minimumDurationMinutes>=0&&p.minimumDurationMinutes<=1440
}
export function readReviewPolicy(raw:string|null):ReviewDisplayPolicy {
  try {const value=raw?JSON.parse(raw):null;if(validReviewPolicy(value))return {enabled:value.enabled,minimumShortfallTph:value.minimumShortfallTph,minimumDurationMinutes:value.minimumDurationMinutes}}catch{/* Keep a documented default if storage is unavailable or invalid. */}
  return {...DEFAULT_REVIEW_POLICY}
}
export interface ReviewCandidate {key:string;start:number;end:number}
export interface DisplayDecision {shown:boolean;reason:'other-event'|'disabled'|'qualified'|'below-threshold'|'duration'|'unknown';longestMinutes:number|null}
export function reviewDisplayDecision(rows:any[],span:ReviewCandidate,policy:ReviewDisplayPolicy,stepSeconds:unknown,throughFrame=span.end):DisplayDecision {
  const result=(shown:boolean,reason:DisplayDecision['reason'],longestMinutes:number|null=null):DisplayDecision=>({shown,reason,longestMinutes})
  if(!policy.enabled)return result(true,'disabled')
  if(span.key!=='delivery_shortfall')return result(true,'other-event')
  if(!validReviewPolicy(policy)||!finite(stepSeconds)||stepSeconds<=0)return result(true,'unknown')
  const end=Math.min(span.end,throughFrame),stepMinutes=stepSeconds/60
  if(end<span.start)return result(true,'unknown')
  let longest=0,current=0,sawThreshold=false,previousMinute:number|null=null
  for(let index=span.start;index<=end;index++){
    const row=rows[index],minute=row?.minute
    let shortfall:unknown=row?.unserved
    if(row&&typeof row==='object'&&!Object.hasOwn(row,'unserved')&&finite(row.demand)&&finite(row.delivered))shortfall=Math.max(0,row.demand-row.delivered)
    // Unknown values or timing fail open: the filter cannot prove a low-priority span.
    if(!finite(shortfall)||shortfall<0||!finite(minute)||(previousMinute!==null&&Math.abs(minute-previousMinute-stepMinutes)>1e-7))return result(true,'unknown')
    previousMinute=minute
    if(shortfall>=policy.minimumShortfallTph){sawThreshold=true;current+=stepMinutes;longest=Math.max(longest,current)}else current=0
  }
  if(sawThreshold&&longest+1e-9>=policy.minimumDurationMinutes)return result(true,'qualified',longest)
  return result(false,sawThreshold?'duration':'below-threshold',longest)
}
