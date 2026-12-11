import {onMounted,onUnmounted,ref} from 'vue'
import {ApiError,request} from '../workbench'
import {session as readSession,jobDetail,parseJob,parseJobList,activeStatus,canOperate,type Session,type Job} from '../runtime'

/** Identity epochs and task identity checks reject responses from an old session. */
export function useTaskQueue(options:{apply:(job:Job)=>void;completed:()=>void;signIn:()=>void}) {
  const account=ref<Session|null>(null),activeJob=ref<Job|null>(null),taskConnectionError=ref('')
  const sessionLoading=ref(true),sessionError=ref(''),sessionReady=ref(false)
  let epoch=0,polling=false,timer:ReturnType<typeof setInterval>
  // A manual result open and a completion poll can finish together. Remember
  // presented results so automatic refreshes cannot reset the operator's replay.
  const presentedResults=new Set<string>()
  function applyAutomatic(job:Job){
    if(job.status==='succeeded'&&job.result){
      if(presentedResults.has(job.id))return false
      options.apply(job);presentedResults.add(job.id);return true
    }
    options.apply(job);return true
  }
  let lastSubmission:{signature:string;key:string}|null=null
  async function reconnectTasks(){
    const generation=epoch,previousId=activeJob.value?.id
    sessionLoading.value=true
    let sessionRead=false
    try{
      const currentSession=await readSession()
      if(generation!==epoch)return
      account.value=currentSession;sessionReady.value=true;sessionError.value='';sessionRead=true
      const result=parseJobList(await request<unknown>('jobs/?status=active&page_size=1'))
      let previous:Job|null=null
      if(previousId){try{previous=await jobDetail(previousId)}catch(e){if(!(e instanceof ApiError) || ![403,404].includes(e.status))throw e}}
      if(generation!==epoch)return
      // A submission/selection made while reconnecting takes precedence over
      // the older list snapshot, even within the same authenticated session.
      if(activeJob.value?.id!==previousId)return
      activeJob.value=previous&&activeStatus(previous.status)?previous:result.jobs[0]??previous
      if(previous?.status==='succeeded')applyAutomatic(previous)
      taskConnectionError.value=''
    }catch(e){if(generation===epoch){taskConnectionError.value=String(e);if(!sessionRead)sessionError.value=String(e)}}
    finally{if(generation===epoch)sessionLoading.value=false}
  }
  async function setSession(value:Session){account.value=value;sessionReady.value=true;sessionError.value='';activeJob.value=null;lastSubmission=null;presentedResults.clear();epoch++;await reconnectTasks()}
  async function trackJob(job:Job){
    const generation=epoch;activeJob.value=job
    try{
      const detail=job.status==='succeeded'&&!job.result?await jobDetail(job.id):job
      if(generation!==epoch||activeJob.value?.id!==job.id)return
      activeJob.value=detail;applyAutomatic(detail)
    }catch(e){if(generation===epoch)taskConnectionError.value=String(e)}
  }
  async function pollTask(){
    if(polling||!activeJob.value||!activeStatus(activeJob.value.status))return
    const id=activeJob.value.id,generation=epoch;polling=true
    try{
      const job=await jobDetail(id)
      if(generation!==epoch||activeJob.value?.id!==id)return
      activeJob.value=job;taskConnectionError.value=''
      if(!activeStatus(job.status)){const applied=applyAutomatic(job);if(applied&&job.status==='succeeded')options.completed()}
    }catch(e){if(generation===epoch)taskConnectionError.value=String(e)}finally{polling=false}
  }
  async function cancelTask(){
    if(!activeJob.value)return
    const id=activeJob.value.id,generation=epoch
    try{
      const job=parseJob(await request<unknown>(`jobs/${id}/cancel/`,{}))
      if(generation!==epoch||activeJob.value?.id!==id)return
      await trackJob(job);await pollTask()
    }catch(e){if(generation===epoch)taskConnectionError.value=String(e)}
  }
  async function submitJob(kind:'simulation'|'optimization',configuration:Record<string,unknown>){
    if(!canOperate(account.value?.user??null)){options.signIn();return}
    const generation=epoch,signature=JSON.stringify({kind,configuration})
    if(!lastSubmission||lastSubmission.signature!==signature)lastSubmission={signature,key:crypto.randomUUID()}
    const job=parseJob(await request<unknown>('jobs/',{kind,configuration,idempotency_key:lastSubmission.key}))
    if(generation!==epoch)return
    lastSubmission=null;taskConnectionError.value='';await trackJob(job)
  }
  // Opening a result can race with sign-out too, not just the polling loop.
  async function readResult(id:string){
    const generation=epoch,job=await jobDetail(id)
    if(generation!==epoch)return null
    // Explicit opens are always returned; only later automatic restores are skipped.
    if(job.status==='succeeded'&&job.result)presentedResults.add(job.id)
    return job
  }
  onMounted(()=>{reconnectTasks();timer=setInterval(pollTask,1500)})
  onUnmounted(()=>{epoch++;clearInterval(timer)})
  return {account,activeJob,taskConnectionError,sessionLoading,sessionError,sessionReady,setSession,reconnectTasks,trackJob,cancelTask,submitJob,readResult}
}
