export interface Citation { step:number; path:string }
export interface AgentAnswer {summary:string;observations:{text:string;citations:Citation[]}[];possible_causes:{text:string;status:'unverified'}[];checks:string[];limitations:string[];pending_actions:number[]}
export interface AgentStep {index:number;kind:string;tool_name:string;arguments:Record<string,unknown>;status:string;error_code:string;latency_ms:number;evidence_id:number|null;evidence_sha256:string|null}
export interface AgentAction {id:number;tool:string;arguments:Record<string,unknown>;sha256:string;status:string;expires_at:string;job_id:string|null;error_code:string}
export interface AgentRun {id:number;conversation_id:number;parent_run_id:number|null;language:string;message:string;event_context:string;status:string;mode:'live'|'fake'|'replay';model_requests:number;tool_calls:number;error_code:string;created_at:string;final_answer:AgentAnswer|null;steps?:AgentStep[];actions?:AgentAction[];validation_errors?:string[]}
export function parseRun(value:unknown):AgentRun {
  if(!value||typeof value!=='object')throw Error('Invalid Agent response')
  const row=value as Record<string,unknown>
  if(typeof row.id!=='number'||typeof row.conversation_id!=='number'||typeof row.status!=='string'||!['fake','replay','live'].includes(String(row.mode)))throw Error('Invalid Agent response')
  if(row.final_answer!==null&&(!row.final_answer||typeof row.final_answer!=='object'||typeof (row.final_answer as Record<string,unknown>).summary!=='string'))throw Error('Invalid Agent answer')
  return row as unknown as AgentRun
}
