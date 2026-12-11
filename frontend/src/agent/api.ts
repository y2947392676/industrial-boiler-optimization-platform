import {request} from '../workbench'
import {parseRun,type AgentRun} from './contracts'
export const detail=async(id:number)=>parseRun(await request(`assistant/agent/runs/${id}/`))
export const submit=async(body:Record<string,unknown>)=>parseRun(await request('assistant/agent/runs/',body))
export const cancel=async(id:number)=>parseRun(await request(`assistant/agent/runs/${id}/cancel/`,{}))
export async function history():Promise<AgentRun[]> {const value=await request<{runs:unknown[]}>('assistant/agent/runs/');return value.runs.map(parseRun)}
