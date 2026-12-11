import {phrase,request} from './workbench'
import {object,string,boolean,parsePage,parseExperiment,parseOptimization,ContractError,type PageInfo} from './contracts'

export type Role='viewer'|'operator'|'admin'
export interface Actor {id?:number;username:string;role:Role}
export interface Session {user:Actor|null;csrf_token:string;setup_required:boolean}
export type JobStatus='queued'|'running'|'succeeded'|'failed'|'cancelled'|'interrupted'|'timed_out'
export interface Job {
  id:string;kind:'simulation'|'optimization';status:JobStatus
  created_at:string;started_at:string|null;finished_at:string|null
  experiment_id:number|null;result?:unknown;error:string|{message?:string;code?:string}|null
  can_cancel:boolean;can_retry:boolean;cancel_requested?:boolean;owner?:string;retry_of?:string|null
}
export interface JobList extends PageInfo {jobs:Job[]}
export interface Health {status?:string;database?:unknown;worker?:unknown;queue?:unknown;last_backup?:unknown;[key:string]:unknown}
export const activeStatus=(status?:JobStatus)=>status==='queued'||status==='running'
export const canOperate=(actor:Actor|null)=>actor?.role==='operator'||actor?.role==='admin'
export function jobLabel(status:JobStatus,locale:string):string {
  const labels:Record<JobStatus,[string,string,string]>={queued:['排队中','Queued','В очереди'],running:['计算中','Running','Выполняется'],succeeded:['已完成','Completed','Завершено'],failed:['失败','Failed','Ошибка'],cancelled:['已取消','Cancelled','Отменено'],interrupted:['执行中断','Interrupted','Прервано'],timed_out:['执行超时','Timed out','Время истекло']}
  return phrase(locale,...labels[status])
}
export const jobError=(job:Job)=>typeof job.error==='string'?job.error:job.error?.message??''
export function roleLabel(role:Role,locale:string):string {
  const labels:Record<Role,[string,string,string]>={viewer:['查看员','Viewer','Наблюдатель'],operator:['操作员','Operator','Оператор'],admin:['管理员','Administrator','Администратор']}
  return phrase(locale,...labels[role])
}
export function parseSession(value:unknown):Session {
  const row=object(value,'session')
  boolean(row.setup_required,'session.setup_required');string(row.csrf_token,'session.csrf_token')
  if(row.user!==null){const user=object(row.user,'session.user');string(user.username,'session.user.username');if(!['admin','operator','viewer'].includes(String(user.role)))throw new ContractError('session.user.role')}
  return row as unknown as Session
}
export function parseJob(value:unknown):Job {
  const row=object(value,'job')
  string(row.id,'job.id');string(row.created_at,'job.created_at')
  if(!['simulation','optimization'].includes(String(row.kind)))throw new ContractError('job.kind')
  if(!['queued','running','succeeded','failed','cancelled','interrupted','timed_out'].includes(String(row.status)))throw new ContractError('job.status')
  boolean(row.can_cancel,'job.can_cancel');boolean(row.can_retry,'job.can_retry')
  if(row.result!=null){if(row.status!=='succeeded')throw new ContractError('job.result.status');if(row.kind==='simulation')parseExperiment(row.result);else parseOptimization(row.result)}
  return row as unknown as Job
}
export function parseJobList(value:unknown):JobList {
  parsePage(value);const row=object(value,'jobs')
  if(!Array.isArray(row.jobs))throw new ContractError('jobs')
  row.jobs.forEach(parseJob)
  return row as unknown as JobList
}
export async function session(){return parseSession(await request<unknown>('ops/session/'))}
export async function jobDetail(id:string){return parseJob(await request<unknown>(`jobs/${encodeURIComponent(id)}/`))}
